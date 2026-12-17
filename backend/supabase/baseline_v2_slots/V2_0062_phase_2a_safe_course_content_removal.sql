alter table app.lessons
  add column if not exists retired boolean not null default false,
  add column if not exists retired_at timestamptz,
  add column if not exists retired_by uuid,
  add column if not exists retirement_reason text;

alter table app.lessons
  drop constraint if exists lessons_retirement_state_check;

alter table app.lessons
  add constraint lessons_retirement_state_check
  check (
    (
      retired = false
      and retired_at is null
      and retired_by is null
      and retirement_reason is null
    )
    or
    (
      retired = true
      and retired_at is not null
      and retired_by is not null
      and btrim(coalesce(retirement_reason, '')) <> ''
    )
  );

create index if not exists lessons_active_course_position_idx
  on app.lessons (course_id, position, id)
  where retired = false;

create index if not exists lessons_retired_deferred_delete_idx
  on app.lessons (retired_at, course_id, position, id)
  where retired = true;

comment on column app.lessons.retired is
  'Phase 2A forward-path removal marker. Retired lessons preserve lesson identity and historical references.';

comment on column app.lessons.retired_at is
  'Timestamp when a lesson was removed from the active forward path.';

comment on column app.lessons.retired_by is
  'Teacher/admin subject that removed the lesson from the active forward path.';

comment on column app.lessons.retirement_reason is
  'Audit-facing reason for lesson correction/removal from the active forward path.';

alter table app.lesson_exercises
  add column if not exists retired boolean not null default false,
  add column if not exists retired_at timestamptz,
  add column if not exists retired_by uuid,
  add column if not exists retirement_reason text;

alter table app.lesson_exercises
  drop constraint if exists lesson_exercises_retirement_state_check;

alter table app.lesson_exercises
  add constraint lesson_exercises_retirement_state_check
  check (
    (
      retired = false
      and retired_at is null
      and retired_by is null
      and retirement_reason is null
    )
    or
    (
      retired = true
      and retired_at is not null
      and retired_by is not null
      and btrim(coalesce(retirement_reason, '')) <> ''
    )
  );

create index if not exists lesson_exercises_active_lesson_position_idx
  on app.lesson_exercises (lesson_id, position, id)
  where retired = false;

create index if not exists lesson_exercises_retired_deferred_delete_idx
  on app.lesson_exercises (retired_at, lesson_id, position, id)
  where retired = true;

comment on column app.lesson_exercises.retired is
  'Phase 2A forward-path removal marker. Retired exercises preserve exercise identity and historical references.';

comment on column app.lesson_exercises.retired_at is
  'Timestamp when an exercise was removed from the active forward path.';

comment on column app.lesson_exercises.retired_by is
  'Teacher/admin subject that removed the exercise from the active forward path.';

comment on column app.lesson_exercises.retirement_reason is
  'Audit-facing reason for exercise correction/removal from the active forward path.';

create table if not exists app.course_content_removal_audit (
  id uuid not null default gen_random_uuid(),
  course_id uuid not null,
  target_type text not null,
  target_id uuid not null,
  lesson_id uuid,
  exercise_id uuid,
  action text not null,
  actor_user_id uuid,
  reason text not null,
  target_snapshot jsonb not null default '{}'::jsonb,
  guard_snapshot jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint course_content_removal_audit_pkey primary key (id),
  constraint course_content_removal_audit_target_type_check
    check (target_type in ('lesson', 'exercise')),
  constraint course_content_removal_audit_action_check
    check (action in ('retired', 'hard_deleted')),
  constraint course_content_removal_audit_reason_not_blank_check
    check (btrim(reason) <> '')
);

create index if not exists course_content_removal_audit_course_created_idx
  on app.course_content_removal_audit (course_id, created_at desc, id desc);

create index if not exists course_content_removal_audit_target_idx
  on app.course_content_removal_audit (target_type, target_id, created_at desc);

