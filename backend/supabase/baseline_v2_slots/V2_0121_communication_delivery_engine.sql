create table if not exists app.communication_deliveries (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  recipient_resolution_id uuid not null,
  channel_routing_id uuid not null,
  communication_schedule_id uuid,
  delivery_status text not null default 'pending',
  delivery_strategy text not null default 'route_decision_orchestration',
  selected_request_count integer not null default 0,
  deferred_request_count integer not null default 0,
  blocked_request_count integer not null default 0,
  request_id text not null,
  request_fingerprint text not null,
  orchestration_metadata jsonb not null default '{}'::jsonb,
  failure_code text,
  failure_detail text,
  orchestrated_by_subject_id uuid,
  orchestrated_at timestamptz not null default now(),
  ready_at timestamptz,
  deferred_at timestamptz,
  blocked_at timestamptz,
  cancelled_at timestamptz,
  failed_at timestamptz,
  completed_at timestamptz,
  superseded_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_deliveries_pkey primary key (id),

  constraint communication_deliveries_intent_key
    unique (communication_intent_id),

  constraint communication_deliveries_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_deliveries_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_deliveries_recipient_resolution_id_fkey
    foreign key (recipient_resolution_id)
    references app.communication_recipient_resolutions (id)
    on delete restrict,

  constraint communication_deliveries_channel_routing_id_fkey
    foreign key (channel_routing_id)
    references app.communication_channel_routings (id)
    on delete restrict,

  constraint communication_deliveries_schedule_id_fkey
    foreign key (communication_schedule_id)
    references app.communication_schedules (id)
    on delete set null,

  constraint communication_deliveries_orchestrated_by_subject_id_fkey
    foreign key (orchestrated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_deliveries_status_check
    check (
      delivery_status in (
        'pending',
        'ready_for_provider',
        'deferred',
        'blocked',
        'cancelled',
        'failed',
        'completed',
        'superseded'
      )
    ),

  constraint communication_deliveries_strategy_check
    check (
      delivery_strategy in (
        'route_decision_orchestration',
        'scheduled_orchestration',
        'campaign_orchestration',
        'future_provider_ready'
      )
    ),

  constraint communication_deliveries_selected_count_check
    check (selected_request_count >= 0),

  constraint communication_deliveries_deferred_count_check
    check (deferred_request_count >= 0),

  constraint communication_deliveries_blocked_count_check
    check (blocked_request_count >= 0),

  constraint communication_deliveries_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_deliveries_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_deliveries_metadata_check
    check (jsonb_typeof(orchestration_metadata) = 'object'),

  constraint communication_deliveries_no_downstream_truth_check
    check (
      not orchestration_metadata ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'retry',
        'provider',
        'provider_id',
        'transport',
        'template',
        'rendered_payload',
        'fcm',
        'fcm_token',
        'apns',
        'apns_token',
        'push_token',
        'push_payload',
        'email_address',
        'email_payload',
        'resend',
        'smtp'
      ]
    ),

  constraint communication_deliveries_failure_code_check
    check (
      failure_code is null
      or (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 128)
    ),

  constraint communication_deliveries_ready_at_check
    check (
      (delivery_status = 'ready_for_provider' and ready_at is not null)
      or (delivery_status <> 'ready_for_provider')
    ),

  constraint communication_deliveries_deferred_at_check
    check (
      (delivery_status = 'deferred' and deferred_at is not null)
      or (delivery_status <> 'deferred')
    ),

  constraint communication_deliveries_blocked_at_check
    check (
      (delivery_status = 'blocked' and blocked_at is not null)
      or (delivery_status <> 'blocked')
    ),

  constraint communication_deliveries_failed_at_check
    check (
      (delivery_status = 'failed' and failed_at is not null)
      or (delivery_status <> 'failed')
    )
);

