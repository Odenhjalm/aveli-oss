do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_transition_milestone_source_quality'
  ) then
    create type app.intro_transition_milestone_source_quality as enum (
      'runtime_grant',
      'enrollment_initial_unlock',
      'legacy_backfill',
      'operator_accepted_historical',
      'unknown'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_transition_milestone_event_type'
  ) then
    create type app.intro_transition_milestone_event_type as enum (
      'created',
      'generation_replayed',
      'historical_imported',
      'source_quality_reviewed',
      'correction_requested',
      'correction_accepted',
      'correction_rejected'
    );
  end if;
end $$;

create table if not exists app.intro_transition_milestones (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  intro_enrollment_id uuid not null,
  intro_course_id uuid not null,
  final_lesson_id uuid not null,
  final_lesson_position integer not null,
  final_lesson_identity_snapshot jsonb not null,
  enrollment_time_required_lesson_snapshot jsonb not null,
  source_authority_version text not null,
  grant_source text not null,
  source_quality app.intro_transition_milestone_source_quality not null,
  observed_at timestamptz not null,
  transition_window_started_at timestamptz not null,
  transition_window_ends_at timestamptz not null,
  idempotency_key_hash text not null,
  source_evidence_snapshot jsonb not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint intro_transition_milestones_pkey
    primary key (id),

  constraint itm_user_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint itm_intro_enrollment_fkey
    foreign key (intro_enrollment_id)
    references app.course_enrollments (id)
    on delete restrict,

  constraint itm_intro_course_fkey
    foreign key (intro_course_id)
    references app.courses (id)
    on delete restrict,

  constraint itm_final_lesson_course_fkey
    foreign key (final_lesson_id, intro_course_id)
    references app.lessons (id, course_id)
    on delete restrict,

  constraint itm_final_access_fkey
    foreign key (user_id, intro_course_id, final_lesson_id)
    references app.enrollment_lesson_access (user_id, course_id, lesson_id)
    on delete restrict,

  constraint itm_intro_enrollment_key
    unique (intro_enrollment_id),

  constraint itm_idempotency_key_hash_key
    unique (idempotency_key_hash),

  constraint itm_final_lesson_position_check
    check (final_lesson_position >= 1),

  constraint itm_source_authority_version_check
    check (source_authority_version ~ '^[A-Za-z0-9_.:-]{1,128}$'),

  constraint itm_grant_source_check
    check (btrim(grant_source) <> ''),

  constraint itm_final_lesson_identity_snapshot_check
    check (jsonb_typeof(final_lesson_identity_snapshot) = 'object'),

  constraint itm_required_lesson_snapshot_check
    check (jsonb_typeof(enrollment_time_required_lesson_snapshot) = 'array'),

  constraint itm_source_evidence_snapshot_check
    check (jsonb_typeof(source_evidence_snapshot) = 'object'),

  constraint itm_idempotency_key_hash_check
    check (idempotency_key_hash ~ '^[0-9a-f]{64}$'),

  constraint itm_window_starts_observed_check
    check (transition_window_started_at = observed_at),

  constraint itm_window_exactly_seven_days_check
    check (transition_window_ends_at = transition_window_started_at + interval '7 days'),

  constraint itm_created_updated_order_check
    check (updated_at >= created_at)
);

create index if not exists itm_user_window_end_idx
  on app.intro_transition_milestones (
    user_id,
    transition_window_ends_at desc,
    id
  );

create index if not exists itm_intro_course_window_start_idx
  on app.intro_transition_milestones (
    intro_course_id,
    transition_window_started_at desc,
    id
  );

create index if not exists itm_final_lesson_observed_idx
  on app.intro_transition_milestones (
    final_lesson_id,
    observed_at desc,
    id
  );

create index if not exists itm_source_quality_observed_idx
  on app.intro_transition_milestones (
    source_quality,
    observed_at desc,
    id
  );

create index if not exists itm_transition_window_idx
  on app.intro_transition_milestones (
    transition_window_started_at,
    transition_window_ends_at,
    id
  );

create or replace function app.enforce_intro_transition_milestone_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_enrollment_user_id uuid;
  v_enrollment_course_id uuid;
  v_enrollment_source text;
  v_required_enrollment_source text;
  v_access_granted_at timestamptz;
  v_access_grant_source text;