comment on table app.course_content_removal_audit is
  'Append-only Phase 2A audit/tombstone log for active-course lesson/exercise removal and deferred physical deletion.';

comment on column app.course_content_removal_audit.target_snapshot is
  'Canonical pre-action snapshot used for audit, tombstone, and rollback planning.';

comment on column app.course_content_removal_audit.guard_snapshot is
  'Guard evidence observed by the backend before the removal or deferred deletion action.';

create or replace view app.lesson_structure_surface
with (security_barrier = true)
as
select
  l.id,
  l.course_id,
  l.lesson_title,
  l.position
from app.lessons as l
join app.courses as c
  on c.id = l.course_id
where c.visibility = 'public'::app.course_visibility
  and l.retired = false;

alter view app.lesson_structure_surface set (security_invoker = true);

comment on view app.lesson_structure_surface is
  'Public active lesson structure projection. Retired lessons are hidden from the forward path.';

create or replace view app.course_detail_surface
with (security_barrier = true)
as
select
  cds.id,
  cds.slug,
  cds.title,
  cds.course_group_id,
  cds.group_position,
  cds.cover_media_id,
  cds.price_amount_cents,
  cds.drip_enabled,
  cds.drip_interval_days,
  cpc.short_description,
  lss.id as lesson_id,
  lss.lesson_title,
  lss.position as lesson_position,
  cds.required_enrollment_source
from app.course_discovery_surface as cds
left join app.course_public_content as cpc
  on cpc.course_id = cds.id
left join app.lesson_structure_surface as lss
  on lss.course_id = cds.id;

alter view app.course_detail_surface set (security_invoker = true);

comment on view app.course_detail_surface is
  'Composed public course detail surface over active lesson structure only.';

create or replace view app.lesson_content_surface
with (security_barrier = true)
as
select
  l.id,
  l.course_id,
  l.lesson_title,
  l.position,
  coalesce(
    lc.content_document,
    '{"schema_version":"lesson_document_v1","blocks":[]}'::jsonb
  ) as content_document,
  lc.content_markdown
from app.lessons as l
left join app.lesson_contents as lc
  on lc.lesson_id = l.id
where l.retired = false;

alter view app.lesson_content_surface set (security_invoker = true);

comment on view app.lesson_content_surface is
  'Protected active lesson content surface. Retired lessons are hidden from the forward path.';

create or replace view app.runtime_media
with (security_barrier = true)
as
select
  lm.id as lesson_media_id,
  l.id as lesson_id,
  l.course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.lesson_media as lm
join app.lessons as l
  on l.id = lm.lesson_id
join app.media_assets as ma
  on ma.id = lm.media_asset_id
where ma.purpose = 'lesson_media'::app.media_purpose
  and l.retired = false
  and (
    ma.media_type <> 'video'::app.media_type
    or (
      ma.state = 'ready'::app.media_state
      and ma.playback_format = 'hls'
      and ma.playback_object_path = ('media/' || ma.id::text || '/playback/hls/index.m3u8')
    )
  )

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  c.id as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.courses as c
join app.media_assets as ma
  on ma.id = c.cover_media_id
where ma.purpose = 'course_cover'::app.media_purpose

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  null::uuid as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.home_player_uploads as hpu
join app.media_assets as ma
  on ma.id = hpu.media_asset_id
where hpu.active = true
  and ma.purpose = 'home_player_audio'::app.media_purpose
  and ma.media_type = 'audio'::app.media_type

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  null::uuid as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.profile_media_placements as pmp
join app.media_assets as ma
  on ma.id = pmp.media_asset_id
where pmp.visibility = 'published'::app.profile_media_visibility
  and ma.purpose = 'profile_media'::app.media_purpose;

alter view app.runtime_media set (security_invoker = true);

comment on view app.runtime_media is
  'Read-only active media projection. Retired lesson media is kept as history but hidden from runtime forward paths.';