create table if not exists app.communication_delivery_requests (
  id uuid not null default gen_random_uuid(),
  communication_delivery_id uuid not null,
  communication_intent_id uuid not null,
  channel_routing_id uuid not null,
  communication_route_decision_id uuid not null,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  communication_preference_id uuid,
  communication_schedule_id uuid,
  channel_ref text not null,
  delivery_request_state text not null,
  orchestration_reason text not null,
  orchestration_rank integer not null,
  priority_rank integer not null,
  delivery_orchestration_context jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_delivery_requests_pkey primary key (id),

  constraint communication_delivery_requests_delivery_route_decision_key
    unique (communication_delivery_id, communication_route_decision_id),

  constraint communication_delivery_requests_route_decision_key
    unique (communication_route_decision_id),

  constraint communication_delivery_requests_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_delivery_requests_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_delivery_requests_channel_routing_id_fkey
    foreign key (channel_routing_id)
    references app.communication_channel_routings (id)
    on delete restrict,

  constraint communication_delivery_requests_route_decision_id_fkey
    foreign key (communication_route_decision_id)
    references app.communication_channel_route_decisions (id)
    on delete restrict,

  constraint communication_delivery_requests_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_delivery_requests_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint communication_delivery_requests_preference_id_fkey
    foreign key (communication_preference_id)
    references app.communication_preferences (id)
    on delete set null,

  constraint communication_delivery_requests_schedule_id_fkey
    foreign key (communication_schedule_id)
    references app.communication_schedules (id)
    on delete set null,

  constraint communication_delivery_requests_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_delivery_requests_state_check
    check (
      delivery_request_state in (
        'ready_for_provider',
        'deferred',
        'blocked',
        'cancelled',
        'failed',
        'completed',
        'superseded'
      )
    ),

  constraint communication_delivery_requests_reason_check
    check (
      orchestration_reason ~ '^[a-z0-9_.:-]+$'
      and length(orchestration_reason) <= 160
    ),

  constraint communication_delivery_requests_orchestration_rank_check
    check (orchestration_rank > 0),

  constraint communication_delivery_requests_priority_rank_check
    check (priority_rank > 0),

  constraint communication_delivery_requests_context_check
    check (jsonb_typeof(delivery_orchestration_context) = 'object'),

  constraint communication_delivery_requests_no_downstream_truth_check
    check (
      not delivery_orchestration_context ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'retry',
        'provider',
        'provider_id',
        'transport',
        'template',
        'rendered_payload',
        'fcm',
        'fcm_token',
        'apns',
        'apns_token',
        'push_token',
        'push_payload',
        'email_address',
        'email_payload',
        'resend',
        'smtp'
      ]
    )
);

create table if not exists app.communication_delivery_events (
  id uuid not null default gen_random_uuid(),
  communication_delivery_id uuid,
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  event_sequence bigint generated always as identity,
  delivery_event_sequence bigint not null,
  event_type text not null,
  previous_delivery_status text,
  next_delivery_status text not null,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_delivery_events_pkey primary key (id),

  constraint communication_delivery_events_sequence_key
    unique (event_sequence),

  constraint communication_delivery_events_delivery_sequence_key
    unique (communication_delivery_id, delivery_event_sequence),

  constraint communication_delivery_events_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete set null,

  constraint communication_delivery_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_delivery_events_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_delivery_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_delivery_events_type_check
    check (
      event_type in (
        'delivery_orchestrated',
        'delivery_deferred',
        'delivery_blocked',
        'delivery_cancelled',
        'delivery_failed',
        'delivery_completed',
        'delivery_superseded'
      )
    ),

  constraint communication_delivery_events_previous_status_check
    check (
      previous_delivery_status is null
      or previous_delivery_status in (
        'pending',
        'ready_for_provider',
        'deferred',
        'blocked',
        'cancelled',
        'failed',
        'completed',
        'superseded'
      )
    ),

  constraint communication_delivery_events_next_status_check
    check (
      next_delivery_status in (
        'pending',
        'ready_for_provider',
        'deferred',
        'blocked',
        'cancelled',
        'failed',
        'completed',
        'superseded'
      )
    ),

  constraint communication_delivery_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_delivery_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_delivery_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_delivery_events_no_downstream_truth_check
    check (
      not audit_metadata ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'retry',
        'provider',
        'provider_id',
        'transport',
        'template',
        'rendered_payload',
        'fcm',
        'fcm_token',
        'apns',
        'apns_token',
        'push_token',
        'push_payload',
        'email_address',
        'email_payload',
        'resend',
        'smtp'
      ]
    )
);

create unique index if not exists communication_delivery_events_request_idx
  on app.communication_delivery_events (communication_intent_id, request_id)
  where request_id is not null;

create index if not exists communication_delivery_requests_delivery_idx
  on app.communication_delivery_requests (
    communication_delivery_id,
    orchestration_rank,
    channel_ref
  );

create index if not exists communication_delivery_requests_subject_idx
  on app.communication_delivery_requests (
    subject_id,
    delivery_request_state,
    channel_ref
  );

create index if not exists communication_deliveries_status_idx
  on app.communication_deliveries (
    delivery_status,
    orchestrated_at desc,
    id
  );

comment on table app.communication_deliveries is
  'CP.8 canonical Communication Delivery Engine. Owns delivery orchestration only; does not invoke providers, send transport, create Delivery Evidence, own History, perform Recovery, render templates, or own frontend truth.';

comment on table app.communication_delivery_requests is
  'CP.8 per-route delivery request output. Provider adapters may consume these in future phases; this table does not invoke providers or own transport truth.';

comment on table app.communication_delivery_events is
  'CP.8 Delivery audit events. Events record delivery orchestration state without becoming Delivery Evidence or Communication History.';
