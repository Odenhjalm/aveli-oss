do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'premium_offer_family_binding_state'
  ) then
    create type app.premium_offer_family_binding_state as enum (
      'inactive',
      'active',
      'archived'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'premium_offer_family_binding_rollout_state'
  ) then
    create type app.premium_offer_family_binding_rollout_state as enum (
      'disabled',
      'dry_run',
      'write'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'premium_offer_family_binding_event_type'
  ) then
    create type app.premium_offer_family_binding_event_type as enum (
      'created',
      'activated',
      'deactivated',
      'archived',
      'rollout_changed',
      'readiness_reviewed',
      'validation_failed',
      'correction_requested',
      'correction_accepted',
      'correction_rejected'
    );
  end if;
end $$;

create table if not exists app.premium_offer_family_bindings (
  id uuid not null default gen_random_uuid(),
  course_group_id uuid not null,
  special_offer_id uuid not null,
  package_id uuid,
  campaign_id text,
  binding_state app.premium_offer_family_binding_state not null default 'inactive',
  rollout_state app.premium_offer_family_binding_rollout_state not null default 'disabled',
  source_evidence jsonb not null default '{}'::jsonb,
  readiness_snapshot jsonb not null default '{}'::jsonb,
  family_snapshot_hash text,
  offer_snapshot_hash text,
  idempotency_key_hash text not null,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  archived_at timestamptz,

  constraint premium_offer_family_bindings_pkey
    primary key (id),

  constraint pofb_course_group_fkey
    foreign key (course_group_id)
    references app.course_families (id)
    on delete restrict,

  constraint pofb_special_offer_fkey
    foreign key (special_offer_id)
    references app.special_offers (id)
    on delete restrict,

  constraint pofb_package_fkey
    foreign key (package_id)
    references app.special_offers (id)
    on delete restrict,

  constraint pofb_created_by_subject_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint pofb_updated_by_subject_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint pofb_idempotency_key_hash_key
    unique (idempotency_key_hash),

  constraint pofb_package_matches_offer_check
    check (package_id is null or package_id = special_offer_id),

  constraint pofb_campaign_id_check
    check (
      campaign_id is null
      or campaign_id ~ '^[A-Za-z0-9_.:-]{1,128}$'
    ),

  constraint pofb_source_evidence_object_check
    check (jsonb_typeof(source_evidence) = 'object'),

  constraint pofb_readiness_snapshot_object_check
    check (jsonb_typeof(readiness_snapshot) = 'object'),

  constraint pofb_family_snapshot_hash_check
    check (
      family_snapshot_hash is null
      or family_snapshot_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint pofb_offer_snapshot_hash_check
    check (
      offer_snapshot_hash is null
      or offer_snapshot_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint pofb_idempotency_key_hash_check
    check (idempotency_key_hash ~ '^[0-9a-f]{64}$'),

  constraint pofb_created_updated_order_check
    check (updated_at >= created_at),

  constraint pofb_archived_state_check
    check (
      (
        binding_state = 'archived'::app.premium_offer_family_binding_state
        and archived_at is not null
      )
      or (
        binding_state <> 'archived'::app.premium_offer_family_binding_state
        and archived_at is null
      )
    ),

  constraint pofb_non_active_disabled_rollout_check
    check (
      binding_state = 'active'::app.premium_offer_family_binding_state
      or rollout_state = 'disabled'::app.premium_offer_family_binding_rollout_state
    )
);

create unique index if not exists pofb_one_active_family_idx
  on app.premium_offer_family_bindings (course_group_id)
  where binding_state = 'active'::app.premium_offer_family_binding_state;

create unique index if not exists pofb_one_active_offer_idx
  on app.premium_offer_family_bindings (special_offer_id)
  where binding_state = 'active'::app.premium_offer_family_binding_state;

create index if not exists pofb_course_group_idx
  on app.premium_offer_family_bindings (
    course_group_id,
    created_at desc,
    id
  );

create index if not exists pofb_active_course_group_rollout_idx
  on app.premium_offer_family_bindings (
    course_group_id,
    rollout_state,
    updated_at desc,
    id
  )
  where binding_state = 'active'::app.premium_offer_family_binding_state;

create index if not exists pofb_special_offer_idx
  on app.premium_offer_family_bindings (
    special_offer_id,
    created_at desc,
    id
  );

create index if not exists pofb_campaign_idx
  on app.premium_offer_family_bindings (
    campaign_id,
    created_at desc,
    id
  )
  where campaign_id is not null;

create index if not exists pofb_rollout_binding_state_idx
  on app.premium_offer_family_bindings (
    rollout_state,
    binding_state,
    updated_at desc,
    id
  );

create or replace function app.enforce_premium_offer_family_binding_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_family_teacher_id uuid;
  v_offer_teacher_id uuid;
  v_offer_lifecycle_status text;
begin
  if tg_op = 'DELETE' then
    raise exception
      'premium_offer_family_bindings rows are non-deletable source truth';
  end if;

  if tg_op = 'INSERT' then
    new.created_at := coalesce(new.created_at, clock_timestamp());
    new.updated_at := coalesce(new.updated_at, new.created_at);
  end if;

  if tg_op = 'UPDATE' then
    if old.id is distinct from new.id
       or old.course_group_id is distinct from new.course_group_id
       or old.special_offer_id is distinct from new.special_offer_id
       or old.package_id is distinct from new.package_id
       or old.campaign_id is distinct from new.campaign_id
       or old.idempotency_key_hash is distinct from new.idempotency_key_hash
       or old.created_by_subject_id is distinct from new.created_by_subject_id
       or old.created_at is distinct from new.created_at then
      raise exception
        'premium offer family binding identity fields are immutable';
    end if;

    if old.binding_state = 'archived'::app.premium_offer_family_binding_state
       and new.binding_state is distinct from old.binding_state then
      raise exception
        'archived premium offer family bindings cannot be reactivated';
    end if;

    new.updated_at := coalesce(new.updated_at, clock_timestamp());
  end if;

  select cf.teacher_id,
         so.teacher_id,
         so.lifecycle_status
    into v_family_teacher_id,
         v_offer_teacher_id,
         v_offer_lifecycle_status
    from app.course_families as cf
    join app.special_offers as so
      on so.id = new.special_offer_id
   where cf.id = new.course_group_id
   for key share;

  if not found then
    raise exception
      'premium offer family binding requires existing course family and special offer';
  end if;

  if v_family_teacher_id is distinct from v_offer_teacher_id then
    raise exception
      'premium offer family binding requires family and offer ownership alignment';
  end if;

  if new.binding_state = 'active'::app.premium_offer_family_binding_state
     and v_offer_lifecycle_status = 'archived' then
    raise exception
      'active premium offer family binding cannot target an archived Special Offer';
  end if;

  return new;
end;
$$;

drop trigger if exists premium_offer_family_bindings_contract
  on app.premium_offer_family_bindings;

create trigger premium_offer_family_bindings_contract
before insert or update or delete
on app.premium_offer_family_bindings
for each row
execute function app.enforce_premium_offer_family_binding_contract();

create table if not exists app.premium_offer_family_binding_events (
  event_id uuid not null default gen_random_uuid(),
  binding_id uuid not null,
  event_type app.premium_offer_family_binding_event_type not null,
  previous_binding_state app.premium_offer_family_binding_state,
  next_binding_state app.premium_offer_family_binding_state,
  previous_rollout_state app.premium_offer_family_binding_rollout_state,
  next_rollout_state app.premium_offer_family_binding_rollout_state,
  actor_subject_id uuid,
  idempotency_key_hash text,
  event_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),

  constraint premium_offer_family_binding_events_pkey
    primary key (event_id),

  constraint pofb_events_binding_fkey
    foreign key (binding_id)
    references app.premium_offer_family_bindings (id)
    on delete restrict,

  constraint pofb_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint pofb_events_hash_check
    check (
      idempotency_key_hash is null
      or idempotency_key_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint pofb_events_metadata_object_check
    check (jsonb_typeof(event_metadata) = 'object'),

  constraint pofb_events_binding_transition_check
    check (
      event_type not in (
        'activated',
        'deactivated',
        'archived'
      )
      or next_binding_state is not null
    ),

  constraint pofb_events_rollout_transition_check
    check (
      event_type <> 'rollout_changed'
      or next_rollout_state is not null
    )
);

create index if not exists pofb_events_binding_idx
  on app.premium_offer_family_binding_events (
    binding_id,
    occurred_at desc,
    event_id
  );

create index if not exists pofb_events_type_idx
  on app.premium_offer_family_binding_events (
    event_type,
    occurred_at desc,
    event_id
  );

create index if not exists pofb_events_actor_idx
  on app.premium_offer_family_binding_events (
    actor_subject_id,
    occurred_at desc,
    event_id
  )
  where actor_subject_id is not null;

create index if not exists pofb_events_idempotency_idx
  on app.premium_offer_family_binding_events (
    idempotency_key_hash
  )
  where idempotency_key_hash is not null;

create or replace function app.prevent_premium_offer_family_binding_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'premium_offer_family_binding_events rows are append-only';
end;
$$;

drop trigger if exists premium_offer_family_binding_events_append_only
  on app.premium_offer_family_binding_events;

create trigger premium_offer_family_binding_events_append_only
before update or delete
on app.premium_offer_family_binding_events
for each row
execute function app.prevent_premium_offer_family_binding_event_mutation();

alter table app.premium_offer_family_bindings
  enable row level security;

alter table app.premium_offer_family_binding_events
  enable row level security;

revoke all on table app.premium_offer_family_bindings
  from public, anon, authenticated;
revoke all on table app.premium_offer_family_binding_events
  from public, anon, authenticated;

grant select, insert, update
  on table app.premium_offer_family_bindings
  to service_role;
grant select, insert
  on table app.premium_offer_family_binding_events
  to service_role;

revoke all on function app.enforce_premium_offer_family_binding_contract()
  from public;
revoke all on function app.prevent_premium_offer_family_binding_event_mutation()
  from public;

comment on type app.premium_offer_family_binding_state is
  'Backend-owned lifecycle state for Premium Offer Family Binding. Non-active states must fail closed for eligibility generation.';

comment on type app.premium_offer_family_binding_rollout_state is
  'Backend-owned rollout state for Premium Offer Family Binding. Default disabled posture creates no eligibility, Home, or checkout behavior.';

comment on type app.premium_offer_family_binding_event_type is
  'Append-only audit vocabulary for Premium Offer Family Binding lifecycle, rollout, readiness review, validation, and correction events.';

comment on table app.premium_offer_family_bindings is
  'Canonical backend-owned mapping from course family to Premium Offer package for future milestone-driven eligibility. Dark substrate only: no binding rows, eligibility writes, Home events, checkout behavior, frontend behavior, payments, membership, course access, runtime config, or backfill are activated by this table.';

comment on column app.premium_offer_family_bindings.course_group_id is
  'Canonical course-family id from app.course_families.id. Future eligibility resolves this from the intro_transition_milestone intro_course_id read path.';

comment on column app.premium_offer_family_bindings.special_offer_id is
  'Canonical Special Offer id selected for the family binding. This is binding identity, not checkout authorization by itself.';

comment on column app.premium_offer_family_bindings.package_id is
  'Optional package identity for V1. If present, it must equal special_offer_id because Special Offer package composition is currently owned by app.special_offer_courses.';

comment on column app.premium_offer_family_bindings.campaign_id is
  'Optional backend-owned campaign identity. The database stores only validated identity text and does not infer campaigns from share links or provider ids.';

comment on column app.premium_offer_family_bindings.binding_state is
  'Lifecycle state for the binding. Only active bindings may be considered by future eligibility, subject to runtime readiness checks.';

comment on column app.premium_offer_family_bindings.rollout_state is
  'Rollout state for future eligibility consumption. Non-active bindings must remain disabled; active dry_run/write still require runtime validation.';

comment on column app.premium_offer_family_bindings.readiness_snapshot is
  'JSON object preserving last reviewed readiness evidence. Runtime validation remains the authority before dry-run or write eligibility use.';

comment on column app.premium_offer_family_bindings.family_snapshot_hash is
  'Optional lowercase SHA-256 hash of the course-family evidence snapshot reviewed for this binding.';

comment on column app.premium_offer_family_bindings.offer_snapshot_hash is
  'Optional lowercase SHA-256 hash of the Special Offer/package evidence snapshot reviewed for this binding.';

comment on column app.premium_offer_family_bindings.idempotency_key_hash is
  'Lowercase SHA-256 hash of deterministic binding identity for family, offer, package, campaign, and authority version.';

comment on column app.premium_offer_family_bindings.archived_at is
  'Archive timestamp required only for archived bindings. Archived bindings must not be reactivated.';

comment on table app.premium_offer_family_binding_events is
  'Append-only audit ledger for Premium Offer Family Binding lifecycle, rollout, readiness, validation, and correction review. Dark substrate only; it emits no Home events and creates no eligibility rows.';

comment on column app.premium_offer_family_binding_events.binding_id is
  'Premium Offer Family Binding row described by this audit event.';

comment on column app.premium_offer_family_binding_events.event_type is
  'Backend-owned event type for binding creation, activation, deactivation, archival, rollout changes, readiness review, validation failure, or correction review.';

comment on column app.premium_offer_family_binding_events.event_metadata is
  'Backend-owned JSON object for event evidence. The binding row remains current source authority.';
