create table if not exists app.communication_recipient_resolutions (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  source_kind text not null,
  source_refs jsonb not null default '{}'::jsonb,
  source_fingerprint text not null,
  resolution_status text not null default 'current',
  recipient_count integer not null default 0,
  excluded_recipient_count integer not null default 0,
  request_id text not null,
  request_fingerprint text not null,
  resolution_metadata jsonb not null default '{}'::jsonb,
  failure_code text,
  failure_detail text,
  resolved_by_subject_id uuid,
  resolved_at timestamptz not null default now(),
  stale_at timestamptz,
  failed_at timestamptz,
  superseded_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_recipient_resolutions_pkey primary key (id),

  constraint communication_recipient_resolutions_intent_key
    unique (communication_intent_id),

  constraint communication_recipient_resolutions_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recipient_resolutions_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_recipient_resolutions_resolved_by_subject_id_fkey
    foreign key (resolved_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recipient_resolutions_source_kind_check
    check (
      source_kind in (
        'explicit_users',
        'teacher_selected_users',
        'gathering_audience',
        'audience_resolution_output',
        'membership_cohort',
        'course_enrollment',
        'course_family',
        'classroom',
        'future_marketplace_audience',
        'future_community_audience',
        'ai_generated_group'
      )
    ),

  constraint communication_recipient_resolutions_source_refs_check
    check (jsonb_typeof(source_refs) = 'object'),

  constraint communication_recipient_resolutions_source_refs_no_downstream_check
    check (
      not source_refs ?| array[
        'channel',
        'channels',
        'channel_route',
        'channel_routing',
        'routing',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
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

  constraint communication_recipient_resolutions_source_fingerprint_check
    check (source_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_recipient_resolutions_status_check
    check (resolution_status in ('current', 'blocked', 'failed', 'stale', 'superseded')),

  constraint communication_recipient_resolutions_counts_check
    check (recipient_count >= 0 and excluded_recipient_count >= 0),

  constraint communication_recipient_resolutions_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_recipient_resolutions_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_recipient_resolutions_metadata_check
    check (jsonb_typeof(resolution_metadata) = 'object'),

  constraint communication_recipient_resolutions_metadata_no_downstream_check
    check (
      not resolution_metadata ?| array[
        'channel',
        'channels',
        'channel_route',
        'channel_routing',
        'routing',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'provider',
        'provider_id'
      ]
    ),

  constraint communication_recipient_resolutions_failure_code_check
    check (
      failure_code is null
      or (failure_code ~ '^[a-z0-9_.:-]+$' and length(failure_code) <= 128)
    ),

  constraint communication_recipient_resolutions_failure_status_check
    check (
      (resolution_status = 'current' and failure_code is null)
      or (resolution_status <> 'current')
    ),

  constraint communication_recipient_resolutions_failed_at_check
    check (
      (resolution_status = 'failed' and failed_at is not null)
      or (resolution_status <> 'failed')
    ),

  constraint communication_recipient_resolutions_superseded_at_check
    check (
      (resolution_status = 'superseded' and superseded_at is not null)
      or (resolution_status <> 'superseded')
    )
);

create table if not exists app.communication_recipients (
  id uuid not null default gen_random_uuid(),
  recipient_resolution_id uuid not null,
  communication_intent_id uuid not null,
  subject_id uuid not null,
  recipient_role text not null default 'learner',
  recipient_state text not null default 'active',
  resolution_reason text not null,
  exclusion_reason text,
  source_authority text not null,
  evidence_refs jsonb not null default '{}'::jsonb,
  source_snapshot jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_recipients_pkey primary key (id),

  constraint communication_recipients_resolution_subject_role_key
    unique (recipient_resolution_id, subject_id, recipient_role),

  constraint communication_recipients_intent_subject_role_key
    unique (communication_intent_id, subject_id, recipient_role),

  constraint communication_recipients_resolution_id_fkey
    foreign key (recipient_resolution_id)
    references app.communication_recipient_resolutions (id)
    on delete cascade,

  constraint communication_recipients_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recipients_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recipients_role_check
    check (
      recipient_role in (
        'learner',
        'teacher',
        'member',
        'buyer',
        'operator',
        'user',
        'system'
      )
    ),

  constraint communication_recipients_state_check
    check (recipient_state in ('active', 'excluded', 'cancelled', 'replaced')),

  constraint communication_recipients_reason_check
    check (resolution_reason ~ '^[a-z0-9_.:-]+$' and length(resolution_reason) <= 160),

  constraint communication_recipients_exclusion_reason_check
    check (
      exclusion_reason is null
      or (exclusion_reason ~ '^[a-z0-9_.:-]+$' and length(exclusion_reason) <= 160)
    ),

  constraint communication_recipients_source_authority_check
    check (btrim(source_authority) <> '' and length(source_authority) <= 160),

  constraint communication_recipients_evidence_refs_check
    check (jsonb_typeof(evidence_refs) = 'object'),

  constraint communication_recipients_evidence_refs_no_downstream_check
    check (
      not evidence_refs ?| array[
        'channel',
        'channels',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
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

  constraint communication_recipients_source_snapshot_check
    check (jsonb_typeof(source_snapshot) = 'object'),

  constraint communication_recipients_source_snapshot_no_downstream_check
    check (
      not source_snapshot ?| array[
        'channel',
        'channels',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'provider',
        'provider_id'
      ]
    )
);

create table if not exists app.communication_recipient_resolution_events (
  id uuid not null default gen_random_uuid(),
  recipient_resolution_id uuid,
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  event_sequence bigint generated always as identity,
  resolution_event_sequence bigint not null,
  event_type text not null,
  previous_resolution_status text,
  next_resolution_status text not null,
  actor_subject_id uuid,
  request_id text,
  request_fingerprint text,
  source_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_recipient_resolution_events_pkey primary key (id),

  constraint communication_recipient_resolution_events_sequence_key
    unique (event_sequence),

  constraint communication_recipient_resolution_events_intent_sequence_key
    unique (communication_intent_id, resolution_event_sequence),

  constraint communication_recipient_resolution_events_resolution_id_fkey
    foreign key (recipient_resolution_id)
    references app.communication_recipient_resolutions (id)
    on delete set null,

  constraint communication_recipient_resolution_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recipient_resolution_events_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_recipient_resolution_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recipient_resolution_events_type_check
    check (
      event_type in (
        'resolution_completed',
        'resolution_blocked',
        'resolution_failed'
      )
    ),

  constraint communication_recipient_resolution_events_previous_status_check
    check (
      previous_resolution_status is null
      or previous_resolution_status in (
        'current',
        'blocked',
        'failed',
        'stale',
        'superseded'
      )
    ),

  constraint communication_recipient_resolution_events_next_status_check
    check (
      next_resolution_status in (
        'current',
        'blocked',
        'failed',
        'stale',
        'superseded'
      )
    ),

  constraint communication_recipient_resolution_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_recipient_resolution_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_recipient_resolution_events_source_fingerprint_check
    check (source_fingerprint is null or source_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_recipient_resolution_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_recipient_resolution_events_metadata_no_downstream_check
    check (
      not audit_metadata ?| array[
        'channel',
        'channels',
        'channel_route',
        'channel_routing',
        'routing',
        'delivery',
        'delivery_id',
        'delivery_evidence',
        'delivery_evidence_id',
        'history',
        'recovery',
        'provider',
        'provider_id'
      ]
    )
);

create unique index if not exists communication_recipient_resolution_events_request_idx
  on app.communication_recipient_resolution_events (communication_intent_id, request_id)
  where request_id is not null;

create index if not exists communication_recipient_resolutions_campaign_idx
  on app.communication_recipient_resolutions (
    communication_campaign_id,
    resolution_status,
    resolved_at desc,
    id
  )
  where communication_campaign_id is not null;

create index if not exists communication_recipients_subject_idx
  on app.communication_recipients (
    subject_id,
    recipient_state,
    communication_intent_id
  );

create index if not exists communication_recipient_resolution_events_intent_idx
  on app.communication_recipient_resolution_events (
    communication_intent_id,
    event_sequence desc
  );

comment on table app.communication_recipient_resolutions is
  'CP.5 canonical Recipient Resolution state for one Communication Intent. Owns resolution state only; does not own Intent, Campaign, routing, delivery, evidence, history, recovery, providers, templates, or frontend truth.';

comment on table app.communication_recipients is
  'CP.5 Resolved Recipient output produced by Recipient Resolution Authority. Recipient identity remains owned by auth/source authorities.';

comment on table app.communication_recipient_resolution_events is
  'CP.5 audit evidence for recipient resolution runs. Events do not route, deliver, create provider evidence, project frontend surfaces, or own communication history.';