create or replace function app.compute_course_next_unlock_at(
  p_course_id uuid,
  p_drip_started_at timestamptz,
  p_current_unlock_position integer
)
returns timestamptz
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_drip_mode text;
  v_next_lesson_position integer := 0;
  v_drip_interval_days integer;
  v_custom_unlock_offset_days integer;
begin
  if p_course_id is null then
    raise exception 'next unlock projection requires course id';
  end if;

  if p_drip_started_at is null then
    raise exception 'next unlock projection requires drip_started_at';
  end if;

  if p_current_unlock_position is null then
    raise exception 'next unlock projection requires current_unlock_position';
  end if;

  select coalesce(min(l.position), 0)::integer
    into v_next_lesson_position
  from app.lessons as l
  where l.course_id = p_course_id
    and l.retired = false
    and l.position > p_current_unlock_position;

  if v_next_lesson_position = 0 then
    return null;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return null;
  end if;

  if v_drip_mode = 'custom_lesson_offsets' then
    select offsets.unlock_offset_days
      into v_custom_unlock_offset_days
    from app.lessons as l
    join app.course_custom_drip_lesson_offsets as offsets
      on offsets.lesson_id = l.id
     and offsets.course_id = p_course_id
    where l.course_id = p_course_id
      and l.retired = false
      and l.position = v_next_lesson_position
    order by l.id
    limit 1;

    if v_custom_unlock_offset_days is null then
      raise exception
        'custom drip course % missing unlock offset for lesson position %',
        p_course_id,
        v_next_lesson_position;
    end if;

    return p_drip_started_at
      + pg_catalog.make_interval(days => v_custom_unlock_offset_days);
  end if;

  select c.drip_interval_days
    into v_drip_interval_days
  from app.courses as c
  where c.id = p_course_id;

  if not found then
    raise exception 'course % does not exist', p_course_id;
  end if;

  if v_drip_interval_days is null or v_drip_interval_days <= 0 then
    raise exception 'drip-enabled course % requires positive drip_interval_days',
      p_course_id;
  end if;

  return p_drip_started_at
    + pg_catalog.make_interval(
      days => (v_next_lesson_position - 1) * v_drip_interval_days
    );
end;
$$;

revoke all on function app.compute_course_next_unlock_at(
  uuid,
  timestamptz,
  integer
) from public;

comment on function app.compute_course_next_unlock_at(
  uuid,
  timestamptz,
  integer
) is
  'Returns the learner-safe timestamp for the next active locked lesson; retired lessons are not forward-path unlock targets.';

create or replace function app.compute_custom_drip_initial_unlock_position(
  p_course_id uuid
)
returns integer
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_initial_unlock_position integer := 0;
begin
  perform app.assert_course_custom_drip_schedule(p_course_id);

  select coalesce(max(l.position), 0)::integer
    into v_initial_unlock_position
  from app.lessons as l
  join app.course_custom_drip_lesson_offsets as offsets
    on offsets.lesson_id = l.id
   and offsets.course_id = p_course_id
  where l.course_id = p_course_id
    and l.retired = false
    and offsets.unlock_offset_days = 0;

  return v_initial_unlock_position;
end;
$$;

comment on function app.compute_custom_drip_initial_unlock_position(uuid) is
  'Returns the highest active lesson position unlocked immediately for a valid custom-drip course.';

create or replace function app.compute_custom_drip_unlock_position(
  p_course_id uuid,
  p_drip_started_at timestamptz,
  p_evaluated_at timestamptz
)
returns integer
language plpgsql
stable
set search_path = pg_catalog, app
as $$
declare
  v_elapsed_days integer := 0;
  v_unlock_position integer := 0;
