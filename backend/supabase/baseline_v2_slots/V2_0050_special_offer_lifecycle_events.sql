create table if not exists app.special_offer_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  event_sequence bigint generated always as identity unique,
  special_offer_id uuid not null,
  previous_lifecycle_status text not null,
  next_lifecycle_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint special_offer_lifecycle_events_pkey primary key (id),

  constraint special_offer_lifecycle_events_offer_id_fkey
    foreign key (special_offer_id)
    references app.special_offers (id),

  constraint special_offer_lifecycle_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id),

  constraint special_offer_lifecycle_events_previous_status_check
    check (previous_lifecycle_status in ('active', 'stopped', 'archived')),

  constraint special_offer_lifecycle_events_next_status_check
    check (next_lifecycle_status in ('active', 'stopped', 'archived')),

  constraint special_offer_lifecycle_events_transition_check
    check (
      (
        previous_lifecycle_status = 'active'
        and next_lifecycle_status in ('stopped', 'archived')
      )
      or (
        previous_lifecycle_status = 'stopped'
        and next_lifecycle_status = 'archived'
      )
    ),

  constraint special_offer_lifecycle_events_reason_code_check
    check (
      reason_code is null
      or (
        btrim(reason_code) <> ''
        and reason_code = lower(reason_code)
        and reason_code ~ '^[a-z0-9_.:-]+$'
      )
    ),

  constraint special_offer_lifecycle_events_request_id_check
    check (
      request_id is null
      or (
        btrim(request_id) <> ''
        and char_length(request_id) <= 128
      )
    ),

  constraint special_offer_lifecycle_events_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index if not exists special_offer_lifecycle_events_request_key
  on app.special_offer_lifecycle_events (special_offer_id, request_id)
  where request_id is not null;

create index if not exists special_offer_lifecycle_events_offer_sequence_idx
  on app.special_offer_lifecycle_events (
    special_offer_id,
    event_sequence
  );

create index if not exists special_offer_lifecycle_events_offer_recent_idx
  on app.special_offer_lifecycle_events (
    special_offer_id,
    occurred_at desc,
    event_sequence desc
  );

create index if not exists special_offer_lifecycle_events_actor_recent_idx
  on app.special_offer_lifecycle_events (
    actor_subject_id,
    occurred_at desc,
    event_sequence desc
  )
  where actor_subject_id is not null;

create or replace function app.reject_special_offer_lifecycle_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'special_offer_lifecycle_events rows are append-only';
end;
$$;

drop trigger if exists special_offer_lifecycle_events_append_only
  on app.special_offer_lifecycle_events;

create trigger special_offer_lifecycle_events_append_only
before update or delete
on app.special_offer_lifecycle_events
for each row
execute function app.reject_special_offer_lifecycle_event_mutation();

comment on table app.special_offer_lifecycle_events is
  'Append-only Special Offer lifecycle transition audit ledger for future stop/archive/replacement flows. It preserves lifecycle history only; app.special_offers.lifecycle_status remains current-state truth. This table does not activate checkout, orders, payments, settlement, fulfillment, enrollment, or mixed-feed discovery.';

comment on column app.special_offer_lifecycle_events.id is
  'Stable lifecycle event identifier.';

comment on column app.special_offer_lifecycle_events.event_sequence is
  'Database-generated monotonic sequence for deterministic lifecycle-event ordering.';

comment on column app.special_offer_lifecycle_events.special_offer_id is
  'Special Offer identity whose lifecycle transition was recorded. The ledger row is audit evidence only and does not update current offer state.';

comment on column app.special_offer_lifecycle_events.previous_lifecycle_status is
  'Lifecycle status observed before the transition. Must be supplied by future backend runtime in the same transaction as the current-state change.';

comment on column app.special_offer_lifecycle_events.next_lifecycle_status is
  'Lifecycle status observed after the transition. Allowed baseline transitions are active to stopped, active to archived, and stopped to archived.';

comment on column app.special_offer_lifecycle_events.actor_subject_id is
  'Optional backend-authenticated actor subject that requested or performed the lifecycle transition. Referenced actor subjects cannot be deleted through normal FK action because lifecycle audit rows are append-only.';

comment on column app.special_offer_lifecycle_events.reason_code is
  'Optional normalized backend-owned reason code for lifecycle audit and support context.';

comment on column app.special_offer_lifecycle_events.request_id is
  'Optional backend-owned idempotency/correlation key. When supplied, it is unique per Special Offer.';

comment on column app.special_offer_lifecycle_events.metadata is
  'Optional structured audit metadata. Must be a JSON object and must not be used as current Special Offer state truth.';

comment on column app.special_offer_lifecycle_events.occurred_at is
  'Backend-owned lifecycle transition occurrence timestamp.';

comment on column app.special_offer_lifecycle_events.created_at is
  'Database insertion timestamp for append-only lifecycle audit evidence.';
