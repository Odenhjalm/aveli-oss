create table if not exists app.communication_history_entries (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_delivery_evidence_id uuid not null,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  channel_ref text not null,
  history_sequence bigint generated always as identity,
  intent_history_sequence bigint not null,
  history_lifecycle_state text not null default 'recorded',
  history_event_type text not null,
  history_event_state text not null,
  history_event_reason text not null,
  correlation_ref text,
  history_occurred_at timestamptz not null,
  history_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  recorded_by_subject_id uuid,
  recorded_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_history_entries_pkey primary key (id),

  constraint communication_history_entries_sequence_key
    unique (history_sequence),

  constraint communication_history_entries_intent_sequence_key
    unique (communication_intent_id, intent_history_sequence),

  constraint communication_history_entries_evidence_key
    unique (communication_delivery_evidence_id),

  constraint communication_history_entries_request_key
    unique (communication_intent_id, request_id),

  constraint communication_history_entries_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_history_entries_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_history_entries_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_history_entries_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_history_entries_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_history_entries_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_history_entries_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_history_entries_recorded_by_subject_id_fkey
    foreign key (recorded_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_history_entries_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_history_entries_intent_sequence_check
    check (intent_history_sequence > 0),

  constraint communication_history_entries_lifecycle_check
    check (history_lifecycle_state in ('recorded')),

  constraint communication_history_entries_event_type_check
    check (history_event_type in ('delivery_evidence_recorded')),

  constraint communication_history_entries_event_state_check
    check (
      history_event_state in (
        'delivery_requested',
        'delivery_accepted',
        'delivery_rejected',
        'delivery_queued',
        'delivery_dispatched',
        'provider_handoff_prepared',
        'provider_handoff_deferred',
        'provider_handoff_blocked',
        'provider_handoff_unsupported',
        'provider_handoff_adapter_inactive',
        'provider_accepted',
        'provider_rejected',
        'provider_queued',
        'provider_dispatched',
        'delivered',
        'not_delivered',
        'expired'
      )
    ),

  constraint communication_history_entries_event_reason_check
    check (
      history_event_reason ~ '^[a-z0-9_.:-]+$'
      and length(history_event_reason) <= 160
    ),

  constraint communication_history_entries_correlation_ref_check
    check (
      correlation_ref is null
      or (btrim(correlation_ref) <> '' and length(correlation_ref) <= 240)
    ),

  constraint communication_history_entries_metadata_check
    check (jsonb_typeof(history_metadata) = 'object'),

  constraint communication_history_entries_no_downstream_truth_check
    check (
      not history_metadata ?| array[
        'analytics',
        'apns_token',
        'communication_projection',
        'dashboard',
        'delivery_evidence',
        'delivery_evidence_id',
        'delivery_truth',
        'email_address',
        'failure',
        'failure_classification',
        'fcm_token',
        'projection',
        'provider_response',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recovery',
        'recovery_action',
        'retry',
        'retry_attempt',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result',
        'transport_send'
      ]
    ),

  constraint communication_history_entries_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_history_entries_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_history_events (
  id uuid not null default gen_random_uuid(),
  communication_history_id uuid not null,
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  history_event_sequence bigint not null,
  event_type text not null,
  actor_subject_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_history_events_pkey primary key (id),

  constraint communication_history_events_sequence_key
    unique (event_sequence),

  constraint communication_history_events_intent_sequence_key
    unique (communication_intent_id, history_event_sequence),

  constraint communication_history_events_request_key
    unique (communication_intent_id, request_id),

  constraint communication_history_events_history_id_fkey
    foreign key (communication_history_id)
    references app.communication_history_entries (id)
    on delete cascade,

  constraint communication_history_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_history_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_history_events_type_check
    check (event_type in ('history_recorded')),

  constraint communication_history_events_sequence_check
    check (history_event_sequence > 0),

  constraint communication_history_events_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_history_events_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_history_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_history_events_no_downstream_truth_check
    check (
      not audit_metadata ?| array[
        'analytics',
        'communication_projection',
        'dashboard',
        'delivery_truth',
        'failure',
        'failure_classification',
        'projection',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recovery',
        'recovery_action',
        'retry',
        'retry_attempt',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result',
        'transport_send'
      ]
    )
);

create index if not exists communication_history_entries_intent_time_idx
  on app.communication_history_entries (
    communication_intent_id,
    history_occurred_at,
    intent_history_sequence,
    id
  );

create index if not exists communication_history_entries_recipient_idx
  on app.communication_history_entries (
    communication_recipient_id,
    history_occurred_at,
    id
  );

create index if not exists communication_history_entries_subject_idx
  on app.communication_history_entries (
    subject_id,
    history_occurred_at,
    id
  );

create index if not exists communication_history_events_history_idx
  on app.communication_history_events (
    communication_history_id,
    history_event_sequence
  );

create or replace function app.prevent_communication_history_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'communication history rows are append-only';
end;
$$;

drop trigger if exists communication_history_entries_append_only
  on app.communication_history_entries;

create trigger communication_history_entries_append_only
before update or delete
on app.communication_history_entries
for each row
execute function app.prevent_communication_history_mutation();

drop trigger if exists communication_history_events_append_only
  on app.communication_history_events;

create trigger communication_history_events_append_only
before update or delete
on app.communication_history_events
for each row
execute function app.prevent_communication_history_mutation();

comment on table app.communication_history_entries is
  'CP.11 canonical Communication History Engine ledger. Preserves immutable communication chronology from Delivery Evidence without retry, recovery, failure interpretation, projection, provider truth, transport, or frontend authority.';

comment on table app.communication_history_events is
  'CP.11 Communication History audit events. Events prove history recording without becoming retry, recovery, projection, analytics, dashboard, or frontend authority.';
