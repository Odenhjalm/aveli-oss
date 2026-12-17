do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_enrollment_lesson_basis_quality'
  ) then
    create type app.intro_enrollment_lesson_basis_quality as enum (
      'runtime_enrollment',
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
       and t.typname = 'intro_enrollment_lesson_basis_event_type'
  ) then
    create type app.intro_enrollment_lesson_basis_event_type as enum (
      'created',
      'capture_replayed',
      'historical_imported',
      'source_quality_reviewed',
      'correction_requested',
      'correction_accepted',
      'correction_rejected'
    );
  end if;
end $$;

create table if not exists app.intro_enrollment_lesson_basis (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  intro_enrollment_id uuid not null,
  intro_course_id uuid not null,
  enrollment_granted_at timestamptz not null,
  ordered_required_lesson_ids uuid[] not null,
  final_lesson_id uuid not null,
  final_lesson_position integer not null,
  final_lesson_identity_snapshot jsonb not null,
  required_lesson_snapshot jsonb not null,
  course_shape_hash text not null,
  source_authority_version text not null,
  basis_quality app.intro_enrollment_lesson_basis_quality not null,
  idempotency_key_hash text not null,
  source_evidence_snapshot jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint intro_enrollment_lesson_basis_pkey
    primary key (id),

  constraint ielb_user_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint ielb_intro_enrollment_fkey
    foreign key (intro_enrollment_id)
    references app.course_enrollments (id)
    on delete restrict,

  constraint ielb_intro_course_fkey
    foreign key (intro_course_id)
    references app.courses (id)
    on delete restrict,

  constraint ielb_final_lesson_course_fkey
    foreign key (final_lesson_id, intro_course_id)
    references app.lessons (id, course_id)
    on delete restrict,

  constraint ielb_intro_enrollment_key
    unique (intro_enrollment_id),

  constraint ielb_idempotency_key_hash_key
    unique (idempotency_key_hash),

  constraint ielb_final_lesson_position_check
    check (final_lesson_position >= 1),

  constraint ielb_ordered_required_lesson_ids_check
    check (
      coalesce(array_length(ordered_required_lesson_ids, 1), 0) > 0
      and array_position(ordered_required_lesson_ids, null::uuid) is null
    ),

  constraint ielb_final_lesson_in_required_ids_check
    check (array_position(ordered_required_lesson_ids, final_lesson_id) is not null),

  constraint ielb_final_lesson_last_required_id_check
    check (
      ordered_required_lesson_ids[
        array_length(ordered_required_lesson_ids, 1)
      ] = final_lesson_id
    ),

  constraint ielb_final_lesson_identity_snapshot_check
    check (jsonb_typeof(final_lesson_identity_snapshot) = 'object'),

  constraint ielb_required_lesson_snapshot_check
    check (jsonb_typeof(required_lesson_snapshot) = 'array'),

  constraint ielb_source_evidence_snapshot_check
    check (jsonb_typeof(source_evidence_snapshot) = 'object'),

  constraint ielb_course_shape_hash_check
    check (course_shape_hash ~ '^[0-9a-f]{64}$'),

  constraint ielb_source_authority_version_check
    check (source_authority_version ~ '^[A-Za-z0-9_.:-]{1,128}$'),

  constraint ielb_idempotency_key_hash_check
    check (idempotency_key_hash ~ '^[0-9a-f]{64}$'),

  constraint ielb_created_updated_order_check
    check (updated_at >= created_at)
);

create index if not exists ielb_user_course_created_idx
  on app.intro_enrollment_lesson_basis (
    user_id,
    intro_course_id,
    created_at desc,
    id
  );

create index if not exists ielb_intro_course_enrollment_granted_idx
  on app.intro_enrollment_lesson_basis (
    intro_course_id,
    enrollment_granted_at desc,
    id
  );

