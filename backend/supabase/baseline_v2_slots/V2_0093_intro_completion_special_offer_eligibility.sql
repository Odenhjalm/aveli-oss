do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_completion_special_offer_eligibility_state'
  ) then
    create type app.intro_completion_special_offer_eligibility_state as enum (
      'active',
      'expired',
      'consumed',
      'blocked',
      'revoked'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_completion_special_offer_action_status'
  ) then
    create type app.intro_completion_special_offer_action_status as enum (
      'unavailable',
      'available',
      'blocked'
    );
  end if;

  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'intro_completion_special_offer_event_type'
  ) then
    create type app.intro_completion_special_offer_event_type as enum (
      'created',
      'generation_replayed',
      'state_changed',
      'action_changed',
      'checkout_revalidated',
      'consumed',
      'expired',
      'blocked',
      'revoked'
    );
  end if;
end $$;

create table if not exists app.intro_completion_special_offer_eligibilities (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  intro_enrollment_id uuid not null,
  intro_course_id uuid not null,
  special_offer_id uuid not null,
  package_id uuid,
  offer_config_id text not null,
  campaign_id text,
  completion_basis jsonb not null,
  completion_basis_hash text not null,
  idempotency_key_hash text not null,
  eligibility_started_at timestamptz not null,
  eligibility_ends_at timestamptz not null,
  state app.intro_completion_special_offer_eligibility_state
    not null default 'active',
  action_status app.intro_completion_special_offer_action_status
    not null default 'unavailable',
  action_block_reason text,
  consumed_at timestamptz,
  consumed_order_id uuid,
  expired_at timestamptz,
  revoked_at timestamptz,
  revoked_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint intro_completion_special_offer_eligibilities_pkey
    primary key (id),

  constraint icsoe_user_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint icsoe_enrollment_fkey
    foreign key (intro_enrollment_id)
    references app.course_enrollments (id)
    on delete restrict,

  constraint icsoe_course_fkey
    foreign key (intro_course_id)
    references app.courses (id)
    on delete restrict,

  constraint icsoe_special_offer_fkey
    foreign key (special_offer_id)
    references app.special_offers (id)
    on delete restrict,

  constraint icsoe_package_fkey
    foreign key (package_id)
    references app.special_offers (id)
    on delete restrict,

  constraint icsoe_consumed_order_fkey
    foreign key (consumed_order_id)
    references app.orders (id)
    on delete restrict,

  constraint icsoe_idempotency_key_hash_key
    unique (idempotency_key_hash),

  constraint icsoe_user_enrollment_config_key
    unique (user_id, intro_enrollment_id, offer_config_id),

  constraint icsoe_offer_config_id_check
    check (offer_config_id ~ '^[A-Za-z0-9_.:-]{1,128}$'),

  constraint icsoe_campaign_id_check
    check (
      campaign_id is null
      or campaign_id ~ '^[A-Za-z0-9_.:-]{1,128}$'
    ),

  constraint icsoe_package_matches_offer_check
    check (
      package_id is null
      or package_id = special_offer_id
    ),

  constraint icsoe_completion_basis_object_check
    check (jsonb_typeof(completion_basis) = 'object'),

  constraint icsoe_completion_basis_hash_check
    check (completion_basis_hash ~ '^[0-9a-f]{64}$'),

  constraint icsoe_idempotency_key_hash_check
    check (idempotency_key_hash ~ '^[0-9a-f]{64}$'),

  constraint icsoe_window_exactly_seven_days_check
    check (eligibility_ends_at = eligibility_started_at + interval '7 days'),

  constraint icsoe_created_updated_order_check
    check (updated_at >= created_at),

  constraint icsoe_action_available_check
    check (
      action_status <> 'available'
      or (
        state = 'active'
        and action_block_reason is null
      )
    ),

  constraint icsoe_action_block_reason_check
    check (
      (
        action_status = 'blocked'
        and action_block_reason is not null
        and btrim(action_block_reason) <> ''
      )
      or (
        action_status <> 'blocked'
        and (
          action_block_reason is null
          or btrim(action_block_reason) <> ''
        )
      )
    ),

  constraint icsoe_blocked_state_action_check
    check (
      state <> 'blocked'
      or action_status = 'blocked'
    ),

  constraint icsoe_terminal_action_check
    check (
      state not in ('expired', 'consumed', 'revoked')
      or action_status <> 'available'
    ),

  constraint icsoe_consumed_state_check
    check (
      (
        state = 'consumed'
        and consumed_at is not null
      )
      or (
        state <> 'consumed'
        and consumed_at is null
        and consumed_order_id is null
      )
    ),

  constraint icsoe_expired_state_check
    check (
      (
        state = 'expired'
        and expired_at is not null
      )
      or (
        state <> 'expired'
        and expired_at is null
      )
    ),

  constraint icsoe_revoked_state_check
    check (
      (
        state = 'revoked'
        and revoked_at is not null
      )
      or (
        state <> 'revoked'
        and revoked_at is null
        and revoked_reason is null
      )
    ),

  constraint icsoe_revoked_reason_check
    check (
      revoked_reason is null
      or btrim(revoked_reason) <> ''
    )
);