begin
  if p_course_id is null then
    raise exception 'custom drip unlock computation requires course id';
  end if;

  if p_drip_started_at is null then
    raise exception 'custom drip unlock computation requires drip_started_at';
  end if;

  if p_evaluated_at is null then
    raise exception 'custom drip unlock computation requires evaluated_at';
  end if;

  perform app.assert_course_custom_drip_schedule(p_course_id);

  v_elapsed_days := greatest(
    0,
    floor(
      extract(epoch from (p_evaluated_at - p_drip_started_at)) / 86400.0
    )::integer
  );

  select coalesce(max(l.position), 0)::integer
    into v_unlock_position
  from app.lessons as l
  join app.course_custom_drip_lesson_offsets as offsets
    on offsets.lesson_id = l.id
   and offsets.course_id = p_course_id
  where l.course_id = p_course_id
    and l.retired = false
    and offsets.unlock_offset_days <= v_elapsed_days;

  return v_unlock_position;
end;
$$;

comment on function app.compute_custom_drip_unlock_position(uuid, timestamptz, timestamptz) is
  'Returns the highest active lesson position unlocked for a valid custom-drip course at the evaluation timestamp.';

create or replace function app.canonical_worker_advance_course_enrollment_drip(
  p_enrollment_id uuid,
  p_evaluated_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_enrollment app.course_enrollments%rowtype;
  v_drip_mode text;
  v_drip_interval_days integer;
  v_max_lesson_position integer := 0;
  v_elapsed_intervals integer := 0;
  v_computed_unlock_position integer := 0;
begin
  if p_enrollment_id is null then
    raise exception 'course enrollment drip advancement requires enrollment id';
  end if;

  if p_evaluated_at is null then
    raise exception 'course enrollment drip advancement requires evaluated_at';
  end if;

  select *
    into v_enrollment
  from app.course_enrollments
  where id = p_enrollment_id
  for update;

  if not found then
    raise exception 'course enrollment % does not exist', p_enrollment_id;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(v_enrollment.course_id);

  if v_drip_mode = 'no_drip_immediate_access' then
    return v_enrollment;
  end if;

  if v_drip_mode = 'custom_lesson_offsets' then
    v_computed_unlock_position := app.compute_custom_drip_unlock_position(
      v_enrollment.course_id,
      v_enrollment.drip_started_at,
      p_evaluated_at
    );
  else
    select
      c.drip_interval_days,
      coalesce(max(l.position), 0)::integer
    into
      v_drip_interval_days,
      v_max_lesson_position
    from app.courses as c
    left join app.lessons as l
      on l.course_id = c.id
     and l.retired = false
    where c.id = v_enrollment.course_id
    group by c.id, c.drip_interval_days;

    if not found then
      raise exception 'course % does not exist for enrollment %',
        v_enrollment.course_id,
        p_enrollment_id;
    end if;

    if v_drip_interval_days is null or v_drip_interval_days <= 0 then
      raise exception 'drip-enabled course % requires positive drip_interval_days',
        v_enrollment.course_id;
    end if;

    if v_max_lesson_position = 0 then
      v_computed_unlock_position := 0;
    else
      v_elapsed_intervals := greatest(
        0,
        floor(
          extract(epoch from (p_evaluated_at - v_enrollment.drip_started_at))
          / (v_drip_interval_days * 86400.0)
        )::integer
      );

      v_computed_unlock_position := least(
        v_max_lesson_position,
        1 + v_elapsed_intervals
      );
    end if;
  end if;

  if v_computed_unlock_position <= v_enrollment.current_unlock_position then
    return v_enrollment;
  end if;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'on',
    true
  );

  begin
    update app.course_enrollments
       set current_unlock_position = v_computed_unlock_position,
           updated_at = p_evaluated_at
     where id = p_enrollment_id
    returning * into v_enrollment;

  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_worker_function_context',
        'off',
        true
      );
      raise;
  end;

  perform pg_catalog.set_config(
    'app.canonical_worker_function_context',
    'off',
    true
  );

  return v_enrollment;
end;
$$;

revoke all on function app.canonical_worker_advance_course_enrollment_drip(
  uuid,
  timestamptz
) from public;

comment on function app.canonical_worker_advance_course_enrollment_drip(
  uuid,
  timestamptz
) is
  'Canonical worker authority for advancing drip enrollment unlock state over active lessons only. It never rewrites retired lesson identity or completion truth.';

