create table if not exists app.communication_channel_routings (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  recipient_resolution_id uuid not null,
  communication_schedule_id uuid,
  routing_status text not null default 'current',
  channel_policy_ref text not null default 'legacy_notification_policy',
  routing_strategy text not null default 'preference_aware',
  allowed_channel_count integer not null default 0,
  blocked_channel_count integer not null default 0,
  selected_decision_count integer not null default 0,
  request_id text not null,
  request_fingerprint text not null,
  routing_metadata jsonb not null default '{}'::jsonb,
  failure_code text,
  failure_detail text,
  routed_by_subject_id uuid,
  routed_at timestamptz not null default now(),
  stale_at timestamptz,
  failed_at timestamptz,
  superseded_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_channel_routings_pkey primary key (id),

  constraint communication_channel_routings_intent_key
    unique (communication_intent_id),

  constraint communication_channel_routings_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_channel_routings_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_channel_routings_recipient_resolution_id_fkey
    foreign key (recipient_resolution_id)
    references app.communication_recipient_resolutions (id)
    on delete restrict,

  constraint communication_channel_routings_schedule_id_fkey
    foreign key (communication_schedule_id)
    references app.communication_schedules (id)
    on delete set null,

  constraint communication_channel_routings_routed_by_subject_id_fkey
    foreign key (routed_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_channel_routings_status_check
    check (
      routing_status in (
        'current',
        'blocked',
        'failed',
        'stale',
        'superseded'
      )
    ),

  constraint communication_channel_routings_channel_policy_ref_check
    check (btrim(channel_policy_ref) <> '' and length(channel_policy_ref) <= 160),

  constraint communication_channel_routings_strategy_check
    check (
      routing_strategy in (
        'preference_aware',
        'policy_required',
        'surface_first',
        'durable_first',
        'attention_first',
        'future_escalation_ready'
      )
    ),

  constraint communication_channel_routings_allowed_count_check
    check (allowed_channel_count >= 0),

  constraint communication_channel_routings_blocked_count_check
    check (blocked_channel_count >= 0),

  constraint communication_channel_routings_selected_count_check
    check (selected_decision_count >= 0),

  constraint communication_channel_routings_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_channel_routings_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_channel_routings_metadata_check
    check (jsonb_typeof(routing_metadata) = 'object'),

  constraint communication_channel_routings_no_downstream_truth_check
    check (
      not routing_metadata ?| array[
        'delivery',
        'delivery_id',
        'delivery_attempt',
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
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    ),

  constraint communication_channel_routings_failure_code_check
    check (
      failure_code is null
      or (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 128)
    ),

  constraint communication_channel_routings_failed_at_check
    check (
      (routing_status = 'failed' and failed_at is not null)
      or (routing_status <> 'failed')
    )
);

create table if not exists app.communication_channel_route_decisions (
  id uuid not null default gen_random_uuid(),
  channel_routing_id uuid not null,
  communication_intent_id uuid not null,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  communication_preference_id uuid,
  communication_schedule_id uuid,
  channel_ref text not null,
  decision_state text not null,
  eligibility_state text not null,
  preference_state text not null,
  decision_reason text not null,
  fallback_rank integer not null,
  priority_rank integer not null,
  eligible_for_delivery boolean not null default false,
  routing_evidence jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_channel_route_decisions_pkey primary key (id),

  constraint communication_channel_route_decisions_route_recipient_channel_key
    unique (channel_routing_id, communication_recipient_id, channel_ref),

  constraint communication_channel_route_decisions_routing_id_fkey
    foreign key (channel_routing_id)
    references app.communication_channel_routings (id)
    on delete cascade,

  constraint communication_channel_route_decisions_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_channel_route_decisions_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_channel_route_decisions_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint communication_channel_route_decisions_preference_id_fkey
    foreign key (communication_preference_id)
    references app.communication_preferences (id)
    on delete set null,

  constraint communication_channel_route_decisions_schedule_id_fkey
    foreign key (communication_schedule_id)
    references app.communication_schedules (id)
    on delete set null,

  constraint communication_channel_route_decisions_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_channel_route_decisions_state_check
    check (
      decision_state in (
        'selected',
        'skipped',
        'delayed',
        'suppressed',
        'replaced',
        'escalated',
        'expired'
      )
    ),

  constraint communication_channel_route_decisions_eligibility_check
    check (
      eligibility_state in (
        'eligible',
        'ineligible',
        'delayed',
        'suppressed',
        'expired'
      )
    ),

  constraint communication_channel_route_decisions_preference_state_check
    check (
      preference_state in (
        'allowed',
        'disabled',
        'preferred',
        'neutral',
        'policy_required',
        'policy_blocked'
      )
    ),

  constraint communication_channel_route_decisions_reason_check
    check (
      decision_reason ~ '^[a-z0-9_.:-]+$'
      and length(decision_reason) <= 160
    ),

  constraint communication_channel_route_decisions_fallback_rank_check
    check (fallback_rank > 0),

  constraint communication_channel_route_decisions_priority_rank_check
    check (priority_rank > 0),

  constraint communication_channel_route_decisions_selected_delivery_check
    check (
      (decision_state = 'selected' and eligible_for_delivery = true)
      or (decision_state <> 'selected' and eligible_for_delivery = false)
    ),

  constraint communication_channel_route_decisions_evidence_check
    check (jsonb_typeof(routing_evidence) = 'object'),

  constraint communication_channel_route_decisions_no_downstream_truth_check
    check (
      not routing_evidence ?| array[
        'delivery',
        'delivery_id',
        'delivery_attempt',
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
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    )
);

create table if not exists app.communication_channel_routing_events (
  id uuid not null default gen_random_uuid(),
  channel_routing_id uuid,
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  event_sequence bigint generated always as identity,
  routing_event_sequence bigint not null,
  event_type text not null,
  previous_routing_status text,
  next_routing_status text not null,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_channel_routing_events_pkey primary key (id),

  constraint communication_channel_routing_events_sequence_key
    unique (event_sequence),

  constraint communication_channel_routing_events_route_sequence_key
    unique (channel_routing_id, routing_event_sequence),

  constraint communication_channel_routing_events_routing_id_fkey
    foreign key (channel_routing_id)
    references app.communication_channel_routings (id)
    on delete set null,

  constraint communication_channel_routing_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_channel_routing_events_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_channel_routing_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_channel_routing_events_type_check
    check (
      event_type in (
        'routing_completed',
        'routing_blocked',
        'routing_failed',
        'routing_superseded'
      )
    ),

  constraint communication_channel_routing_events_previous_status_check
    check (
      previous_routing_status is null
      or previous_routing_status in (
        'current',
        'blocked',
        'failed',
        'stale',
        'superseded'
      )
    ),

  constraint communication_channel_routing_events_next_status_check
    check (
      next_routing_status in (
        'current',
        'blocked',
        'failed',
        'stale',
        'superseded'
      )
    ),

  constraint communication_channel_routing_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_channel_routing_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_channel_routing_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_channel_routing_events_no_downstream_truth_check
    check (
      not audit_metadata ?| array[
        'delivery',
        'delivery_id',
        'delivery_attempt',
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
        'fcm_token',
        'apns_token',
        'push_token',
        'email_address'
      ]
    )
);

create unique index if not exists communication_channel_routing_events_request_idx
  on app.communication_channel_routing_events (communication_intent_id, request_id)
  where request_id is not null;

create index if not exists communication_channel_route_decisions_routing_idx
  on app.communication_channel_route_decisions (
    channel_routing_id,
    fallback_rank,
    channel_ref
  );

create index if not exists communication_channel_route_decisions_subject_idx
  on app.communication_channel_route_decisions (
    subject_id,
    decision_state,
    channel_ref
  );

create index if not exists communication_channel_routings_status_idx
  on app.communication_channel_routings (
    routing_status,
    routed_at desc,
    id
  );

comment on table app.communication_channel_routings is
  'CP.7 canonical Channel Routing foundation. Owns route decisions only; does not deliver, create evidence, own history, perform recovery, invoke providers, render templates, or own frontend truth.';

comment on table app.communication_channel_route_decisions is
  'CP.7 per-recipient per-channel routing decision output. Delivery consumes these decisions in CP.8; this table does not perform Delivery.';

comment on table app.communication_channel_routing_events is
  'CP.7 Channel Routing audit evidence. Events record routing selection, suppression, delay, and skip reasons without owning Delivery Evidence or History.';
