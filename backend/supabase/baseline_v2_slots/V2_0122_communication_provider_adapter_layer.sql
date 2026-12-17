create table if not exists app.communication_provider_adapters (
  id uuid not null default gen_random_uuid(),
  provider_adapter_ref text not null,
  channel_ref text not null,
  adapter_kind text not null,
  transport_family text not null,
  lifecycle_status text not null default 'active',
  capability_refs jsonb not null default '{}'::jsonb,
  adapter_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  registered_by_subject_id uuid,
  registered_at timestamptz not null default now(),
  activated_at timestamptz,
  disabled_at timestamptz,
  deprecated_at timestamptz,
  retired_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_provider_adapters_pkey primary key (id),

  constraint communication_provider_adapters_ref_key
    unique (provider_adapter_ref),

  constraint communication_provider_adapters_registered_by_subject_id_fkey
    foreign key (registered_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_provider_adapters_ref_check
    check (btrim(provider_adapter_ref) <> '' and length(provider_adapter_ref) <= 160),

  constraint communication_provider_adapters_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_provider_adapters_kind_check
    check (
      adapter_kind in (
        'push',
        'email',
        'in_app',
        'sms',
        'calendar',
        'whatsapp',
        'teams',
        'slack',
        'future_channel'
      )
    ),

  constraint communication_provider_adapters_transport_family_check
    check (
      transport_family in (
        'push',
        'email',
        'in_app',
        'sms',
        'calendar',
        'whatsapp',
        'teams',
        'slack',
        'future_channel'
      )
    ),

  constraint communication_provider_adapters_lifecycle_check
    check (
      lifecycle_status in (
        'draft',
        'active',
        'disabled',
        'deprecated',
        'retired'
      )
    ),

  constraint communication_provider_adapters_capability_refs_check
    check (jsonb_typeof(capability_refs) = 'object'),

  constraint communication_provider_adapters_metadata_check
    check (jsonb_typeof(adapter_metadata) = 'object'),

  constraint communication_provider_adapters_no_owned_truth_check
    check (
      not adapter_metadata ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'evidence',
        'communication_history',
        'history',
        'recovery',
        'template',
        'rendered_payload',
        'provider_truth',
        'provider_response',
        'provider_result',
        'provider_event',
        'transport_result',
        'recipient_resolution',
        'routing_truth',
        'product_semantics',
        'delivered',
        'seen',
        'acknowledged',
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    ),

  constraint communication_provider_adapters_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_provider_adapters_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_provider_adapters_active_at_check
    check (
      (lifecycle_status = 'active' and activated_at is not null)
      or lifecycle_status <> 'active'
    ),

  constraint communication_provider_adapters_disabled_at_check
    check (
      (lifecycle_status = 'disabled' and disabled_at is not null)
      or lifecycle_status <> 'disabled'
    ),

  constraint communication_provider_adapters_deprecated_at_check
    check (
      (lifecycle_status = 'deprecated' and deprecated_at is not null)
      or lifecycle_status <> 'deprecated'
    ),

  constraint communication_provider_adapters_retired_at_check
    check (
      (lifecycle_status = 'retired' and retired_at is not null)
      or lifecycle_status <> 'retired'
    )
);

create table if not exists app.communication_provider_adapter_handoffs (
  id uuid not null default gen_random_uuid(),
  communication_provider_adapter_id uuid,
  provider_adapter_ref text not null,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_intent_id uuid not null,
  channel_ref text not null,
  handoff_state text not null,
  handoff_reason text not null,
  transport_instruction_ref text not null,
  adapter_policy_ref text not null default 'default_provider_adapter_policy',
  adapter_context jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  prepared_by_subject_id uuid,
  prepared_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_provider_adapter_handoffs_pkey primary key (id),

  constraint communication_provider_adapter_handoffs_delivery_request_key
    unique (communication_delivery_request_id),

  constraint communication_provider_adapter_handoffs_adapter_id_fkey
    foreign key (communication_provider_adapter_id)
    references app.communication_provider_adapters (id)
    on delete set null,

  constraint communication_provider_adapter_handoffs_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_provider_adapter_handoffs_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_provider_adapter_handoffs_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_provider_adapter_handoffs_prepared_by_subject_id_fkey
    foreign key (prepared_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_provider_adapter_handoffs_ref_check
    check (btrim(provider_adapter_ref) <> '' and length(provider_adapter_ref) <= 160),

  constraint communication_provider_adapter_handoffs_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_provider_adapter_handoffs_state_check
    check (
      handoff_state in (
        'prepared',
        'deferred',
        'blocked',
        'unsupported',
        'adapter_inactive'
      )
    ),

  constraint communication_provider_adapter_handoffs_reason_check
    check (
      handoff_reason ~ '^[a-z0-9_.:-]+$'
      and length(handoff_reason) <= 160
    ),

  constraint communication_provider_adapter_handoffs_instruction_ref_check
    check (
      btrim(transport_instruction_ref) <> ''
      and length(transport_instruction_ref) <= 240
    ),

  constraint communication_provider_adapter_handoffs_policy_ref_check
    check (btrim(adapter_policy_ref) <> '' and length(adapter_policy_ref) <= 160),

  constraint communication_provider_adapter_handoffs_context_check
    check (jsonb_typeof(adapter_context) = 'object'),

  constraint communication_provider_adapter_handoffs_no_owned_truth_check
    check (
      not adapter_context ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'evidence',
        'communication_history',
        'history',
        'recovery',
        'template',
        'rendered_payload',
        'provider_truth',
        'provider_response',
        'provider_result',
        'provider_event',
        'transport_result',
        'recipient_resolution',
        'routing_truth',
        'product_semantics',
        'delivered',
        'seen',
        'acknowledged',
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    ),

  constraint communication_provider_adapter_handoffs_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_provider_adapter_handoffs_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_provider_adapter_events (
  id uuid not null default gen_random_uuid(),
  communication_provider_adapter_id uuid,
  provider_adapter_ref text,
  communication_provider_adapter_handoff_id uuid,
  communication_delivery_id uuid,
  communication_intent_id uuid,
  event_sequence bigint generated always as identity,
  adapter_event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_provider_adapter_events_pkey primary key (id),

  constraint communication_provider_adapter_events_sequence_key
    unique (event_sequence),

  constraint communication_provider_adapter_events_adapter_sequence_key
    unique (
      communication_provider_adapter_id,
      communication_intent_id,
      adapter_event_sequence
    ),

  constraint communication_provider_adapter_events_adapter_id_fkey
    foreign key (communication_provider_adapter_id)
    references app.communication_provider_adapters (id)
    on delete set null,

  constraint communication_provider_adapter_events_handoff_id_fkey
    foreign key (communication_provider_adapter_handoff_id)
    references app.communication_provider_adapter_handoffs (id)
    on delete set null,

  constraint communication_provider_adapter_events_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete set null,

  constraint communication_provider_adapter_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_provider_adapter_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_provider_adapter_events_type_check
    check (
      event_type in (
        'adapter_registered',
        'adapter_activated',
        'adapter_disabled',
        'adapter_deprecated',
        'adapter_retired',
        'adapter_handoffs_prepared',
        'adapter_handoffs_blocked'
      )
    ),

  constraint communication_provider_adapter_events_previous_lifecycle_check
    check (
      previous_lifecycle_status is null
      or previous_lifecycle_status in (
        'draft',
        'active',
        'disabled',
        'deprecated',
        'retired'
      )
    ),

  constraint communication_provider_adapter_events_next_lifecycle_check
    check (
      next_lifecycle_status is null
      or next_lifecycle_status in (
        'draft',
        'active',
        'disabled',
        'deprecated',
        'retired'
      )
    ),

  constraint communication_provider_adapter_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_provider_adapter_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_provider_adapter_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_provider_adapter_events_no_owned_truth_check
    check (
      not audit_metadata ?| array[
        'delivery_evidence',
        'delivery_evidence_id',
        'evidence',
        'communication_history',
        'history',
        'recovery',
        'template',
        'rendered_payload',
        'provider_truth',
        'provider_response',
        'provider_result',
        'provider_event',
        'transport_result',
        'recipient_resolution',
        'routing_truth',
        'product_semantics',
        'delivered',
        'seen',
        'acknowledged',
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    )
);

create unique index if not exists communication_provider_adapter_events_adapter_request_idx
  on app.communication_provider_adapter_events (provider_adapter_ref, request_id)
  where provider_adapter_ref is not null and request_id is not null;

create unique index if not exists communication_provider_adapter_events_handoff_request_idx
  on app.communication_provider_adapter_events (communication_intent_id, request_id)
  where communication_intent_id is not null and request_id is not null;

create index if not exists communication_provider_adapters_channel_idx
  on app.communication_provider_adapters (
    channel_ref,
    lifecycle_status,
    provider_adapter_ref
  );

create index if not exists communication_provider_adapter_handoffs_delivery_idx
  on app.communication_provider_adapter_handoffs (
    communication_delivery_id,
    handoff_state,
    channel_ref
  );

create index if not exists communication_provider_adapter_handoffs_intent_idx
  on app.communication_provider_adapter_handoffs (
    communication_intent_id,
    handoff_state,
    channel_ref
  );

comment on table app.communication_provider_adapters is
  'CP.9 canonical Provider Adapter Layer registry. Owns adapter boundary lifecycle only; providers remain transport and never own communication truth.';

comment on table app.communication_provider_adapter_handoffs is
  'CP.9 per-delivery-request provider adapter handoff output. Handoffs prepare transport instructions without sending, rendering templates, or creating evidence/history/recovery.';

comment on table app.communication_provider_adapter_events is
  'CP.9 Provider Adapter Layer audit events. Events record registration and handoff preparation without becoming Delivery Evidence or Communication History.';