create or replace function app.enforce_lesson_exercise_schedule_lock()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_append_authority text;
  v_append_course_id uuid;
  v_append_lesson_id uuid;
  v_append_exercise_id uuid;
  v_safe_authority text;
  v_safe_course_id uuid;
  v_safe_lesson_id uuid;
  v_safe_exercise_id uuid;
  v_existing_offset_count integer;
  v_expected_position integer;
  v_new_course_id uuid;
  v_new_lesson_id uuid;
  v_old_course_id uuid;
begin
  v_append_authority := coalesce(
    current_setting('app.lesson_exercise_append_authority', true),
    ''
  );
  v_safe_authority := coalesce(
    current_setting('app.safe_removal_authority', true),
    ''
  );

  begin
    v_append_course_id := nullif(current_setting('app.lesson_exercise_append_course_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_append_course_id := null;
  end;
  begin
    v_append_lesson_id := nullif(current_setting('app.lesson_exercise_append_lesson_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_append_lesson_id := null;
  end;
  begin
    v_append_exercise_id := nullif(current_setting('app.lesson_exercise_append_exercise_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_append_exercise_id := null;
  end;
  begin
    v_safe_course_id := nullif(current_setting('app.safe_removal_course_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_course_id := null;
  end;
  begin
    v_safe_lesson_id := nullif(current_setting('app.safe_removal_lesson_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_lesson_id := null;
  end;
  begin
    v_safe_exercise_id := nullif(current_setting('app.safe_removal_exercise_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_exercise_id := null;
  end;

  if tg_table_name = 'lesson_exercises' then
    if tg_op = 'INSERT' then
      v_new_course_id := app.lesson_exercise_lesson_course_id(new.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        select coalesce(max(e.position), 0) + 1
          into v_expected_position
          from app.lesson_exercises as e
         where e.lesson_id = new.lesson_id;

        if v_append_authority = 'phase_1c_safe_optional_additive_exercise_append'
           and v_append_course_id = v_new_course_id
           and v_append_lesson_id = new.lesson_id
           and v_append_exercise_id = new.id
           and new.position = v_expected_position then
          return new;
        end if;

        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;

      return new;
    end if;

    if tg_op = 'DELETE' then
      v_old_course_id := app.lesson_exercise_lesson_course_id(old.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        if v_safe_authority = 'phase_2a_deferred_hard_delete'
           and v_safe_course_id = v_old_course_id
           and v_safe_lesson_id = old.lesson_id
           and (v_safe_exercise_id is null or v_safe_exercise_id = old.id)
           and old.retired = true then
          return old;
        end if;

        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      return old;
    end if;

    if new.lesson_id is distinct from old.lesson_id
       or new.position is distinct from old.position then
      v_old_course_id := app.lesson_exercise_lesson_course_id(old.lesson_id);
      v_new_course_id := app.lesson_exercise_lesson_course_id(new.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;
    end if;

    return new;
  end if;

  if tg_table_name = 'lesson_exercise_drip_offsets' then
    if tg_op = 'INSERT' then
      v_new_course_id := app.lesson_exercise_course_id(new.exercise_id);

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        select e.lesson_id
          into v_new_lesson_id
          from app.lesson_exercises as e
         where e.id = new.exercise_id;

        select count(*)
          into v_existing_offset_count
          from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = new.exercise_id;

        if v_append_authority = 'phase_1c_safe_optional_additive_exercise_append'
           and v_append_course_id = v_new_course_id
           and v_append_lesson_id = v_new_lesson_id
           and v_append_exercise_id = new.exercise_id
           and new.unlock_offset_days = 0
           and v_existing_offset_count = 0 then
          return new;
        end if;

        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;

      return new;
    end if;

    if tg_op = 'DELETE' then
      v_old_course_id := app.lesson_exercise_course_id(old.exercise_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        select e.lesson_id
          into v_append_lesson_id
          from app.lesson_exercises as e
         where e.id = old.exercise_id;

        if v_safe_authority = 'phase_2a_deferred_hard_delete'
           and v_safe_course_id = v_old_course_id
           and v_safe_lesson_id = v_append_lesson_id
           and (v_safe_exercise_id is null or v_safe_exercise_id = old.exercise_id) then
          return old;
        end if;

        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      return old;
    end if;

    v_old_course_id := app.lesson_exercise_course_id(old.exercise_id);
    v_new_course_id := app.lesson_exercise_course_id(new.exercise_id);

    if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
      raise exception
        'exercise schedule-affecting edits are locked after first enrollment for course %',
        v_old_course_id;
    end if;

    if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
      raise exception
        'exercise schedule-affecting edits are locked after first enrollment for course %',
        v_new_course_id;
    end if;

    return new;
  end if;

  return case
    when tg_op = 'DELETE' then old
    else new
  end;
end;
$$;

comment on function app.enforce_lesson_exercise_schedule_lock() is
  'Blocks exercise schedule-affecting edits after enrollment except Phase 1C backend-authorized tail appends and Phase 2A backend-authorized deferred hard delete of already-retired exercises.';

create or replace function app.reject_lesson_exercise_media_mutation_until_enabled()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_safe_authority text;
  v_safe_exercise_id uuid;
begin
  v_safe_authority := coalesce(
    current_setting('app.safe_removal_authority', true),
    ''
  );

  begin
    v_safe_exercise_id := nullif(current_setting('app.safe_removal_exercise_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_exercise_id := null;
  end;

  if tg_op = 'DELETE'
     and v_safe_authority = 'phase_2a_deferred_hard_delete'
     and (v_safe_exercise_id is null or v_safe_exercise_id = old.exercise_id) then
    return old;
  end if;

  raise exception
    'lesson exercise media is disabled until exercise media ownership contract is complete'
    using errcode = 'object_not_in_prerequisite_state';
end;
$$;

comment on function app.reject_lesson_exercise_media_mutation_until_enabled() is
  'Blocks ordinary exercise media mutation. Phase 2A deferred hard delete may remove placement rows only under backend authority.';

create or replace function app.enforce_custom_drip_lesson_structure_lock()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_safe_authority text;
  v_safe_course_id uuid;
  v_safe_lesson_id uuid;
begin
  v_safe_authority := coalesce(
    current_setting('app.safe_removal_authority', true),
    ''
  );

  begin
    v_safe_course_id := nullif(current_setting('app.safe_removal_course_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_course_id := null;
  end;
  begin
    v_safe_lesson_id := nullif(current_setting('app.safe_removal_lesson_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_lesson_id := null;
  end;

  if tg_op = 'INSERT' then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = new.course_id
    )
    and app.course_custom_drip_schedule_is_locked(new.course_id) then
      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        new.course_id;
    end if;

    return new;
  end if;

  if tg_op = 'DELETE' then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = old.course_id
    )
    and app.course_custom_drip_schedule_is_locked(old.course_id) then
      if v_safe_authority = 'phase_2a_deferred_hard_delete'
         and v_safe_course_id = old.course_id
         and v_safe_lesson_id = old.id
         and old.retired = true then
        return old;
      end if;

      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        old.course_id;
    end if;

    return old;
  end if;

  if new.course_id is distinct from old.course_id
     or new.position is distinct from old.position then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = old.course_id
    )
    and app.course_custom_drip_schedule_is_locked(old.course_id) then
      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        old.course_id;
    end if;

    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = new.course_id
    )
    and app.course_custom_drip_schedule_is_locked(new.course_id) then
      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        new.course_id;
    end if;
  end if;

  return new;
end;
$$;

comment on function app.enforce_custom_drip_lesson_structure_lock() is
  'Blocks custom-drip lesson insert/delete/reorder after enrollment except backend-authorized Phase 2A deferred hard delete of already-retired tail lessons.';
