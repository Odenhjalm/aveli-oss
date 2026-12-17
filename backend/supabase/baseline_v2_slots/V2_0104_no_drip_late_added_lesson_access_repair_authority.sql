create table if not exists app.no_drip_late_added_lesson_access_repair_events (
  id uuid not null default gen_random_uuid(),
  repair_batch_id uuid not null,
  enrollment_id uuid not null,
  user_id uuid not null,
  course_id uuid not null,
  actor_subject_id uuid,
  operator_identifier text not null,
  reason text not null,
  preview_hash text not null,
  drip_mode text not null,
  current_unlock_position_before integer not null,
  target_position integer not null,
  unlock_delta integer not null,
  access_count_before integer not null,
  expected_access_count_after integer not null,
  expected_insert_count integer not null,
  inserted_access_count integer not null,
  access_count_after integer not null,
  missing_access_count_after integer not null,
  proposed_lesson_ids uuid[] not null default '{}'::uuid[],
  grant_source text not null,
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint no_drip_late_added_lesson_access_repair_events_pkey
    primary key (id),

  constraint ndlalare_repair_batch_enrollment_key
    unique (repair_batch_id, enrollment_id),

  constraint ndlalare_enrollment_fkey
    foreign key (enrollment_id)
    references app.course_enrollments (id)
    on delete restrict,

  constraint ndlalare_enrollment_identity_fkey
    foreign key (user_id, course_id)
    references app.course_enrollments (user_id, course_id)
    on delete restrict,

  constraint ndlalare_actor_subject_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint ndlalare_operator_identifier_not_blank_check
    check (btrim(operator_identifier) <> ''),

  constraint ndlalare_reason_not_blank_check
    check (btrim(reason) <> ''),

  constraint ndlalare_preview_hash_check
    check (preview_hash ~ '^[0-9a-f]{64}$'),

  constraint ndlalare_drip_mode_check
    check (drip_mode = 'no_drip_immediate_access'),

  constraint ndlalare_grant_source_check
    check (grant_source = 'historical_no_drip_late_added_lesson_access_repair'),

  constraint ndlalare_unlock_position_relationship_check
    check (
      current_unlock_position_before >= 0
      and target_position >= current_unlock_position_before
      and unlock_delta = target_position - current_unlock_position_before
    ),

  constraint ndlalare_counts_nonnegative_check
    check (
      access_count_before >= 0
      and expected_access_count_after >= 0
      and expected_insert_count >= 0
      and inserted_access_count >= 0
      and access_count_after >= 0
      and missing_access_count_after >= 0
    ),

  constraint ndlalare_execute_count_relationship_check
    check (
      inserted_access_count = expected_insert_count
      and access_count_after = expected_access_count_after
      and missing_access_count_after = 0
    ),

  constraint ndlalare_proposed_lesson_ids_check
    check (
      array_position(proposed_lesson_ids, null::uuid) is null
      and expected_insert_count = coalesce(array_length(proposed_lesson_ids, 1), 0)
    ),

  constraint ndlalare_payload_object_check
    check (jsonb_typeof(payload) = 'object')
);

create index if not exists ndlalare_created_at_idx
  on app.no_drip_late_added_lesson_access_repair_events (created_at desc, id);

create index if not exists ndlalare_enrollment_idx
  on app.no_drip_late_added_lesson_access_repair_events (enrollment_id, created_at desc);

create index if not exists ndlalare_course_idx
  on app.no_drip_late_added_lesson_access_repair_events (course_id, created_at desc);

create index if not exists ndlalare_preview_hash_idx
  on app.no_drip_late_added_lesson_access_repair_events (preview_hash);

create or replace function app.prevent_no_drip_late_added_lesson_access_repair_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'no_drip_late_added_lesson_access_repair_events rows are append-only';
end;
$$;

drop trigger if exists no_drip_late_added_lesson_access_repair_events_append_only
  on app.no_drip_late_added_lesson_access_repair_events;

create trigger no_drip_late_added_lesson_access_repair_events_append_only
before update or delete
on app.no_drip_late_added_lesson_access_repair_events
for each row
execute function app.prevent_no_drip_late_added_lesson_access_repair_event_mutation();

alter table app.no_drip_late_added_lesson_access_repair_events
  enable row level security;

revoke all on table app.no_drip_late_added_lesson_access_repair_events
  from public, anon, authenticated;

grant select, insert
  on table app.no_drip_late_added_lesson_access_repair_events
  to service_role;