create index if not exists ielb_final_lesson_created_idx
  on app.intro_enrollment_lesson_basis (
    final_lesson_id,
    created_at desc,
    id
  );

create index if not exists ielb_basis_quality_created_idx
  on app.intro_enrollment_lesson_basis (
    basis_quality,
    created_at desc,
    id
  );

create or replace function app.enforce_intro_enrollment_lesson_basis_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_enrollment_user_id uuid;
  v_enrollment_course_id uuid;
  v_enrollment_source text;
  v_enrollment_granted_at timestamptz;
  v_required_enrollment_source text;
  v_snapshot_lesson_ids uuid[];
  v_uuid_re constant text :=
    '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$';
begin
  if tg_op = 'DELETE' then
    raise exception
      'intro_enrollment_lesson_basis rows are non-deletable source truth';
  end if;

  if tg_op = 'UPDATE' then
    raise exception
      'intro_enrollment_lesson_basis rows are immutable source truth in M1B';
  end if;

  new.created_at := coalesce(new.created_at, clock_timestamp());
  new.updated_at := coalesce(new.updated_at, new.created_at);

  select
      ce.user_id,
      ce.course_id,
      ce.source::text,
      ce.granted_at,
      c.required_enrollment_source::text
    into
      v_enrollment_user_id,
      v_enrollment_course_id,
      v_enrollment_source,
      v_enrollment_granted_at,
      v_required_enrollment_source
  from app.course_enrollments as ce
  join app.courses as c
    on c.id = ce.course_id
  where ce.id = new.intro_enrollment_id
  for key share;

  if not found then
    raise exception
      'intro enrollment lesson basis requires an existing intro enrollment';
  end if;

  if v_enrollment_user_id is distinct from new.user_id then
    raise exception
      'intro enrollment lesson basis user_id must match enrollment user_id';
  end if;

  if v_enrollment_course_id is distinct from new.intro_course_id then
    raise exception
      'intro enrollment lesson basis intro_course_id must match enrollment course_id';
  end if;

  if v_enrollment_granted_at is distinct from new.enrollment_granted_at then
    raise exception
      'intro enrollment lesson basis enrollment_granted_at must match enrollment granted_at';
  end if;

  if v_required_enrollment_source is distinct from 'intro'
     or v_enrollment_source is distinct from v_required_enrollment_source then
    raise exception
      'intro enrollment lesson basis requires an intro-classified enrollment';
  end if;

  if new.final_lesson_identity_snapshot ->> 'lesson_id'
     is distinct from new.final_lesson_id::text then
    raise exception
      'intro enrollment lesson basis final lesson snapshot must match final_lesson_id';
  end if;

  if coalesce(new.final_lesson_identity_snapshot ->> 'position', '') !~ '^[0-9]+$'
     or (new.final_lesson_identity_snapshot ->> 'position')::integer
        is distinct from new.final_lesson_position then
    raise exception
      'intro enrollment lesson basis final lesson snapshot must match final_lesson_position';
  end if;

  if jsonb_array_length(new.required_lesson_snapshot)
     <> array_length(new.ordered_required_lesson_ids, 1) then
    raise exception
      'intro enrollment lesson basis required lesson snapshot length must match ordered ids';
  end if;

  select array_agg((item.value ->> 'lesson_id')::uuid order by item.ordinality)
    into v_snapshot_lesson_ids
  from jsonb_array_elements(new.required_lesson_snapshot)
       with ordinality as item(value, ordinality)
  where item.value ? 'lesson_id'
    and item.value ->> 'lesson_id' ~ v_uuid_re;

  if v_snapshot_lesson_ids is distinct from new.ordered_required_lesson_ids then
    raise exception
      'intro enrollment lesson basis required lesson snapshot must match ordered ids';
  end if;

  if exists (
    select 1
    from unnest(new.ordered_required_lesson_ids) as required_lesson_id
    group by required_lesson_id
    having count(*) > 1
  ) then
    raise exception
      'intro enrollment lesson basis ordered required lesson ids must be unique';
  end if;

  if not exists (
    select 1
    from jsonb_array_elements(new.required_lesson_snapshot) as item(value)
    where item.value ? 'lesson_id'
      and item.value ->> 'lesson_id' ~ v_uuid_re
      and (item.value ->> 'lesson_id')::uuid = new.final_lesson_id
      and coalesce(item.value ->> 'position', '') ~ '^[0-9]+$'
      and (item.value ->> 'position')::integer = new.final_lesson_position
  ) then
    raise exception
      'intro enrollment lesson basis required lesson snapshot must include final lesson evidence';
  end if;

  return new;
