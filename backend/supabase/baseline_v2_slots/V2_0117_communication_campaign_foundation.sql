create table if not exists app.communication_campaigns (
  id uuid not null default gen_random_uuid(),
  source_product_type text not null,
  source_product_id text,
  source_reference jsonb not null default '{}'::jsonb,
  source_reference_fingerprint text not null,
  campaign_category text not null,
  objective text not null,
  priority_ref text not null,
  policy_ref text not null,
  schedule_kind text not null default 'unscheduled',
  schedule_anchor_at timestamptz,
  schedule_end_at timestamptz,
  cadence jsonb not null default '{}'::jsonb,
  recurrence jsonb not null default '{}'::jsonb,
  sequencing jsonb not null default '{}'::jsonb,
  success_criteria jsonb not null default '{}'::jsonb,
  reporting_refs jsonb not null default '{}'::jsonb,
  analytics_refs jsonb not null default '{}'::jsonb,
  audience_refs jsonb not null default '{}'::jsonb,
  campaign_metadata jsonb not null default '{}'::jsonb,
  progress_state jsonb not null default '{}'::jsonb,
  lifecycle_status text not null default 'draft',
  governance_refs jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  scheduled_at timestamptz,
  activated_at timestamptz,
  paused_at timestamptz,
  completed_at timestamptz,
  cancelled_at timestamptz,
  expired_at timestamptz,
  superseded_at timestamptz,
  failed_at timestamptz,
  archived_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_campaigns_pkey primary key (id),

  constraint communication_campaigns_source_request_key
    unique (source_product_type, request_id),

  constraint communication_campaigns_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_campaigns_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_campaigns_source_product_type_check
    check (btrim(source_product_type) <> '' and length(source_product_type) <= 80),

  constraint communication_campaigns_source_product_id_check
    check (source_product_id is null or length(source_product_id) <= 160),

  constraint communication_campaigns_source_reference_check
    check (jsonb_typeof(source_reference) = 'object'),

  constraint communication_campaigns_source_reference_no_downstream_check
    check (
      not source_reference ?| array[
        'recipient',
        'recipients',
        'recipient_ids',
        'recipient_resolution',
        'channel',
        'channels',
        'channel_routing',
        'routing',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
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

  constraint communication_campaigns_source_fingerprint_check
    check (source_reference_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_campaigns_category_check
    check (btrim(campaign_category) <> '' and length(campaign_category) <= 160),

  constraint communication_campaigns_objective_check
    check (btrim(objective) <> '' and length(objective) <= 600),

  constraint communication_campaigns_priority_ref_check
    check (btrim(priority_ref) <> '' and length(priority_ref) <= 80),

  constraint communication_campaigns_policy_ref_check
    check (btrim(policy_ref) <> '' and length(policy_ref) <= 120),

  constraint communication_campaigns_schedule_kind_check
    check (schedule_kind in ('unscheduled', 'scheduled', 'recurring', 'sequenced')),

  constraint communication_campaigns_schedule_anchor_check
    check (
      (schedule_kind = 'unscheduled')
      or (schedule_kind <> 'unscheduled' and schedule_anchor_at is not null)
    ),

  constraint communication_campaigns_schedule_order_check
    check (
      schedule_anchor_at is null
      or schedule_end_at is null
      or schedule_anchor_at < schedule_end_at
    ),

  constraint communication_campaigns_cadence_check
    check (jsonb_typeof(cadence) = 'object'),

  constraint communication_campaigns_recurrence_check
    check (jsonb_typeof(recurrence) = 'object'),

  constraint communication_campaigns_sequencing_check
    check (jsonb_typeof(sequencing) = 'object'),

  constraint communication_campaigns_success_criteria_check
    check (jsonb_typeof(success_criteria) = 'object'),

  constraint communication_campaigns_reporting_refs_check
    check (jsonb_typeof(reporting_refs) = 'object'),

  constraint communication_campaigns_analytics_refs_check
    check (jsonb_typeof(analytics_refs) = 'object'),

  constraint communication_campaigns_audience_refs_check
    check (jsonb_typeof(audience_refs) = 'object'),

  constraint communication_campaigns_metadata_check
    check (jsonb_typeof(campaign_metadata) = 'object'),

  constraint communication_campaigns_progress_state_check
    check (jsonb_typeof(progress_state) = 'object'),

  constraint communication_campaigns_progress_no_downstream_output_check
    check (
      not progress_state ?| array[
        'recipient_ids',
        'recipient_resolution_output',
        'channel_route',
        'delivery_id',
        'delivery_evidence_id',
        'provider_id'
      ]
    ),

  constraint communication_campaigns_lifecycle_status_check
    check (
      lifecycle_status in (
        'draft',
        'scheduled',
        'active',
        'paused',
        'completed',
        'cancelled',
        'expired',
        'superseded',
        'failed',
        'archived'
      )
    ),

  constraint communication_campaigns_governance_refs_check
    check (jsonb_typeof(governance_refs) = 'object'),

  constraint communication_campaigns_governance_no_downstream_output_check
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

  constraint communication_campaigns_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_campaigns_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_campaigns_scheduled_at_check
    check (
      (lifecycle_status = 'scheduled' and scheduled_at is not null)
      or (lifecycle_status <> 'scheduled')
    ),

  constraint communication_campaigns_activated_at_check
    check (
      (lifecycle_status = 'active' and activated_at is not null)
      or (lifecycle_status <> 'active')
    ),

  constraint communication_campaigns_paused_at_check
    check (
      (lifecycle_status = 'paused' and paused_at is not null)
      or (lifecycle_status <> 'paused')
    ),

  constraint communication_campaigns_completed_at_check
    check (
      (lifecycle_status = 'completed' and completed_at is not null)
      or (lifecycle_status <> 'completed')
    ),

  constraint communication_campaigns_cancelled_at_check
    check (
      (lifecycle_status = 'cancelled' and cancelled_at is not null)
      or (lifecycle_status <> 'cancelled')
    ),

  constraint communication_campaigns_expired_at_check
    check (
      (lifecycle_status = 'expired' and expired_at is not null)
      or (lifecycle_status <> 'expired')
    ),

  constraint communication_campaigns_superseded_at_check
    check (
      (lifecycle_status = 'superseded' and superseded_at is not null)
      or (lifecycle_status <> 'superseded')
    ),

  constraint communication_campaigns_failed_at_check
    check (
      (lifecycle_status = 'failed' and failed_at is not null)
      or (lifecycle_status <> 'failed')
    ),

  constraint communication_campaigns_archived_at_check
    check (
      (lifecycle_status = 'archived' and archived_at is not null)
      or (lifecycle_status <> 'archived')
    )
);

create table if not exists app.communication_campaign_intents (
  id uuid not null default gen_random_uuid(),
  communication_campaign_id uuid not null,
  communication_intent_id uuid not null,
  membership_status text not null default 'active',
  orchestration_role text not null,
  sequence_position integer,
  sequence_key text,
  orchestration_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_campaign_intents_pkey primary key (id),

  constraint communication_campaign_intents_campaign_intent_key
    unique (communication_campaign_id, communication_intent_id),

  constraint communication_campaign_intents_campaign_request_key
    unique (communication_campaign_id, request_id),

  constraint communication_campaign_intents_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete cascade,

  constraint communication_campaign_intents_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete restrict,

  constraint communication_campaign_intents_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_campaign_intents_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_campaign_intents_status_check
    check (membership_status in ('active', 'cancelled', 'completed', 'superseded')),

  constraint communication_campaign_intents_role_check
    check (btrim(orchestration_role) <> '' and length(orchestration_role) <= 80),

  constraint communication_campaign_intents_sequence_position_check
    check (sequence_position is null or sequence_position >= 1),

  constraint communication_campaign_intents_sequence_key_check
    check (sequence_key is null or length(sequence_key) <= 120),

  constraint communication_campaign_intents_metadata_check
    check (jsonb_typeof(orchestration_metadata) = 'object'),

  constraint communication_campaign_intents_metadata_no_downstream_check
    check (
      not orchestration_metadata ?| array[
        'recipient_ids',
        'recipient_resolution_output',
        'channel_route',
        'delivery_id',
        'delivery_evidence_id',
        'provider_id'
      ]
    ),

  constraint communication_campaign_intents_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_campaign_intents_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_campaign_events (
  id uuid not null default gen_random_uuid(),
  communication_campaign_id uuid not null,
  communication_intent_id uuid,
  event_sequence bigint generated always as identity,
  campaign_event_sequence bigint not null,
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

  constraint communication_campaign_events_pkey primary key (id),

  constraint communication_campaign_events_sequence_key
    unique (event_sequence),

  constraint communication_campaign_events_campaign_sequence_key
    unique (communication_campaign_id, campaign_event_sequence),

  constraint communication_campaign_events_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete cascade,

  constraint communication_campaign_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete set null,

  constraint communication_campaign_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_campaign_events_type_check
    check (
      event_type in (
        'campaign_created',
        'campaign_lifecycle_changed',
        'campaign_intent_grouped'
      )
    ),

  constraint communication_campaign_events_previous_status_check
    check (
      previous_lifecycle_status is null
      or previous_lifecycle_status in (
        'draft',
        'scheduled',
        'active',
        'paused',
        'completed',
        'cancelled',
        'expired',
        'superseded',
        'failed',
        'archived'
      )
    ),

  constraint communication_campaign_events_next_status_check
    check (
      next_lifecycle_status in (
        'draft',
        'scheduled',
        'active',
        'paused',
        'completed',
        'cancelled',
        'expired',
        'superseded',
        'failed',
        'archived'
      )
    ),

  constraint communication_campaign_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_campaign_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_campaign_events_reason_code_check
    check (
      reason_code is null
      or (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128)
    ),

  constraint communication_campaign_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_campaign_events_metadata_no_downstream_check
    check (
      not audit_metadata ?| array[
        'recipient_ids',
        'recipient_resolution_output',
        'channel_route',
        'delivery_id',
        'delivery_evidence_id',
        'provider_id'
      ]
    )
);

create unique index if not exists communication_campaign_events_request_idx
  on app.communication_campaign_events (communication_campaign_id, request_id)
  where request_id is not null;

create index if not exists communication_campaigns_source_status_idx
  on app.communication_campaigns (
    source_product_type,
    lifecycle_status,
    created_at desc,
    id
  );

create index if not exists communication_campaigns_schedule_idx
  on app.communication_campaigns (
    schedule_kind,
    schedule_anchor_at,
    lifecycle_status,
    id
  );

create index if not exists communication_campaign_intents_intent_idx
  on app.communication_campaign_intents (communication_intent_id, membership_status);

comment on table app.communication_campaigns is
  'CP.4 canonical Communication Campaign identity and orchestration only; Communication Intent remains communication truth.';

comment on table app.communication_campaign_intents is
  'CP.4 campaign-owned grouping relationship to Communication Intents; does not own Intent truth.';

comment on table app.communication_campaign_events is
  'CP.4 append-only Campaign lifecycle and orchestration audit evidence.';