create or replace function app.canonical_repair_no_drip_late_added_lesson_access(
  p_enrollment_ids uuid[],
  p_execute boolean default false,
  p_repair_batch_id uuid default null,
  p_operator_identifier text default 'canonical_no_drip_late_added_lesson_access_repair',
  p_reason text default 'historical_no_drip_late_added_lesson_access_repair',
  p_actor_subject_id uuid default null,
  p_expected_preview_hashes jsonb default null
)
returns table (
  mode text,
  executed boolean,
  repair_batch_id uuid,
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  drip_mode text,
  current_unlock_position integer,
  target_position integer,
  unlock_delta integer,
  access_count_before integer,
  expected_access_count_after integer,
  proposed_lesson_ids uuid[],
  expected_insert_count integer,
  projected_after_counts jsonb,
  grant_source text,
  preview_hash text,
  inserted_access_count integer,
  access_count_after integer,
  missing_access_count_after integer,
  audit_event_id uuid,
  audit_payload jsonb
)
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_requested_ids uuid[];
  v_existing_batch_ids uuid[];
  v_requested_count integer := 0;
  v_found_count integer := 0;
  v_operator_identifier text;
  v_reason text;
  v_grant_source constant text := 'historical_no_drip_late_added_lesson_access_repair';
  v_row record;
  v_expected_preview_hash text;
  v_after_access_count integer := 0;
  v_after_missing_count integer := 0;
  v_inserted_count integer := 0;
  v_audit_event_id uuid;
  v_payload jsonb;