begin
  if tg_op = 'DELETE' then
    raise exception
      'intro_transition_milestones rows are non-deletable source truth';
  end if;

  if tg_op = 'UPDATE' then
    raise exception
      'intro_transition_milestones rows are immutable source truth in M1';
  end if;

  new.created_at := coalesce(new.created_at, clock_timestamp());
  new.updated_at := coalesce(new.updated_at, new.created_at);

  select
      ce.user_id,
      ce.course_id,
      ce.source::text,
      c.required_enrollment_source::text
    into
      v_enrollment_user_id,
      v_enrollment_course_id,
      v_enrollment_source,
      v_required_enrollment_source
  from app.course_enrollments as ce
  join app.courses as c
    on c.id = ce.course_id
  where ce.id = new.intro_enrollment_id
  for key share;

  if not found then
    raise exception
      'intro transition milestone requires an existing intro enrollment';
  end if;

  if v_enrollment_user_id is distinct from new.user_id then
    raise exception
      'intro transition milestone user_id must match enrollment user_id';
  end if;

  if v_enrollment_course_id is distinct from new.intro_course_id then
    raise exception
      'intro transition milestone intro_course_id must match enrollment course_id';
  end if;

  if v_required_enrollment_source is distinct from 'intro'
     or v_enrollment_source is distinct from v_required_enrollment_source then
    raise exception
      'intro transition milestone requires an intro-classified enrollment';
  end if;

  select
      ela.granted_at,
      ela.grant_source
    into
      v_access_granted_at,
      v_access_grant_source
  from app.enrollment_lesson_access as ela
  where ela.user_id = new.user_id
    and ela.course_id = new.intro_course_id
    and ela.lesson_id = new.final_lesson_id
  for key share;

  if not found then
    raise exception
      'intro transition milestone requires final lesson identity access evidence';
  end if;

  if v_access_granted_at is distinct from new.observed_at then
    raise exception
      'intro transition milestone observed_at must match final lesson access granted_at';
  end if;

  if v_access_grant_source is distinct from new.grant_source then
    raise exception
      'intro transition milestone grant_source must match final lesson access grant_source';
  end if;

  return new;
end;
$$;

drop trigger if exists intro_transition_milestones_contract
  on app.intro_transition_milestones;

create trigger intro_transition_milestones_contract
before insert or update or delete
on app.intro_transition_milestones
for each row
execute function app.enforce_intro_transition_milestone_contract();

create table if not exists app.intro_transition_milestone_events (
  event_id uuid not null default gen_random_uuid(),
  milestone_id uuid not null,
  event_type app.intro_transition_milestone_event_type not null,
  actor_subject_id uuid,
  idempotency_key_hash text,
  event_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),

  constraint intro_transition_milestone_events_pkey
    primary key (event_id),

  constraint itm_events_milestone_fkey
    foreign key (milestone_id)
    references app.intro_transition_milestones (id)
    on delete restrict,

  constraint itm_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint itm_events_hash_check
    check (
      idempotency_key_hash is null
      or idempotency_key_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint itm_events_metadata_object_check
    check (jsonb_typeof(event_metadata) = 'object')
);

create index if not exists itm_events_milestone_idx
  on app.intro_transition_milestone_events (
    milestone_id,
    occurred_at desc,
    event_id
  );

create index if not exists itm_events_type_idx
  on app.intro_transition_milestone_events (
    event_type,
    occurred_at desc,
    event_id
  );

create index if not exists itm_events_idempotency_idx
  on app.intro_transition_milestone_events (
    idempotency_key_hash
  )
  where idempotency_key_hash is not null;

create or replace function app.prevent_intro_transition_milestone_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'intro_transition_milestone_events rows are append-only';
end;
$$;

drop trigger if exists intro_transition_milestone_events_append_only
  on app.intro_transition_milestone_events;

create trigger intro_transition_milestone_events_append_only
before update or delete
on app.intro_transition_milestone_events
for each row
execute function app.prevent_intro_transition_milestone_event_mutation();

alter table app.intro_transition_milestones
  enable row level security;

alter table app.intro_transition_milestone_events
  enable row level security;

revoke all on table app.intro_transition_milestones
  from public, anon, authenticated;
revoke all on table app.intro_transition_milestone_events
  from public, anon, authenticated;