create index if not exists icsoe_user_active_idx
  on app.intro_completion_special_offer_eligibilities (
    user_id,
    eligibility_ends_at,
    id
  )
  where state = 'active';

create index if not exists icsoe_user_expiry_idx
  on app.intro_completion_special_offer_eligibilities (
    user_id,
    eligibility_ends_at desc,
    state
  );

create index if not exists icsoe_intro_enrollment_idx
  on app.intro_completion_special_offer_eligibilities (
    intro_enrollment_id
  );

create index if not exists icsoe_intro_course_idx
  on app.intro_completion_special_offer_eligibilities (
    intro_course_id,
    eligibility_started_at desc
  );

create index if not exists icsoe_offer_config_idx
  on app.intro_completion_special_offer_eligibilities (
    special_offer_id,
    offer_config_id,
    eligibility_started_at desc
  );

create index if not exists icsoe_package_config_idx
  on app.intro_completion_special_offer_eligibilities (
    package_id,
    offer_config_id,
    eligibility_started_at desc
  )
  where package_id is not null;

create index if not exists icsoe_campaign_idx
  on app.intro_completion_special_offer_eligibilities (
    campaign_id,
    eligibility_started_at desc
  )
  where campaign_id is not null;

create index if not exists icsoe_expiry_worker_idx
  on app.intro_completion_special_offer_eligibilities (
    eligibility_ends_at,
    id
  )
  where state = 'active';

create index if not exists icsoe_checkout_revalidation_idx
  on app.intro_completion_special_offer_eligibilities (
    user_id,
    special_offer_id,
    state,
    eligibility_ends_at
  );

create or replace function app.enforce_icsoe_row_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_enrollment_user_id uuid;
  v_enrollment_course_id uuid;
  v_enrollment_source text;
  v_required_enrollment_source text;
begin
  if tg_op = 'DELETE' then
    raise exception
      'intro_completion_special_offer_eligibilities rows are non-deletable source truth';
  end if;

  if tg_op = 'INSERT' then
    new.created_at := coalesce(new.created_at, clock_timestamp());
    new.updated_at := coalesce(new.updated_at, new.created_at);
  end if;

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
      'intro-completion eligibility requires an existing intro enrollment';
  end if;

  if v_enrollment_user_id is distinct from new.user_id then
    raise exception
      'intro-completion eligibility user_id must match enrollment user_id';
  end if;

  if v_enrollment_course_id is distinct from new.intro_course_id then
    raise exception
      'intro-completion eligibility intro_course_id must match enrollment course_id';
  end if;

  if v_required_enrollment_source is distinct from 'intro'
     or v_enrollment_source is distinct from v_required_enrollment_source then
    raise exception
      'intro-completion eligibility requires an intro-classified enrollment';
  end if;

  if tg_op = 'UPDATE' then
    if new.id is distinct from old.id
       or new.user_id is distinct from old.user_id
       or new.intro_enrollment_id is distinct from old.intro_enrollment_id
       or new.intro_course_id is distinct from old.intro_course_id
       or new.special_offer_id is distinct from old.special_offer_id
       or new.package_id is distinct from old.package_id
       or new.offer_config_id is distinct from old.offer_config_id
       or new.campaign_id is distinct from old.campaign_id
       or new.completion_basis is distinct from old.completion_basis
       or new.completion_basis_hash is distinct from old.completion_basis_hash
       or new.idempotency_key_hash is distinct from old.idempotency_key_hash
       or new.eligibility_started_at is distinct from old.eligibility_started_at
       or new.eligibility_ends_at is distinct from old.eligibility_ends_at
       or new.created_at is distinct from old.created_at then
      raise exception
        'intro-completion eligibility identity, binding, basis, idempotency, and window fields are immutable';
    end if;

    if old.state in ('expired', 'consumed', 'revoked')
       and new.state is distinct from old.state then
      raise exception
        'terminal intro-completion eligibility states cannot be reopened or changed';
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists intro_completion_special_offer_eligibilities_contract
  on app.intro_completion_special_offer_eligibilities;