begin
  if p_enrollment_ids is null then
    raise exception
      'no-drip late-added lesson access repair requires explicit enrollment ids';
  end if;

  if exists (
    select 1
    from unnest(p_enrollment_ids) as supplied(enrollment_id)
    where supplied.enrollment_id is null
  ) then
    raise exception
      'no-drip late-added lesson access repair does not accept null enrollment ids';
  end if;

  select coalesce(array_agg(distinct supplied.enrollment_id order by supplied.enrollment_id), '{}'::uuid[])
  into v_requested_ids
  from unnest(p_enrollment_ids) as supplied(enrollment_id);

  v_requested_count := coalesce(array_length(v_requested_ids, 1), 0);
  if v_requested_count = 0 then
    raise exception
      'no-drip late-added lesson access repair requires at least one enrollment id';
  end if;

  if p_execute and p_repair_batch_id is null then
    raise exception
      'execute mode requires an explicit repair batch id';
  end if;

  if p_expected_preview_hashes is not null
     and jsonb_typeof(p_expected_preview_hashes) <> 'object' then
    raise exception
      'expected preview hashes must be a JSON object keyed by enrollment id';
  end if;

  v_operator_identifier := btrim(coalesce(p_operator_identifier, ''));
  if v_operator_identifier = '' then
    raise exception
      'no-drip late-added lesson access repair requires an operator identifier';
  end if;

  v_reason := btrim(coalesce(p_reason, ''));
  if v_reason = '' then
    raise exception
      'no-drip late-added lesson access repair requires a reason';
  end if;

  if p_execute and exists (
    select 1
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
  ) then
    select array_agg(existing_event.enrollment_id order by existing_event.enrollment_id)
    into v_existing_batch_ids
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id;

    if v_existing_batch_ids is distinct from v_requested_ids then
      raise exception
        'no-drip late-added repair batch id % already exists for a different enrollment set',
        p_repair_batch_id;
    end if;

    return query
    select
      'execute'::text as mode,
      true as executed,
      existing_event.repair_batch_id,
      existing_event.enrollment_id,
      existing_event.user_id,
      existing_event.course_id,
      existing_event.drip_mode,
      existing_event.current_unlock_position_before as current_unlock_position,
      existing_event.target_position,
      existing_event.unlock_delta,
      existing_event.access_count_before,
      existing_event.expected_access_count_after,
      existing_event.proposed_lesson_ids,
      existing_event.expected_insert_count,
      existing_event.payload -> 'projected_after_counts' as projected_after_counts,
      existing_event.grant_source,
      existing_event.preview_hash,
      existing_event.inserted_access_count,
      existing_event.access_count_after,
      existing_event.missing_access_count_after,
      existing_event.id as audit_event_id,
      existing_event.payload as audit_payload
    from app.no_drip_late_added_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
    order by existing_event.enrollment_id;

    return;
  end if;

  if p_execute then
    perform ce.id
    from app.course_enrollments as ce
    where ce.id = any (v_requested_ids)
    for update;
  end if;

  select count(*)
  into v_found_count
  from app.course_enrollments as ce
  where ce.id = any (v_requested_ids);

  if v_found_count <> v_requested_count then
    raise exception
      'no-drip late-added lesson access repair enrollment id set contains unknown enrollments';
  end if;

  for v_row in
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      ce.current_unlock_position,
      mode.drip_mode,
      target.target_position,
      (target.target_position - ce.current_unlock_position)::integer as unlock_delta,
      expected.expected_access_count_after,
      expected.expected_lesson_ids,
      before_counts.access_count_before,
      before_counts.existing_unlocked_missing_count,
      proposed.expected_insert_count,
      proposed.proposed_lesson_ids,
      jsonb_build_object(
        'current_unlock_position', target.target_position,
        'access_count', expected.expected_access_count_after,
        'missing_access_count', 0
      ) as projected_after_counts,
      encode(
        sha256(
          convert_to(
            format(
              'no_drip_late_added_lesson_access_repair:v1|enrollment_id=%s|user_id=%s|course_id=%s|drip_mode=%s|current_unlock_position=%s|target_position=%s|unlock_delta=%s|access_count_before=%s|expected_access_count_after=%s|expected_insert_count=%s|proposed_lesson_ids=%s',
              ce.id::text,
              ce.user_id::text,
              ce.course_id::text,
              mode.drip_mode,
              ce.current_unlock_position::text,
              target.target_position::text,
              (target.target_position - ce.current_unlock_position)::text,
              before_counts.access_count_before::text,
              expected.expected_access_count_after::text,
              proposed.expected_insert_count::text,
              proposed.proposed_lesson_ids::text
            ),
            'UTF8'
          )
        ),
        'hex'
      ) as preview_hash
    from app.course_enrollments as ce
    cross join lateral (
      select app.resolve_course_drip_mode(ce.course_id) as drip_mode
    ) as mode
    cross join lateral (
      select coalesce(max(l.position), 0)::integer as target_position
      from app.lessons as l
      where l.course_id = ce.course_id
    ) as target
    cross join lateral (
      select
        count(*)::integer as expected_access_count_after,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as expected_lesson_ids
      from app.lessons as l
      where l.course_id = ce.course_id
        and l.position <= target.target_position
    ) as expected
    cross join lateral (
      select
        count(ela.lesson_id)::integer as access_count_before,
        count(*) filter (
          where l.position <= ce.current_unlock_position
            and ela.lesson_id is null
        )::integer as existing_unlocked_missing_count
      from app.lessons as l
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.position <= target.target_position
    ) as before_counts
    cross join lateral (
      select
        count(*)::integer as expected_insert_count,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as proposed_lesson_ids
      from app.lessons as l
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and l.position > ce.current_unlock_position
        and l.position <= target.target_position
        and ela.lesson_id is null
    ) as proposed
    where ce.id = any (v_requested_ids)
    order by ce.id
  loop
    if v_row.drip_mode <> 'no_drip_immediate_access' then
      raise exception
        'no-drip late-added lesson access repair does not own drip mode % for enrollment %',
        v_row.drip_mode,
        v_row.enrollment_id;
    end if;

    if v_row.current_unlock_position > v_row.target_position then
      raise exception
        'no-drip late-added lesson access repair will not decrease current_unlock_position for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_row.current_unlock_position = v_row.target_position then
      raise exception
        'no-drip late-added lesson access repair requires stale current_unlock_position for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_row.existing_unlocked_missing_count <> 0 then
      raise exception
        'no-drip late-added lesson access repair found % existing unlocked missing access rows for enrollment %; use initial access repair first',
        v_row.existing_unlocked_missing_count,
        v_row.enrollment_id;
    end if;

    if p_expected_preview_hashes is not null then
      v_expected_preview_hash :=
        p_expected_preview_hashes ->> v_row.enrollment_id::text;

      if v_expected_preview_hash is not null then
        if v_expected_preview_hash !~ '^[0-9a-f]{64}$' then
          raise exception
            'expected preview hash for enrollment % is not a SHA-256 hex digest',
            v_row.enrollment_id;
        end if;

        if v_expected_preview_hash <> v_row.preview_hash then
          raise exception
            'preview hash mismatch for no-drip late-added repair enrollment %',
            v_row.enrollment_id;
        end if;
      end if;
    end if;

    if not p_execute then
      mode := 'preview';
      executed := false;
      repair_batch_id := p_repair_batch_id;
      enrollment_id := v_row.enrollment_id;
      user_id := v_row.user_id;
      course_id := v_row.course_id;
      drip_mode := v_row.drip_mode;
      current_unlock_position := v_row.current_unlock_position;
      target_position := v_row.target_position;
      unlock_delta := v_row.unlock_delta;
      access_count_before := v_row.access_count_before;
      expected_access_count_after := v_row.expected_access_count_after;
      proposed_lesson_ids := v_row.proposed_lesson_ids;
      expected_insert_count := v_row.expected_insert_count;
      projected_after_counts := v_row.projected_after_counts;
      grant_source := v_grant_source;
      preview_hash := v_row.preview_hash;
      inserted_access_count := 0;
      access_count_after := v_row.expected_access_count_after;
      missing_access_count_after := 0;
      audit_event_id := null;
      audit_payload := jsonb_build_object(
        'mode', 'preview',
        'repair_authority', 'app.canonical_repair_no_drip_late_added_lesson_access',
        'enrollment_id', v_row.enrollment_id,
        'user_id', v_row.user_id,
        'course_id', v_row.course_id,
        'drip_mode', v_row.drip_mode,
        'current_unlock_position', v_row.current_unlock_position,
        'target_position', v_row.target_position,
        'unlock_delta', v_row.unlock_delta,
        'access_count_before', v_row.access_count_before,
        'expected_access_count_after', v_row.expected_access_count_after,
        'expected_insert_count', v_row.expected_insert_count,
        'projected_after_counts', v_row.projected_after_counts,
        'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
        'grant_source', v_grant_source,
        'preview_hash', v_row.preview_hash
      );

      return next;
      continue;
    end if;

    perform set_config('app.canonical_worker_function_context', 'on', true);

    update app.course_enrollments as ce
       set current_unlock_position = v_row.target_position,
           updated_at = clock_timestamp()
     where ce.id = v_row.enrollment_id
       and ce.current_unlock_position = v_row.current_unlock_position;

    perform set_config('app.canonical_worker_function_context', 'off', true);

    if not found then
      raise exception
        'no-drip late-added lesson access repair stale enrollment row for enrollment %',
        v_row.enrollment_id;
    end if;

    v_inserted_count := app.canonical_grant_initial_enrollment_lesson_access(
      v_row.user_id,
      v_row.course_id,
      v_row.target_position,
      clock_timestamp(),
      v_grant_source
    );

    if v_inserted_count <> v_row.expected_insert_count then
      raise exception
        'no-drip late-added lesson access repair inserted %, expected % for enrollment %',
        v_inserted_count,
        v_row.expected_insert_count,
        v_row.enrollment_id;
    end if;

    select
      count(ela.lesson_id)::integer,
      count(*) filter (where ela.lesson_id is null)::integer
    into
      v_after_access_count,
      v_after_missing_count
    from unnest(v_row.expected_lesson_ids) as expected_lesson(lesson_id)
    left join app.enrollment_lesson_access as ela
      on ela.user_id = v_row.user_id
     and ela.course_id = v_row.course_id
     and ela.lesson_id = expected_lesson.lesson_id;

    if v_after_access_count <> v_row.expected_access_count_after then
      raise exception
        'no-drip late-added lesson access repair after-count mismatch for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_after_missing_count <> 0 then
      raise exception
        'no-drip late-added lesson access repair left % missing rows for enrollment %',
        v_after_missing_count,
        v_row.enrollment_id;
    end if;

    v_payload := jsonb_build_object(
      'mode', 'execute',
      'repair_authority', 'app.canonical_repair_no_drip_late_added_lesson_access',
      'repair_batch_id', p_repair_batch_id,
      'enrollment_id', v_row.enrollment_id,
      'user_id', v_row.user_id,
      'course_id', v_row.course_id,
      'drip_mode', v_row.drip_mode,
      'current_unlock_position_before', v_row.current_unlock_position,
      'target_position', v_row.target_position,
      'unlock_delta', v_row.unlock_delta,
      'access_count_before', v_row.access_count_before,
      'expected_access_count_after', v_row.expected_access_count_after,
      'expected_insert_count', v_row.expected_insert_count,
      'inserted_access_count', v_inserted_count,
      'access_count_after', v_after_access_count,
      'missing_access_count_after', v_after_missing_count,
      'projected_after_counts', v_row.projected_after_counts,
      'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
      'grant_source', v_grant_source,
      'preview_hash', v_row.preview_hash
    );

    insert into app.no_drip_late_added_lesson_access_repair_events (
      repair_batch_id,
      enrollment_id,
      user_id,
      course_id,
      actor_subject_id,
      operator_identifier,
      reason,
      preview_hash,
      drip_mode,
      current_unlock_position_before,
      target_position,
      unlock_delta,
      access_count_before,
      expected_access_count_after,
      expected_insert_count,
      inserted_access_count,
      access_count_after,
      missing_access_count_after,
      proposed_lesson_ids,
      grant_source,
      payload
    )
    values (
      p_repair_batch_id,
      v_row.enrollment_id,
      v_row.user_id,
      v_row.course_id,
      p_actor_subject_id,
      v_operator_identifier,
      v_reason,
      v_row.preview_hash,
      v_row.drip_mode,
      v_row.current_unlock_position,
      v_row.target_position,
      v_row.unlock_delta,
      v_row.access_count_before,
      v_row.expected_access_count_after,
      v_row.expected_insert_count,
      v_inserted_count,
      v_after_access_count,
      v_after_missing_count,
      v_row.proposed_lesson_ids,
      v_grant_source,
      v_payload
    )
    returning id into v_audit_event_id;

    mode := 'execute';
    executed := true;
    repair_batch_id := p_repair_batch_id;
    enrollment_id := v_row.enrollment_id;
    user_id := v_row.user_id;
    course_id := v_row.course_id;
    drip_mode := v_row.drip_mode;
    current_unlock_position := v_row.current_unlock_position;
    target_position := v_row.target_position;
    unlock_delta := v_row.unlock_delta;
    access_count_before := v_row.access_count_before;
    expected_access_count_after := v_row.expected_access_count_after;
    proposed_lesson_ids := v_row.proposed_lesson_ids;
    expected_insert_count := v_row.expected_insert_count;
    projected_after_counts := v_row.projected_after_counts;
    grant_source := v_grant_source;
    preview_hash := v_row.preview_hash;
    inserted_access_count := v_inserted_count;
    access_count_after := v_after_access_count;
    missing_access_count_after := v_after_missing_count;
    audit_event_id := v_audit_event_id;
    audit_payload := v_payload;

    return next;
  end loop;

  return;
