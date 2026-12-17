create table if not exists app.enrollment_lesson_access_repair_events (
  id uuid not null default gen_random_uuid(),
  repair_batch_id uuid not null,
  enrollment_id uuid not null,
  user_id uuid not null,
  course_id uuid not null,
  actor_subject_id uuid,
  operator_identifier text not null,
  reason text not null,
  preview_hash text not null,
  current_unlock_position integer not null,
  expected_access_count integer not null,
  access_count_before integer not null,
  missing_access_count_before integer not null,
  inserted_access_count integer not null,
  access_count_after integer not null,
  missing_access_count_after integer not null,
  proposed_lesson_ids uuid[] not null default '{}'::uuid[],
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint enrollment_lesson_access_repair_events_pkey
    primary key (id),

  constraint elare_repair_batch_enrollment_key
    unique (repair_batch_id, enrollment_id),

  constraint elare_enrollment_fkey
    foreign key (enrollment_id)
    references app.course_enrollments (id)
    on delete restrict,

  constraint elare_enrollment_identity_fkey
    foreign key (user_id, course_id)
    references app.course_enrollments (user_id, course_id)
    on delete restrict,

  constraint elare_actor_subject_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint elare_operator_identifier_not_blank_check
    check (btrim(operator_identifier) <> ''),

  constraint elare_reason_not_blank_check
    check (btrim(reason) <> ''),

  constraint elare_preview_hash_check
    check (preview_hash ~ '^[0-9a-f]{64}$'),

  constraint elare_current_unlock_position_nonnegative_check
    check (current_unlock_position >= 0),

  constraint elare_counts_nonnegative_check
    check (
      expected_access_count >= 0
      and access_count_before >= 0
      and missing_access_count_before >= 0
      and inserted_access_count >= 0
      and access_count_after >= 0
      and missing_access_count_after >= 0
    ),

  constraint elare_count_relationship_check
    check (
      access_count_before + missing_access_count_before = expected_access_count
      and access_count_after + missing_access_count_after = expected_access_count
      and inserted_access_count = missing_access_count_before
      and missing_access_count_after = 0
    ),

  constraint elare_proposed_lesson_ids_check
    check (
      array_position(proposed_lesson_ids, null::uuid) is null
      and missing_access_count_before = coalesce(
        array_length(proposed_lesson_ids, 1),
        0
      )
    ),

  constraint elare_payload_object_check
    check (jsonb_typeof(payload) = 'object')
);

create index if not exists elare_created_at_idx
  on app.enrollment_lesson_access_repair_events (created_at desc, id);

create index if not exists elare_enrollment_idx
  on app.enrollment_lesson_access_repair_events (enrollment_id, created_at desc);

create index if not exists elare_course_idx
  on app.enrollment_lesson_access_repair_events (course_id, created_at desc);

create index if not exists elare_preview_hash_idx
  on app.enrollment_lesson_access_repair_events (preview_hash);

create or replace function app.prevent_enrollment_lesson_access_repair_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'enrollment_lesson_access_repair_events rows are append-only';
end;
$$;

drop trigger if exists enrollment_lesson_access_repair_events_append_only
  on app.enrollment_lesson_access_repair_events;

create trigger enrollment_lesson_access_repair_events_append_only
before update or delete
on app.enrollment_lesson_access_repair_events
for each row
execute function app.prevent_enrollment_lesson_access_repair_event_mutation();

alter table app.enrollment_lesson_access_repair_events
  enable row level security;

revoke all on table app.enrollment_lesson_access_repair_events
  from public, anon, authenticated;

grant select, insert
  on table app.enrollment_lesson_access_repair_events
  to service_role;

