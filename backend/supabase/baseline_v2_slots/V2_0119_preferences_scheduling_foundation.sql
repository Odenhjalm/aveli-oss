create table if not exists app.communication_preferences (
  id uuid not null default gen_random_uuid(),
  subject_id uuid not null,
  preference_scope text not null default 'global',
  preference_key text not null,
  communication_category text,
  channel_ref text,
  allowed_channels jsonb not null default '[]'::jsonb,
  disabled_channels jsonb not null default '[]'::jsonb,
  priority_overrides jsonb not null default '{}'::jsonb,
  delivery_windows jsonb not null default '[]'::jsonb,
  quiet_hours jsonb not null default '[]'::jsonb,
  digest_participation text not null default 'inherit',
  preference_status text not null default 'active',
  policy_override_ref text,
  source_kind text not null default 'user_preference',
  request_id text not null,
  request_fingerprint text not null,
  preference_metadata jsonb not null default '{}'::jsonb,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  revoked_at timestamptz,
  changed_at timestamptz,
  inherited_at timestamptz,
  overridden_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_preferences_pkey primary key (id),

  constraint communication_preferences_subject_key
    unique (subject_id, preference_key),

  constraint communication_preferences_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint communication_preferences_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_preferences_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_preferences_scope_check
    check (
      preference_scope in (
        'global',
        'communication_category',
        'channel',
        'channel_category',
        'priority',
        'future_user_choice'
      )
    ),

  constraint communication_preferences_key_check
    check (btrim(preference_key) <> '' and length(preference_key) <= 180),

  constraint communication_preferences_category_check
    check (
      communication_category is null
      or (btrim(communication_category) <> '' and length(communication_category) <= 160)
    ),

  constraint communication_preferences_channel_ref_check
    check (channel_ref is null or (btrim(channel_ref) <> '' and length(channel_ref) <= 120)),

  constraint communication_preferences_scope_anchor_check
    check (
      (preference_scope <> 'communication_category' or communication_category is not null)
      and (preference_scope <> 'channel' or channel_ref is not null)
    ),

  constraint communication_preferences_allowed_channels_check
    check (jsonb_typeof(allowed_channels) = 'array'),

  constraint communication_preferences_disabled_channels_check
    check (jsonb_typeof(disabled_channels) = 'array'),

  constraint communication_preferences_priority_overrides_check
    check (jsonb_typeof(priority_overrides) = 'object'),

  constraint communication_preferences_delivery_windows_check
    check (jsonb_typeof(delivery_windows) = 'array'),

  constraint communication_preferences_quiet_hours_check
    check (jsonb_typeof(quiet_hours) = 'array'),

  constraint communication_preferences_digest_participation_check
    check (digest_participation in ('inherit', 'enabled', 'disabled')),

  constraint communication_preferences_status_check
    check (
      preference_status in (
        'active',
        'changed',
        'revoked',
        'inherited',
        'overridden_by_policy',
        'historical'
      )
    ),

  constraint communication_preferences_policy_override_ref_check
    check (
      policy_override_ref is null
      or (btrim(policy_override_ref) <> '' and length(policy_override_ref) <= 160)
    ),

  constraint communication_preferences_source_kind_check
    check (
      source_kind in (
        'user_preference',
        'system_default',
        'policy_override',
        'legacy_notification_preference',
        'future_user_choice'
      )
    ),

  constraint communication_preferences_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_preferences_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_preferences_metadata_check
    check (jsonb_typeof(preference_metadata) = 'object'),

  constraint communication_preferences_no_routing_delivery_check
    check (
      not preference_metadata ?| array[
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

  constraint communication_preferences_revoked_at_check
    check (
      (preference_status = 'revoked' and revoked_at is not null)
      or (preference_status <> 'revoked')
    ),

  constraint communication_preferences_inherited_at_check
    check (
      (preference_status = 'inherited' and inherited_at is not null)
      or (preference_status <> 'inherited')
    ),

  constraint communication_preferences_overridden_at_check
    check (
      (preference_status = 'overridden_by_policy' and overridden_at is not null)
      or (preference_status <> 'overridden_by_policy')
    )
);

create table if not exists app.communication_preference_events (
  id uuid not null default gen_random_uuid(),
  communication_preference_id uuid,
  subject_id uuid not null,
  event_sequence bigint generated always as identity,
  preference_event_sequence bigint not null,
  event_type text not null,
  previous_preference_status text,
  next_preference_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_preference_events_pkey primary key (id),

  constraint communication_preference_events_sequence_key
    unique (event_sequence),

  constraint communication_preference_events_preference_sequence_key
    unique (communication_preference_id, preference_event_sequence),

  constraint communication_preference_events_preference_id_fkey
    foreign key (communication_preference_id)
    references app.communication_preferences (id)
    on delete set null,

  constraint communication_preference_events_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete cascade,

  constraint communication_preference_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_preference_events_type_check
    check (
      event_type in (
        'preference_created',
        'preference_changed',
        'preference_revoked',
        'preference_inherited',
        'preference_overridden_by_policy'
      )
    ),

  constraint communication_preference_events_previous_status_check
    check (
      previous_preference_status is null
      or previous_preference_status in (
        'active',
        'changed',
        'revoked',
        'inherited',
        'overridden_by_policy',
        'historical'
      )
    ),

  constraint communication_preference_events_next_status_check
    check (
      next_preference_status in (
        'active',
        'changed',
        'revoked',
        'inherited',
        'overridden_by_policy',
        'historical'
      )
    ),

  constraint communication_preference_events_reason_code_check
    check (
      reason_code is null
      or (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128)
    ),

  constraint communication_preference_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_preference_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_preference_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_preference_events_no_routing_delivery_check
    check (
      not audit_metadata ?| array[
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

create table if not exists app.communication_schedules (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  recipient_resolution_id uuid,
  schedule_kind text not null default 'immediate',
  schedule_status text not null default 'scheduled',
  due_at timestamptz not null,
  not_before_at timestamptz,
  not_after_at timestamptz,
  durable_available_until_at timestamptz,
  expires_at timestamptz,
  recurrence jsonb not null default '{}'::jsonb,
  reminder_policy jsonb not null default '{}'::jsonb,
  cadence_ref jsonb not null default '{}'::jsonb,
  timing_refs jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  schedule_metadata jsonb not null default '{}'::jsonb,
  created_by_subject_id uuid,
  updated_by_subject_id uuid,
  paused_at timestamptz,
  due_marked_at timestamptz,
  rescheduled_at timestamptz,
  cancelled_at timestamptz,
  expired_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint communication_schedules_pkey primary key (id),

  constraint communication_schedules_intent_key
    unique (communication_intent_id),

  constraint communication_schedules_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_schedules_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_schedules_recipient_resolution_id_fkey
    foreign key (recipient_resolution_id)
    references app.communication_recipient_resolutions (id)
    on delete set null,

  constraint communication_schedules_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_schedules_updated_by_subject_id_fkey
    foreign key (updated_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_schedules_kind_check
    check (
      schedule_kind in (
        'immediate',
        'scheduled',
        'delayed',
        'reminder',
        'recurring',
        'campaign_cadence',
        'expiry',
        'cancellation',
        'future_escalation'
      )
    ),

  constraint communication_schedules_status_check
    check (
      schedule_status in (
        'scheduled',
        'due',
        'paused',
        'expired',
        'rescheduled',
        'cancelled',
        'completed'
      )
    ),

  constraint communication_schedules_window_order_check
    check (
      not_before_at is null
      or not_after_at is null
      or not_before_at < not_after_at
    ),

  constraint communication_schedules_due_window_check
    check (not_after_at is null or due_at <= not_after_at),

  constraint communication_schedules_expiry_order_check
    check (expires_at is null or due_at < expires_at),

  constraint communication_schedules_recurrence_check
    check (jsonb_typeof(recurrence) = 'object'),

  constraint communication_schedules_reminder_policy_check
    check (jsonb_typeof(reminder_policy) = 'object'),

  constraint communication_schedules_cadence_ref_check
    check (jsonb_typeof(cadence_ref) = 'object'),

  constraint communication_schedules_timing_refs_check
    check (jsonb_typeof(timing_refs) = 'object'),

  constraint communication_schedules_recurring_metadata_check
    check (schedule_kind <> 'recurring' or recurrence <> '{}'::jsonb),

  constraint communication_schedules_campaign_cadence_metadata_check
    check (schedule_kind <> 'campaign_cadence' or cadence_ref <> '{}'::jsonb),

  constraint communication_schedules_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_schedules_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_schedules_metadata_check
    check (jsonb_typeof(schedule_metadata) = 'object'),

  constraint communication_schedules_no_routing_delivery_check
    check (
      not schedule_metadata ?| array[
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

  constraint communication_schedules_due_marked_at_check
    check (
      (schedule_status = 'due' and due_marked_at is not null)
      or (schedule_status <> 'due')
    ),

  constraint communication_schedules_cancelled_at_check
    check (
      (schedule_status = 'cancelled' and cancelled_at is not null)
      or (schedule_status <> 'cancelled')
    ),

  constraint communication_schedules_expired_at_check
    check (
      (schedule_status = 'expired' and expired_at is not null)
      or (schedule_status <> 'expired')
    ),

  constraint communication_schedules_completed_at_check
    check (
      (schedule_status = 'completed' and completed_at is not null)
      or (schedule_status <> 'completed')
    )
);

create table if not exists app.communication_schedule_events (
  id uuid not null default gen_random_uuid(),
  communication_schedule_id uuid,
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  event_sequence bigint generated always as identity,
  schedule_event_sequence bigint not null,
  event_type text not null,
  previous_schedule_status text,
  next_schedule_status text not null,
  actor_subject_id uuid,
  reason_code text,
  request_id text,
  request_fingerprint text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_schedule_events_pkey primary key (id),

  constraint communication_schedule_events_sequence_key
    unique (event_sequence),

  constraint communication_schedule_events_schedule_sequence_key
    unique (communication_schedule_id, schedule_event_sequence),

  constraint communication_schedule_events_schedule_id_fkey
    foreign key (communication_schedule_id)
    references app.communication_schedules (id)
    on delete set null,

  constraint communication_schedule_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_schedule_events_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_schedule_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_schedule_events_type_check
    check (
      event_type in (
        'schedule_created',
        'schedule_due',
        'schedule_paused',
        'schedule_rescheduled',
        'schedule_cancelled',
        'schedule_expired',
        'schedule_completed'
      )
    ),

  constraint communication_schedule_events_previous_status_check
    check (
      previous_schedule_status is null
      or previous_schedule_status in (
        'scheduled',
        'due',
        'paused',
        'expired',
        'rescheduled',
        'cancelled',
        'completed'
      )
    ),

  constraint communication_schedule_events_next_status_check
    check (
      next_schedule_status in (
        'scheduled',
        'due',
        'paused',
        'expired',
        'rescheduled',
        'cancelled',
        'completed'
      )
    ),

  constraint communication_schedule_events_reason_code_check
    check (
      reason_code is null
      or (reason_code ~ '^[a-z0-9_.:-]+$' and length(reason_code) <= 128)
    ),

  constraint communication_schedule_events_request_id_check
    check (request_id is null or (btrim(request_id) <> '' and length(request_id) <= 128)),

  constraint communication_schedule_events_request_fingerprint_check
    check (request_fingerprint is null or request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_schedule_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_schedule_events_no_routing_delivery_check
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

create unique index if not exists communication_preference_events_request_idx
  on app.communication_preference_events (communication_preference_id, request_id)
  where request_id is not null;

create unique index if not exists communication_schedule_events_request_idx
  on app.communication_schedule_events (communication_schedule_id, request_id)
  where request_id is not null;

create index if not exists communication_preferences_subject_status_idx
  on app.communication_preferences (
    subject_id,
    preference_status,
    updated_at desc,
    id
  );

create index if not exists communication_schedules_due_idx
  on app.communication_schedules (
    schedule_status,
    due_at,
    id
  );

create index if not exists communication_schedules_campaign_idx
  on app.communication_schedules (
    communication_campaign_id,
    schedule_status,
    due_at
  )
  where communication_campaign_id is not null;

comment on table app.communication_preferences is
  'CP.6 canonical Delivery Preferences foundation. Owns recipient preference constraints only; does not own Routing, Delivery, Evidence, History, Recovery, providers, templates, or frontend truth.';

comment on table app.communication_preference_events is
  'CP.6 Delivery Preference audit evidence. Events do not route, deliver, create provider evidence, project frontend surfaces, or own communication history.';

comment on table app.communication_schedules is
  'CP.6 canonical Communication Scheduling foundation. Owns concrete communication timing only; Campaign owns campaign-level cadence and source products own source schedules.';

comment on table app.communication_schedule_events is
  'CP.6 Communication Scheduling audit evidence. Events do not route, deliver, create provider evidence, project frontend surfaces, or own communication history.';