create trigger intro_completion_special_offer_eligibilities_contract
before insert or update or delete
on app.intro_completion_special_offer_eligibilities
for each row
execute function app.enforce_icsoe_row_contract();

create table if not exists app.intro_completion_special_offer_eligibility_events (
  event_id uuid not null default gen_random_uuid(),
  eligibility_id uuid not null,
  event_type app.intro_completion_special_offer_event_type not null,
  previous_state app.intro_completion_special_offer_eligibility_state,
  next_state app.intro_completion_special_offer_eligibility_state,
  actor_subject_id uuid,
  order_id uuid,
  idempotency_key_hash text,
  event_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),

  constraint intro_completion_special_offer_eligibility_events_pkey
    primary key (event_id),

  constraint icsoe_events_eligibility_fkey
    foreign key (eligibility_id)
    references app.intro_completion_special_offer_eligibilities (id)
    on delete restrict,

  constraint icsoe_events_actor_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint icsoe_events_order_fkey
    foreign key (order_id)
    references app.orders (id)
    on delete restrict,

  constraint icsoe_events_hash_check
    check (
      idempotency_key_hash is null
      or idempotency_key_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint icsoe_events_metadata_object_check
    check (jsonb_typeof(event_metadata) = 'object'),

  constraint icsoe_events_state_change_check
    check (
      event_type not in (
        'state_changed',
        'consumed',
        'expired',
        'blocked',
        'revoked'
      )
      or next_state is not null
    )
);

create index if not exists icsoe_events_eligibility_idx
  on app.intro_completion_special_offer_eligibility_events (
    eligibility_id,
    occurred_at desc,
    event_id
  );

create index if not exists icsoe_events_type_idx
  on app.intro_completion_special_offer_eligibility_events (
    event_type,
    occurred_at desc
  );

create index if not exists icsoe_events_actor_idx
  on app.intro_completion_special_offer_eligibility_events (
    actor_subject_id,
    occurred_at desc
  )
  where actor_subject_id is not null;

create index if not exists icsoe_events_order_idx
  on app.intro_completion_special_offer_eligibility_events (order_id)
  where order_id is not null;

create index if not exists icsoe_events_idempotency_idx
  on app.intro_completion_special_offer_eligibility_events (
    idempotency_key_hash
  )
  where idempotency_key_hash is not null;

create or replace function app.prevent_icsoe_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'intro_completion_special_offer_eligibility_events rows are append-only';
end;
$$;

drop trigger if exists intro_completion_special_offer_eligibility_events_append_only
  on app.intro_completion_special_offer_eligibility_events;

create trigger intro_completion_special_offer_eligibility_events_append_only
before update or delete
on app.intro_completion_special_offer_eligibility_events
for each row
execute function app.prevent_icsoe_event_mutation();

alter table app.intro_completion_special_offer_eligibilities
  enable row level security;

alter table app.intro_completion_special_offer_eligibility_events
  enable row level security;

revoke all on table app.intro_completion_special_offer_eligibilities
  from public, anon, authenticated;
revoke all on table app.intro_completion_special_offer_eligibility_events
  from public, anon, authenticated;

grant select, insert, update
  on table app.intro_completion_special_offer_eligibilities
  to service_role;
grant select, insert
  on table app.intro_completion_special_offer_eligibility_events
  to service_role;

revoke all on function app.enforce_icsoe_row_contract()
  from public;
revoke all on function app.prevent_icsoe_event_mutation()
  from public;

comment on type app.intro_completion_special_offer_eligibility_state is
  'Backend-owned learner intro-completion Special Offer eligibility state. This is not Home, checkout, payment, membership, lesson access, drip, or enrollment authority.';

comment on type app.intro_completion_special_offer_action_status is
  'Backend-owned action availability state for future Home Constellation special_offer event emission. Frontend must not infer action availability.';

comment on type app.intro_completion_special_offer_event_type is
  'Append-only lifecycle event vocabulary for intro-completion Special Offer eligibility evidence.';

comment on table app.intro_completion_special_offer_eligibilities is
  'Persisted source truth for learner-specific intro-completion Special Offer eligibility windows. Dark Phase 1 substrate only: no generation, Home projection, checkout, payment, membership, lesson access, drip, enrollment, or Special Offer runtime behavior is activated by this table.';