end;
$$;

drop trigger if exists intro_enrollment_lesson_basis_contract
  on app.intro_enrollment_lesson_basis;

create trigger intro_enrollment_lesson_basis_contract
before insert or update or delete
on app.intro_enrollment_lesson_basis
for each row
execute function app.enforce_intro_enrollment_lesson_basis_contract();

create table if not exists app.intro_enrollment_lesson_basis_events (
  event_id uuid not null default gen_random_uuid(),
  basis_id uuid not null,
  event_type app.intro_enrollment_lesson_basis_event_type not null,
  actor_subject_id uuid,
  idempotency_key_hash text,
  event_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),

  constraint intro_enrollment_lesson_basis_events_pkey
    primary key (event_id),

  constraint ielb_events_basis_fkey
    foreign key (basis_id)
    references app.intro_enrollment_lesson_basis (id)
    on delete restrict,

  constraint ielb_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint ielb_events_hash_check
    check (
      idempotency_key_hash is null
      or idempotency_key_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint ielb_events_metadata_object_check
    check (jsonb_typeof(event_metadata) = 'object')
);

create index if not exists ielb_events_basis_idx
  on app.intro_enrollment_lesson_basis_events (
    basis_id,
    occurred_at desc,
    event_id
  );

create index if not exists ielb_events_type_idx
  on app.intro_enrollment_lesson_basis_events (
    event_type,
    occurred_at desc,
    event_id
  );

create index if not exists ielb_events_idempotency_idx
  on app.intro_enrollment_lesson_basis_events (
    idempotency_key_hash
  )
  where idempotency_key_hash is not null;

create or replace function app.prevent_intro_enrollment_lesson_basis_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'intro_enrollment_lesson_basis_events rows are append-only';
end;
$$;

drop trigger if exists intro_enrollment_lesson_basis_events_append_only
  on app.intro_enrollment_lesson_basis_events;

create trigger intro_enrollment_lesson_basis_events_append_only
before update or delete
on app.intro_enrollment_lesson_basis_events
for each row
execute function app.prevent_intro_enrollment_lesson_basis_event_mutation();

alter table app.intro_enrollment_lesson_basis
  enable row level security;

alter table app.intro_enrollment_lesson_basis_events
  enable row level security;

revoke all on table app.intro_enrollment_lesson_basis
  from public, anon, authenticated;
revoke all on table app.intro_enrollment_lesson_basis_events
  from public, anon, authenticated;

grant select, insert
  on table app.intro_enrollment_lesson_basis
  to service_role;
grant select, insert
  on table app.intro_enrollment_lesson_basis_events
  to service_role;

revoke all on function app.enforce_intro_enrollment_lesson_basis_contract()
  from public;
revoke all on function app.prevent_intro_enrollment_lesson_basis_event_mutation()
  from public;

comment on type app.intro_enrollment_lesson_basis_quality is
  'Backend-owned evidence-quality vocabulary for persisted enrollment-time intro lesson basis. Unknown quality must fail closed downstream.';

comment on type app.intro_enrollment_lesson_basis_event_type is
  'Append-only event vocabulary for enrollment-time intro lesson basis evidence. This does not implement capture, repair, or historical import behavior.';