grant select, insert
  on table app.intro_transition_milestones
  to service_role;
grant select, insert
  on table app.intro_transition_milestone_events
  to service_role;

revoke all on function app.enforce_intro_transition_milestone_contract()
  from public;
revoke all on function app.prevent_intro_transition_milestone_event_mutation()
  from public;

comment on type app.intro_transition_milestone_source_quality is
  'Backend-owned source-quality vocabulary for persisted intro transition milestone evidence. Unknown quality must fail closed downstream.';

comment on type app.intro_transition_milestone_event_type is
  'Append-only event vocabulary for intro transition milestone evidence. This does not implement repair behavior.';

comment on table app.intro_transition_milestones is
  'Persisted source truth for learner-specific intro transition milestones: the enrollment-time final intro lesson becomes available. Dark M1 substrate only: no generation, Home, checkout, eligibility, quiz, lesson access, drip, enrollment, payment, membership, frontend, or backfill behavior is activated by this table.';

comment on column app.intro_transition_milestones.id is
  'Stable persisted milestone id. Future consumers must use this id when source_authority is intro_transition_milestone.';

comment on column app.intro_transition_milestones.user_id is
  'Learner auth subject bound to this milestone.';

comment on column app.intro_transition_milestones.intro_enrollment_id is
  'Canonical intro enrollment whose enrollment-time final intro lesson became available.';

comment on column app.intro_transition_milestones.intro_course_id is
  'Intro course id copied into immutable milestone identity and validated against intro_enrollment_id.';

comment on column app.intro_transition_milestones.final_lesson_id is
  'Enrollment-time final intro lesson identity. Course edits after creation must not reinterpret this value.';

comment on column app.intro_transition_milestones.final_lesson_position is
  'Enrollment-time final intro lesson position snapshot. Current app.lessons.position is not recomputed authority after creation.';

comment on column app.intro_transition_milestones.final_lesson_identity_snapshot is
  'Immutable JSON object preserving final lesson identity evidence used for the milestone decision.';

comment on column app.intro_transition_milestones.enrollment_time_required_lesson_snapshot is
  'Immutable JSON array preserving the enrollment-time required intro lesson basis or deterministic basis reference.';

comment on column app.intro_transition_milestones.source_authority_version is
  'Backend-owned milestone authority/idempotency version, such as intro_transition_milestone:v1.';

comment on column app.intro_transition_milestones.grant_source is
  'Backend-authored grant source from app.enrollment_lesson_access for the enrollment-time final intro lesson.';

comment on column app.intro_transition_milestones.source_quality is
  'Backend-owned classification of evidence quality: runtime, initial unlock, historical, operator-accepted, or unknown.';

comment on column app.intro_transition_milestones.observed_at is
  'Observed milestone timestamp. For runtime grants this must equal app.enrollment_lesson_access.granted_at for the final lesson.';

comment on column app.intro_transition_milestones.transition_window_started_at is
  'Backend-authored transition window start. It must equal observed_at.';

comment on column app.intro_transition_milestones.transition_window_ends_at is
  'Backend-authored transition window end. It must equal transition_window_started_at plus 7 days.';

comment on column app.intro_transition_milestones.idempotency_key_hash is
  'SHA-256 hash of the canonical milestone idempotency identity for learner, intro enrollment, intro course, final lesson, and source authority version.';

comment on column app.intro_transition_milestones.source_evidence_snapshot is
  'Immutable JSON object preserving source evidence used to create the milestone. This is not eligibility, Home, checkout, quiz, or frontend authority.';

comment on table app.intro_transition_milestone_events is
  'Append-only audit evidence for intro transition milestones. It does not create milestones, repair history, generate eligibility, alter Home, initiate checkout, grant access, or mutate lesson/drip/enrollment truth.';

comment on column app.intro_transition_milestone_events.milestone_id is
  'Persisted intro transition milestone this audit event describes.';

comment on column app.intro_transition_milestone_events.event_type is
  'Backend-owned event type for milestone evidence audit.';

comment on column app.intro_transition_milestone_events.event_metadata is
  'Diagnostic evidence only. Metadata is not milestone, eligibility, Home, checkout, quiz, lesson-access, drip, enrollment, payment, membership, or frontend authority.';