comment on column app.intro_completion_special_offer_eligibilities.id is
  'Stable persisted grant id. Home source_id must use this id when source_authority is intro_completion_special_offer_eligibility.';

comment on column app.intro_completion_special_offer_eligibilities.user_id is
  'Learner auth subject bound to this eligibility grant.';

comment on column app.intro_completion_special_offer_eligibilities.intro_enrollment_id is
  'Canonical intro enrollment that was completed. The row contract verifies user, course, and intro source alignment.';

comment on column app.intro_completion_special_offer_eligibilities.intro_course_id is
  'Intro course id copied into the immutable eligibility identity and validated against intro_enrollment_id.';

comment on column app.intro_completion_special_offer_eligibilities.special_offer_id is
  'Bound Special Offer authority. Offer lifecycle, price, sellability, checkout readiness, and provider mapping remain with the Special Offer domain.';

comment on column app.intro_completion_special_offer_eligibilities.package_id is
  'Optional V1 package binding. When present, it must alias special_offer_id and does not create independent package authority.';

comment on column app.intro_completion_special_offer_eligibilities.offer_config_id is
  'Backend-owned campaign/config identity used with user_id and intro_enrollment_id to prevent duplicate grants and replay-created windows.';

comment on column app.intro_completion_special_offer_eligibilities.campaign_id is
  'Optional campaign key for future reporting or rollout segmentation. It is not source_id authority.';

comment on column app.intro_completion_special_offer_eligibilities.completion_basis is
  'Immutable completion snapshot or deterministic basis preserving why this grant was created. Course edits after creation must not rewrite this value.';

comment on column app.intro_completion_special_offer_eligibilities.completion_basis_hash is
  'Immutable SHA-256 hash of the backend-owned completion basis representation used by future generation code.';

comment on column app.intro_completion_special_offer_eligibilities.idempotency_key_hash is
  'SHA-256 hash of the canonical idempotency identity for learner, intro enrollment, completion basis or intro course, and offer/config binding.';

comment on column app.intro_completion_special_offer_eligibilities.eligibility_started_at is
  'Backend-authored eligibility window start. Frontend clocks and Home reads are not authority.';

comment on column app.intro_completion_special_offer_eligibilities.eligibility_ends_at is
  'Backend-authored eligibility window end. Must equal eligibility_started_at plus 7 days and is the future Home countdown target.';

comment on column app.intro_completion_special_offer_eligibilities.state is
  'Backend-owned eligibility lifecycle state. Expired, consumed, and revoked states are terminal and cannot be reopened by replay.';

comment on column app.intro_completion_special_offer_eligibilities.action_status is
  'Backend-owned future action availability posture for Home render-only consumption. It does not initiate checkout.';

comment on column app.intro_completion_special_offer_eligibilities.action_block_reason is
  'Backend-owned diagnostic reason when action_status is blocked. User-facing text remains text authority, not this raw field.';

comment on column app.intro_completion_special_offer_eligibilities.consumed_at is
  'Future backend-authored timestamp when checkout/acquisition consumes this eligibility. Null in dark Phase 1.';

comment on column app.intro_completion_special_offer_eligibilities.consumed_order_id is
  'Optional future order evidence for consumed eligibility. Orders remain checkout/payment authority.';

comment on column app.intro_completion_special_offer_eligibilities.expired_at is
  'Future backend-authored timestamp when an expiry worker or reconciliation marks the persisted window expired.';

comment on column app.intro_completion_special_offer_eligibilities.revoked_at is
  'Future backend-authored revocation timestamp. Revocation does not delete source truth.';

comment on column app.intro_completion_special_offer_eligibilities.revoked_reason is
  'Future backend-owned revocation reason for operator or policy audit. User-facing text remains text authority.';

comment on table app.intro_completion_special_offer_eligibility_events is
  'Append-only audit evidence for intro-completion Special Offer eligibility lifecycle changes. It does not generate eligibility, alter Home, initiate checkout, settle payment, grant membership, or grant course access.';

comment on column app.intro_completion_special_offer_eligibility_events.eligibility_id is
  'Persisted eligibility grant id this audit event describes.';

comment on column app.intro_completion_special_offer_eligibility_events.event_type is
  'Backend-owned event type for lifecycle, generation replay, action, and checkout-revalidation evidence.';

comment on column app.intro_completion_special_offer_eligibility_events.event_metadata is
  'Diagnostic evidence only. Metadata is not eligibility, Home, checkout, payment, membership, drip, lesson-access, or enrollment authority.';