comment on table app.intro_enrollment_lesson_basis is
  'Persisted source truth for the lesson set and final lesson identity that existed at intro enrollment time. Dark M1B substrate only: no capture, milestone generation, Home, checkout, eligibility, quiz, lesson access, drip, enrollment, payment, membership, frontend, or backfill behavior is activated by this table.';

comment on column app.intro_enrollment_lesson_basis.id is
  'Stable persisted basis id. Future milestone generation may reference this id as the enrollment-time basis source.';

comment on column app.intro_enrollment_lesson_basis.user_id is
  'Learner auth subject bound to this enrollment-time intro lesson basis.';

comment on column app.intro_enrollment_lesson_basis.intro_enrollment_id is
  'Canonical intro enrollment whose lesson basis is captured once at enrollment time.';

comment on column app.intro_enrollment_lesson_basis.intro_course_id is
  'Intro course id copied into immutable basis identity and validated against intro_enrollment_id.';

comment on column app.intro_enrollment_lesson_basis.enrollment_granted_at is
  'Canonical intro enrollment granted_at timestamp observed when the basis was captured.';

comment on column app.intro_enrollment_lesson_basis.ordered_required_lesson_ids is
  'Enrollment-time ordered required lesson identities. The last id must be final_lesson_id.';

comment on column app.intro_enrollment_lesson_basis.final_lesson_id is
  'Enrollment-time final intro lesson identity. Later course edits must not reinterpret this value.';

comment on column app.intro_enrollment_lesson_basis.final_lesson_position is
  'Enrollment-time final intro lesson position snapshot. Current app.lessons.position is not recomputed authority after creation.';

comment on column app.intro_enrollment_lesson_basis.final_lesson_identity_snapshot is
  'Immutable JSON object preserving final lesson identity evidence used for basis capture.';

comment on column app.intro_enrollment_lesson_basis.required_lesson_snapshot is
  'Immutable JSON array preserving the enrollment-time ordered required intro lesson basis.';

comment on column app.intro_enrollment_lesson_basis.course_shape_hash is
  'SHA-256 hash of the canonical enrollment-time course lesson shape snapshot.';

comment on column app.intro_enrollment_lesson_basis.source_authority_version is
  'Backend-owned basis authority/idempotency version, such as intro_enrollment_lesson_basis:v1.';

comment on column app.intro_enrollment_lesson_basis.basis_quality is
  'Backend-owned classification of basis evidence quality: runtime, historical, operator-accepted, or unknown.';

comment on column app.intro_enrollment_lesson_basis.idempotency_key_hash is
  'SHA-256 hash of the canonical basis idempotency identity for learner, intro enrollment, intro course, and source authority version.';

comment on column app.intro_enrollment_lesson_basis.source_evidence_snapshot is
  'Immutable JSON object preserving source evidence used to create the basis. This is not eligibility, Home, checkout, quiz, or frontend authority.';

comment on column app.intro_enrollment_lesson_basis.created_at is
  'Database insertion timestamp for the immutable enrollment-time intro lesson basis row.';

comment on column app.intro_enrollment_lesson_basis.updated_at is
  'Reserved timestamp kept equal to or after created_at for shape compatibility. M1B basis rows are immutable after insert.';

comment on table app.intro_enrollment_lesson_basis_events is
  'Append-only event evidence for enrollment-time intro lesson basis lifecycle and future repair review. Dark M1B substrate only; it does not implement capture or repair behavior.';

comment on column app.intro_enrollment_lesson_basis_events.basis_id is
  'Persisted basis id this append-only event describes.';

comment on column app.intro_enrollment_lesson_basis_events.event_type is
  'Backend-owned event type for basis creation, replay observation, historical import evidence, or correction review.';

comment on column app.intro_enrollment_lesson_basis_events.event_metadata is
  'Backend-owned JSON object for non-authoritative event evidence. The immutable basis row remains source truth.';