create or replace function app.canonical_repair_initial_enrollment_lesson_access(
  p_enrollment_ids uuid[],
  p_execute boolean default false,
  p_repair_batch_id uuid default null,
  p_operator_identifier text default 'canonical_enrollment_lesson_access_repair',
  p_reason text default 'historical_initial_lesson_access_repair',
  p_actor_subject_id uuid default null
)
returns table (
  mode text,
  executed boolean,
  repair_batch_id uuid,
  enrollment_id uuid,
  user_id uuid,
  course_id uuid,
  current_unlock_position integer,
  expected_access_count integer,
  access_count_before integer,
  missing_access_count_before integer,
  expected_insert_count integer,
  inserted_access_count integer,
  access_count_after integer,
  missing_access_count_after integer,
  proposed_lesson_ids uuid[],
  preview_hash text,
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
  v_row record;
  v_after_access_count integer := 0;
  v_after_missing_count integer := 0;
  v_inserted_count integer := 0;
  v_audit_event_id uuid;
  v_payload jsonb;
begin
  if p_enrollment_ids is null then
    raise exception
      'initial enrollment lesson access repair requires explicit enrollment ids';
  end if;

  if exists (
    select 1
    from unnest(p_enrollment_ids) as supplied(enrollment_id)
    where supplied.enrollment_id is null
  ) then
    raise exception
      'initial enrollment lesson access repair does not accept null enrollment ids';
  end if;

  select coalesce(array_agg(distinct supplied.enrollment_id order by supplied.enrollment_id), '{}'::uuid[])
  into v_requested_ids
  from unnest(p_enrollment_ids) as supplied(enrollment_id);

  v_requested_count := coalesce(array_length(v_requested_ids, 1), 0);
  if v_requested_count = 0 then
    raise exception
      'initial enrollment lesson access repair requires at least one enrollment id';
  end if;

  if p_execute and p_repair_batch_id is null then
    raise exception
      'execute mode requires an explicit repair batch id';
  end if;

  v_operator_identifier := btrim(coalesce(p_operator_identifier, ''));
  if v_operator_identifier = '' then
    raise exception
      'initial enrollment lesson access repair requires an operator identifier';
  end if;

  v_reason := btrim(coalesce(p_reason, ''));
  if v_reason = '' then
    raise exception
      'initial enrollment lesson access repair requires a reason';
  end if;

  if p_execute and exists (
    select 1
    from app.enrollment_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id
  ) then
    select array_agg(existing_event.enrollment_id order by existing_event.enrollment_id)
    into v_existing_batch_ids
    from app.enrollment_lesson_access_repair_events as existing_event
    where existing_event.repair_batch_id = p_repair_batch_id;

    if v_existing_batch_ids is distinct from v_requested_ids then
      raise exception
        'repair batch id % already exists for a different enrollment set',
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
      existing_event.current_unlock_position,
      existing_event.expected_access_count,
      existing_event.access_count_before,
      existing_event.missing_access_count_before,
      existing_event.missing_access_count_before as expected_insert_count,
      existing_event.inserted_access_count,
      existing_event.access_count_after,
      existing_event.missing_access_count_after,
      existing_event.proposed_lesson_ids,
      existing_event.preview_hash,
      existing_event.id as audit_event_id,
      existing_event.payload as audit_payload
    from app.enrollment_lesson_access_repair_events as existing_event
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
      'initial enrollment lesson access repair enrollment id set contains unknown enrollments';
  end if;

  for v_row in
    select
      ce.id as enrollment_id,
      ce.user_id,
      ce.course_id,
      ce.current_unlock_position,
      ce.granted_at,
      expected.expected_access_count,
      expected.expected_lesson_ids,
      missing.missing_access_count_before,
      missing.proposed_lesson_ids,
      expected.expected_access_count - missing.missing_access_count_before
        as access_count_before,
      encode(
        sha256(
          convert_to(
            format(
              'enrollment_lesson_access_initial_repair:v1|enrollment_id=%s|user_id=%s|course_id=%s|current_unlock_position=%s|granted_at_utc=%s|expected_access_count=%s|access_count_before=%s|missing_access_count_before=%s|proposed_lesson_ids=%s',
              ce.id::text,
              ce.user_id::text,
              ce.course_id::text,
              ce.current_unlock_position::text,
              to_char(ce.granted_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
              expected.expected_access_count::text,
              (expected.expected_access_count - missing.missing_access_count_before)::text,
              missing.missing_access_count_before::text,
              missing.proposed_lesson_ids::text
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
      select
        count(*)::integer as expected_access_count,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as expected_lesson_ids
      from app.lessons as l
      left join app.course_custom_drip_lesson_offsets as offsets
        on offsets.course_id = l.course_id
       and offsets.lesson_id = l.id
      where l.course_id = ce.course_id
        and (
          (
            mode.drip_mode = 'custom_lesson_offsets'
            and offsets.unlock_offset_days = 0
          )
          or (
            mode.drip_mode <> 'custom_lesson_offsets'
            and l.position <= ce.current_unlock_position
          )
        )
    ) as expected
    cross join lateral (
      select
        count(*)::integer as missing_access_count_before,
        coalesce(array_agg(l.id order by l.position, l.id), '{}'::uuid[])
          as proposed_lesson_ids
      from app.lessons as l
      left join app.course_custom_drip_lesson_offsets as offsets
        on offsets.course_id = l.course_id
       and offsets.lesson_id = l.id
      left join app.enrollment_lesson_access as ela
        on ela.user_id = ce.user_id
       and ela.course_id = ce.course_id
       and ela.lesson_id = l.id
      where l.course_id = ce.course_id
        and ela.lesson_id is null
        and (
          (
            mode.drip_mode = 'custom_lesson_offsets'
            and offsets.unlock_offset_days = 0
          )
          or (
            mode.drip_mode <> 'custom_lesson_offsets'
            and l.position <= ce.current_unlock_position
          )
        )
    ) as missing
    where ce.id = any (v_requested_ids)
    order by ce.id
  loop
    if not p_execute then
      mode := 'preview';
      executed := false;
      repair_batch_id := p_repair_batch_id;
      enrollment_id := v_row.enrollment_id;
      user_id := v_row.user_id;
      course_id := v_row.course_id;
      current_unlock_position := v_row.current_unlock_position;
      expected_access_count := v_row.expected_access_count;
      access_count_before := v_row.access_count_before;
      missing_access_count_before := v_row.missing_access_count_before;
      expected_insert_count := v_row.missing_access_count_before;
      inserted_access_count := 0;
      access_count_after := v_row.expected_access_count;
      missing_access_count_after := 0;
      proposed_lesson_ids := v_row.proposed_lesson_ids;
      preview_hash := v_row.preview_hash;
      audit_event_id := null;
      audit_payload := jsonb_build_object(
        'mode', 'preview',
        'repair_authority', 'app.canonical_repair_initial_enrollment_lesson_access',
        'enrollment_id', v_row.enrollment_id,
        'user_id', v_row.user_id,
        'course_id', v_row.course_id,
        'current_unlock_position', v_row.current_unlock_position,
        'expected_access_count', v_row.expected_access_count,
        'access_count_before', v_row.access_count_before,
        'missing_access_count_before', v_row.missing_access_count_before,
        'expected_insert_count', v_row.missing_access_count_before,
        'projected_access_count_after', v_row.expected_access_count,
        'projected_missing_access_count_after', 0,
        'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
        'grant_source', 'historical_initial_lesson_access_repair',
        'preview_hash', v_row.preview_hash
      );

      return next;
      continue;
    end if;

    v_inserted_count := app.canonical_grant_initial_enrollment_lesson_access(
      v_row.user_id,
      v_row.course_id,
      v_row.current_unlock_position,
      v_row.granted_at,
      'historical_initial_lesson_access_repair'
    );

    if v_inserted_count <> v_row.missing_access_count_before then
      raise exception
        'initial enrollment lesson access repair inserted %, expected % for enrollment %',
        v_inserted_count,
        v_row.missing_access_count_before,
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

    if v_after_access_count <> v_row.expected_access_count then
      raise exception
        'initial enrollment lesson access repair after-count mismatch for enrollment %',
        v_row.enrollment_id;
    end if;

    if v_after_missing_count <> 0 then
      raise exception
        'initial enrollment lesson access repair left % missing rows for enrollment %',
        v_after_missing_count,
        v_row.enrollment_id;
    end if;

    v_payload := jsonb_build_object(
      'mode', 'execute',
      'repair_authority', 'app.canonical_repair_initial_enrollment_lesson_access',
      'repair_batch_id', p_repair_batch_id,
      'enrollment_id', v_row.enrollment_id,
      'user_id', v_row.user_id,
      'course_id', v_row.course_id,
      'current_unlock_position', v_row.current_unlock_position,
      'expected_access_count', v_row.expected_access_count,
      'access_count_before', v_row.access_count_before,
      'missing_access_count_before', v_row.missing_access_count_before,
      'expected_insert_count', v_row.missing_access_count_before,
      'inserted_access_count', v_inserted_count,
      'access_count_after', v_after_access_count,
      'missing_access_count_after', v_after_missing_count,
      'proposed_lesson_ids', to_jsonb(v_row.proposed_lesson_ids),
      'grant_source', 'historical_initial_lesson_access_repair',
      'preview_hash', v_row.preview_hash
    );

    insert into app.enrollment_lesson_access_repair_events (
      repair_batch_id,
      enrollment_id,
      user_id,
      course_id,
      actor_subject_id,
      operator_identifier,
      reason,
      preview_hash,
      current_unlock_position,
      expected_access_count,
      access_count_before,
      missing_access_count_before,
      inserted_access_count,
      access_count_after,
      missing_access_count_after,
      proposed_lesson_ids,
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
      v_row.current_unlock_position,
      v_row.expected_access_count,
      v_row.access_count_before,
      v_row.missing_access_count_before,
      v_inserted_count,
      v_after_access_count,
      v_after_missing_count,
      v_row.proposed_lesson_ids,
      v_payload
    )
    returning id into v_audit_event_id;

    mode := 'execute';
    executed := true;
    repair_batch_id := p_repair_batch_id;
    enrollment_id := v_row.enrollment_id;
    user_id := v_row.user_id;
    course_id := v_row.course_id;
    current_unlock_position := v_row.current_unlock_position;
    expected_access_count := v_row.expected_access_count;
    access_count_before := v_row.access_count_before;
    missing_access_count_before := v_row.missing_access_count_before;
    expected_insert_count := v_row.missing_access_count_before;
    inserted_access_count := v_inserted_count;
    access_count_after := v_after_access_count;
    missing_access_count_after := v_after_missing_count;
    proposed_lesson_ids := v_row.proposed_lesson_ids;
    preview_hash := v_row.preview_hash;
    audit_event_id := v_audit_event_id;
    audit_payload := v_payload;

    return next;
  end loop;

  return;
end;
$$;

revoke all on function app.prevent_enrollment_lesson_access_repair_event_mutation()
  from public;

revoke all on function app.canonical_repair_initial_enrollment_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid
) from public;

grant execute on function app.canonical_repair_initial_enrollment_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid
) to service_role;

comment on table app.enrollment_lesson_access_repair_events is
  'Append-only audit evidence for explicit-enrollment historical initial app.enrollment_lesson_access repairs. This table does not fan out late-added lessons, alter drip, alter lesson creation, alter ordering, or run broad repairs.';

comment on column app.enrollment_lesson_access_repair_events.repair_batch_id is
  'Operator-supplied idempotency identity for one approved execute-mode repair invocation.';

comment on column app.enrollment_lesson_access_repair_events.enrollment_id is
  'Explicit app.course_enrollments id repaired by the approved invocation.';

comment on column app.enrollment_lesson_access_repair_events.preview_hash is
  'SHA-256 hash of the deterministic per-enrollment preview used by execute-mode verification.';

comment on column app.enrollment_lesson_access_repair_events.proposed_lesson_ids is
  'Lesson ids that were missing before execute mode and were expected to be inserted by the canonical helper.';

comment on column app.enrollment_lesson_access_repair_events.payload is
  'JSON object snapshot of preview counts, execute counts, proposed lesson ids, grant source, and verification evidence. Evidence only; app.enrollment_lesson_access remains access truth.';

comment on function app.canonical_repair_initial_enrollment_lesson_access(
  uuid[],
  boolean,
  uuid,
  text,
  text,
  uuid
) is
  'Canonical explicit-enrollment repair authority for historical initial app.enrollment_lesson_access gaps. Preview mode is read-only; execute mode calls app.canonical_grant_initial_enrollment_lesson_access and records append-only audit evidence.';
