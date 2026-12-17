create table if not exists app.communication_intents (
  id uuid not null default gen_random_uuid(),
  source_product_type text not null,
  source_product_id text,
  source_reference jsonb not null default '{}'::jsonb,
  source_reference_fingerprint text not null,
  intent_category text not null,
  intent_purpose text not null,
  priority_ref text not null,
  policy_ref text not null,
  template_family_ref text,
  lifecycle_status text not null default 'created',
  governance_refs jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  cancelled_at timestamptz,
  completed_at timestamptz,
  superseded_at timestamptz,
  expired_at timestamptz,
  failed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_intents_pkey primary key (id),

  constraint communication_intents_source_request_key
    unique (source_product_type, request_id),

  constraint communication_intents_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_intents_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_intents_source_product_type_check
    check (btrim(source_product_type) <> '' and length(source_product_type) <= 80),

  constraint communication_intents_source_product_id_check
    check (source_product_id is null or length(source_product_id) <= 160),

  constraint communication_intents_source_reference_check
    check (jsonb_typeof(source_reference) = 'object'),

  constraint communication_intents_source_reference_no_downstream_check
    check (
      not source_reference ?| array[
        'recipient',
        'recipients',
        'recipient_ids',
        'recipient_resolution',
        'audience_resolution',
        'eligible_learner_ids',
        'channel',
        'channels',
        'channel_routing',
        'routing',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'evidence',
        'history',
        'recovery',
        'provider',
        'provider_id',
        'push_token',
        'fcm_token',
        'apns_token',
        'email_address'
      ]
    ),

  constraint communication_intents_source_fingerprint_check
    check (source_reference_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_intents_category_check
    check (btrim(intent_category) <> '' and length(intent_category) <= 160),

  constraint communication_intents_purpose_check
    check (btrim(intent_purpose) <> '' and length(intent_purpose) <= 400),

  constraint communication_intents_priority_ref_check
    check (btrim(priority_ref) <> '' and length(priority_ref) <= 80),

  constraint communication_intents_policy_ref_check
    check (btrim(policy_ref) <> '' and length(policy_ref) <= 120),

  constraint communication_intents_template_family_ref_check
    check (template_family_ref is null or length(template_family_ref) <= 120),

  constraint communication_intents_lifecycle_status_check
    check (
      lifecycle_status in (
        'created',
        'active',
        'cancelled',
        'completed',
        'superseded',
        'expired',
        'failed'
      )
    ),

  constraint communication_intents_governance_refs_check
    check (jsonb_typeof(governance_refs) = 'object'),

  constraint communication_intents_governance_refs_no_downstream_check
    check (
      not governance_refs ?| array[
        'recipient_ids',
        'recipient_resolution_output',
        'channel_route',
        'delivery_id',
        'delivery_evidence_id',
        'provider_id'
      ]
    ),

  constraint communication_intents_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_intents_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_intents_cancelled_at_check
    check (
      (lifecycle_status = 'cancelled' and cancelled_at is not null)
      or (lifecycle_status <> 'cancelled')
    ),

  constraint communication_intents_completed_at_check
    check (
      (lifecycle_status = 'completed' and completed_at is not null)
      or (lifecycle_status <> 'completed')
    ),

  constraint communication_intents_superseded_at_check
    check (
      (lifecycle_status = 'superseded' and superseded_at is not null)
      or (lifecycle_status <> 'superseded')
    ),

  constraint communication_intents_expired_at_check
    check (
      (lifecycle_status = 'expired' and expired_at is not null)
      or (lifecycle_status <> 'expired')
    ),

  constraint communication_intents_failed_at_check
    check (
      (lifecycle_status = 'failed' and failed_at is not null)
      or (lifecycle_status <> 'failed')
    )
);

create table if not exists app.communication_intent_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  intent_event_sequence bigint not null,
  event_type text not null,
  previous_lifecycle_status text,
  next_lifecycle_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_intent_lifecycle_events_pkey primary key (id),

  constraint communication_intent_lifecycle_events_sequence_key
    unique (event_sequence),

  constraint communication_intent_lifecycle_events_intent_sequence_key
    unique (communication_intent_id, intent_event_sequence),

  constraint communication_intent_lifecycle_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_intent_lifecycle_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_intent_lifecycle_events_type_check
    check (event_type in ('intent_created', 'intent_lifecycle_changed')),

  constraint communication_intent_lifecycle_events_previous_status_check
    check (
      previous_lifecycle_status is null
      or previous_lifecycle_status in (
        'created',
        'active',
        'cancelled',
        'completed',
        'superseded',
        'expired',
        'failed'
      )
    ),

  constraint communication_intent_lifecycle_events_next_status_check
    check (
      next_lifecycle_status in (
        'created',
        'active',
        'cancelled',
        'completed',
        'superseded',
        'expired',
        'failed'
      )
    ),

  constraint communication_intent_lifecycle_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_intent_lifecycle_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_intent_lifecycle_events_reason_code_check
    check (
      reason_code is null
      or (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128)
    ),

  constraint communication_intent_lifecycle_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_intent_lifecycle_events_metadata_no_downstream_check
    check (
      not audit_metadata ?| array[
        'recipient_ids',
        'channel_route',
        'delivery_id',
        'delivery_evidence_id',
        'provider_id'
      ]
    )
);

create unique index if not exists communication_intent_lifecycle_events_request_idx
  on app.communication_intent_lifecycle_events (communication_intent_id, request_id)
  where request_id is not null;

create index if not exists communication_intents_source_type_status_idx
  on app.communication_intents (
    source_product_type,
    lifecycle_status,
    created_at desc,
    id
  );

create index if not exists communication_intents_governance_refs_idx
  on app.communication_intents (intent_category, priority_ref, policy_ref);

comment on table app.communication_intents is
  'CP.3 canonical Communication Intent identity only; no recipients, routing, delivery, evidence, history, recovery, provider, template rendering, or frontend truth.';

comment on table app.communication_intent_lifecycle_events is
  'CP.3 append-only lifecycle audit for Communication Intent identity only.';
