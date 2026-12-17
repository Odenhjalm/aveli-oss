create table if not exists app.communication_projections (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_delivery_evidence_id uuid not null,
  communication_history_id uuid not null,
  communication_retry_id uuid,
  communication_recovery_id uuid,
  communication_recovery_action_id uuid,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  channel_ref text not null,
  surface_ref text not null,
  projection_context_ref text not null default 'default',
  projection_sequence bigint generated always as identity,
  intent_projection_sequence bigint not null,
  surface_projection_sequence bigint not null,
  projection_lifecycle_state text not null default 'fresh',
  visibility_state text not null default 'visible',
  presentation_state text not null default 'informational',
  projection_reason text not null,
  source_history_event_state text not null,
  source_evidence_state text not null,
  retry_lifecycle_state text,
  recovery_lifecycle_state text,
  recovery_action_state text,
  correlation_ref text,
  projection_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  projected_by_subject_id uuid,
  projected_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_projections_pkey primary key (id),

  constraint communication_projections_sequence_key
    unique (projection_sequence),

  constraint communication_projections_intent_sequence_key
    unique (communication_intent_id, intent_projection_sequence),

  constraint communication_projections_surface_sequence_key
    unique (surface_ref, projection_context_ref, surface_projection_sequence),

  constraint communication_projections_history_surface_context_key
    unique (communication_history_id, surface_ref, projection_context_ref),

  constraint communication_projections_request_key
    unique (communication_intent_id, request_id),

  constraint communication_projections_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_projections_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_projections_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_projections_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_projections_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_projections_history_id_fkey
    foreign key (communication_history_id)
    references app.communication_history_entries (id)
    on delete cascade,

  constraint communication_projections_retry_id_fkey
    foreign key (communication_retry_id)
    references app.communication_retries (id)
    on delete set null,

  constraint communication_projections_recovery_id_fkey
    foreign key (communication_recovery_id)
    references app.communication_recoveries (id)
    on delete set null,

  constraint communication_projections_recovery_action_id_fkey
    foreign key (communication_recovery_action_id)
    references app.communication_recovery_actions (id)
    on delete set null,

  constraint communication_projections_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_projections_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_projections_projected_by_subject_id_fkey
    foreign key (projected_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_projections_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_projections_surface_ref_check
    check (
      surface_ref in (
        'home',
        'celestial_timeline',
        'teacher_classroom',
        'learner_classroom',
        'push',
        'email',
        'in_app',
        'marketplace',
        'bookings_sittningar',
        'community'
      )
    ),

  constraint communication_projections_context_ref_check
    check (
      btrim(projection_context_ref) <> ''
      and length(projection_context_ref) <= 160
    ),

  constraint communication_projections_intent_sequence_check
    check (intent_projection_sequence > 0),

  constraint communication_projections_surface_sequence_check
    check (surface_projection_sequence > 0),

  constraint communication_projections_lifecycle_check
    check (
      projection_lifecycle_state in (
        'fresh',
        'stale',
        'hidden',
        'unavailable',
        'invalid'
      )
    ),

  constraint communication_projections_visibility_check
    check (visibility_state in ('visible', 'hidden', 'unavailable')),

  constraint communication_projections_presentation_check
    check (presentation_state in ('informational', 'actionable', 'waiting', 'terminal')),

  constraint communication_projections_reason_check
    check (
      projection_reason ~ '^[a-z0-9_.:-]+$'
      and length(projection_reason) <= 160
    ),

  constraint communication_projections_source_history_state_check
    check (
      btrim(source_history_event_state) <> ''
      and length(source_history_event_state) <= 160
    ),

  constraint communication_projections_source_evidence_state_check
    check (
      btrim(source_evidence_state) <> ''
      and length(source_evidence_state) <= 160
    ),

  constraint communication_projections_retry_lifecycle_check
    check (retry_lifecycle_state is null or retry_lifecycle_state in ('scheduled')),

  constraint communication_projections_recovery_lifecycle_check
    check (
      recovery_lifecycle_state is null
      or recovery_lifecycle_state in ('planned')
    ),

  constraint communication_projections_recovery_action_state_check
    check (recovery_action_state is null or recovery_action_state in ('planned')),

  constraint communication_projections_correlation_ref_check
    check (
      correlation_ref is null
      or (btrim(correlation_ref) <> '' and length(correlation_ref) <= 240)
    ),

  constraint communication_projections_metadata_check
    check (jsonb_typeof(projection_metadata) = 'object'),

  constraint communication_projections_no_external_payload_check
    check (
      not projection_metadata ?| array[
        'apns_token',
        'email_address',
        'fcm_token',
        'frontend_state',
        'provider_response',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_truth',
        'template_payload',
        'transport_result'
      ]
    ),

  constraint communication_projections_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_projections_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_projection_events (
  id uuid not null default gen_random_uuid(),
  communication_projection_id uuid not null,
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  projection_event_sequence bigint not null,
  event_type text not null,
  actor_subject_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_projection_events_pkey primary key (id),

  constraint communication_projection_events_sequence_key
    unique (event_sequence),

  constraint communication_projection_events_intent_sequence_key
    unique (communication_intent_id, projection_event_sequence),

  constraint communication_projection_events_request_key
    unique (communication_intent_id, request_id),

  constraint communication_projection_events_projection_id_fkey
    foreign key (communication_projection_id)
    references app.communication_projections (id)
    on delete cascade,

  constraint communication_projection_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_projection_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_projection_events_type_check
    check (event_type in ('projection_created')),

  constraint communication_projection_events_sequence_check
    check (projection_event_sequence > 0),

  constraint communication_projection_events_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_projection_events_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_projection_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_projection_events_no_external_payload_check
    check (
      not audit_metadata ?| array[
        'apns_token',
        'email_address',
        'fcm_token',
        'frontend_state',
        'provider_response',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_truth',
        'template_payload',
        'transport_result'
      ]
    )
);

create index if not exists communication_projections_surface_feed_idx
  on app.communication_projections (
    surface_ref,
    projection_context_ref,
    projected_at desc,
    surface_projection_sequence desc,
    id
  );

create index if not exists communication_projections_intent_idx
  on app.communication_projections (
    communication_intent_id,
    intent_projection_sequence,
    id
  );

create index if not exists communication_projections_subject_idx
  on app.communication_projections (
    subject_id,
    surface_ref,
    projected_at desc,
    id
  );

create index if not exists communication_projection_events_projection_idx
  on app.communication_projection_events (
    communication_projection_id,
    projection_event_sequence
  );

create or replace function app.prevent_communication_projection_mutation()
returns trigger
language plpgsql
as $$
begin
  raise exception 'communication projection ledgers are append-only';
end;
$$;

drop trigger if exists prevent_communication_projections_update
  on app.communication_projections;
create trigger prevent_communication_projections_update
  before update or delete on app.communication_projections
  for each row execute function app.prevent_communication_projection_mutation();

drop trigger if exists prevent_communication_projection_events_update
  on app.communication_projection_events;
create trigger prevent_communication_projection_events_update
  before update or delete on app.communication_projection_events
  for each row execute function app.prevent_communication_projection_mutation();

comment on table app.communication_projections is
  'CP.13 canonical Communication Projection ledger for product-surface-safe Communication Platform state.';
comment on column app.communication_projections.surface_ref is
  'Canonical product surface boundary; not source product truth or frontend state.';
comment on column app.communication_projections.projection_metadata is
  'Projection-only metadata; does not own Intent, Delivery, Evidence, History, Retry, Recovery, provider, product, or frontend truth.';
comment on table app.communication_projection_events is
  'Append-only CP.13 Communication Projection audit events.';