end;
$$;

revoke all on function app.prevent_no_drip_late_added_lesson_access_repair_event_mutation()
  from public;

revoke all on function app.canonical_repair_no_drip_late_added_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid,
  jsonb
) from public;

grant execute on function app.canonical_repair_no_drip_late_added_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid,
  jsonb
) to service_role;

comment on table app.no_drip_late_added_lesson_access_repair_events is
  'Append-only audit evidence for explicit-enrollment historical no-drip late-added lesson access repairs. This table does not run broad course repairs, alter Studio lesson creation, alter drip worker behavior, or replace initial-access repair.';

comment on column app.no_drip_late_added_lesson_access_repair_events.repair_batch_id is
  'Operator-supplied idempotency identity for one approved execute-mode repair invocation.';

comment on column app.no_drip_late_added_lesson_access_repair_events.enrollment_id is
  'Explicit app.course_enrollments id repaired by the approved invocation.';

comment on column app.no_drip_late_added_lesson_access_repair_events.preview_hash is
  'SHA-256 hash of the deterministic per-enrollment preview used by execute-mode verification.';

comment on column app.no_drip_late_added_lesson_access_repair_events.current_unlock_position_before is
  'Stored no-drip unlock cursor before execute mode advanced it to the current max lesson position.';

comment on column app.no_drip_late_added_lesson_access_repair_events.target_position is
  'Current maximum app.lessons.position for the enrollment course at repair time.';

comment on column app.no_drip_late_added_lesson_access_repair_events.proposed_lesson_ids is
  'Lesson ids above the stale cursor and up to the target position that were missing before execute mode.';

comment on column app.no_drip_late_added_lesson_access_repair_events.payload is
  'JSON object snapshot of preview counts, execute counts, unlock movement, proposed lesson ids, grant source, and verification evidence. Evidence only; app.course_enrollments and app.enrollment_lesson_access remain runtime truth.';

comment on function app.canonical_repair_no_drip_late_added_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid,
  jsonb
) is
  'Canonical explicit-enrollment repair authority for historical no-drip stale current_unlock_position after late-added lessons. Preview mode is read-only; execute mode advances selected stale no-drip enrollments, calls app.canonical_grant_initial_enrollment_lesson_access, and records append-only audit evidence.';
