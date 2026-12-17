create table if not exists app.communication_retries (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_delivery_evidence_id uuid not null,
  communication_history_id uuid not null,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  channel_ref text not null,
  retry_sequence bigint generated always as identity,
  intent_retry_sequence bigint not null,
  delivery_request_retry_attempt integer not null,
  retry_lifecycle_state text not null default 'scheduled',
  retry_policy_ref text not null,
  retry_reason text not null,
  source_history_event_state text not null,
  source_evidence_state text not null,
  correlation_ref text,
  retry_scheduled_for timestamptz not null,
  retry_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  scheduled_by_subject_id uuid,
  scheduled_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_retries_pkey primary key (id),

  constraint communication_retries_sequence_key
    unique (retry_sequence),

  constraint communication_retries_intent_sequence_key
    unique (communication_intent_id, intent_retry_sequence),

  constraint communication_retries_history_key
    unique (communication_history_id),

  constraint communication_retries_request_key
    unique (communication_intent_id, request_id),

  constraint communication_retries_delivery_attempt_key
    unique (communication_delivery_request_id, delivery_request_retry_attempt),

  constraint communication_retries_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_retries_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_retries_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_retries_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_retries_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_retries_history_id_fkey
    foreign key (communication_history_id)
    references app.communication_history_entries (id)
    on delete cascade,

  constraint communication_retries_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_retries_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_retries_scheduled_by_subject_id_fkey
    foreign key (scheduled_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_retries_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_retries_intent_sequence_check
    check (intent_retry_sequence > 0),

  constraint communication_retries_attempt_check
    check (delivery_request_retry_attempt > 0),

  constraint communication_retries_lifecycle_check
    check (retry_lifecycle_state in ('scheduled')),

  constraint communication_retries_policy_ref_check
    check (btrim(retry_policy_ref) <> '' and length(retry_policy_ref) <= 120),

  constraint communication_retries_reason_check
    check (retry_reason ~ '^[a-z0-9_.:-]+$' and length(retry_reason) <= 160),

  constraint communication_retries_source_state_check
    check (
      source_history_event_state in (
        'delivery_rejected',
        'provider_handoff_deferred',
        'provider_handoff_blocked',
        'provider_handoff_unsupported',
        'provider_handoff_adapter_inactive',
        'provider_rejected',
        'not_delivered',
        'expired'
      )
      and source_evidence_state = source_history_event_state
    ),

  constraint communication_retries_correlation_ref_check
    check (
      correlation_ref is null
      or (btrim(correlation_ref) <> '' and length(correlation_ref) <= 240)
    ),

  constraint communication_retries_metadata_check
    check (jsonb_typeof(retry_metadata) = 'object'),

  constraint communication_retries_no_external_truth_check
    check (
      not retry_metadata ?| array[
        'analytics',
        'apns_token',
        'communication_projection',
        'dashboard',
        'email_address',
        'fcm_token',
        'projection',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    ),

  constraint communication_retries_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_retries_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_retry_events (
  id uuid not null default gen_random_uuid(),
  communication_retry_id uuid not null,
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  retry_event_sequence bigint not null,
  event_type text not null,
  actor_subject_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_retry_events_pkey primary key (id),

  constraint communication_retry_events_sequence_key
    unique (event_sequence),

  constraint communication_retry_events_intent_sequence_key
    unique (communication_intent_id, retry_event_sequence),

  constraint communication_retry_events_request_key
    unique (communication_intent_id, request_id),

  constraint communication_retry_events_retry_id_fkey
    foreign key (communication_retry_id)
    references app.communication_retries (id)
    on delete cascade,

  constraint communication_retry_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_retry_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_retry_events_type_check
    check (event_type in ('retry_scheduled')),

  constraint communication_retry_events_sequence_check
    check (retry_event_sequence > 0),

  constraint communication_retry_events_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_retry_events_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_retry_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_retry_events_no_external_truth_check
    check (
      not audit_metadata ?| array[
        'analytics',
        'communication_projection',
        'dashboard',
        'projection',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    )
);

create table if not exists app.communication_recoveries (
  id uuid not null default gen_random_uuid(),
  communication_intent_id uuid not null,
  communication_campaign_id uuid,
  communication_delivery_id uuid not null,
  communication_delivery_request_id uuid not null,
  communication_delivery_evidence_id uuid not null,
  communication_history_id uuid not null,
  communication_recipient_id uuid not null,
  subject_id uuid not null,
  channel_ref text not null,
  recovery_sequence bigint generated always as identity,
  intent_recovery_sequence bigint not null,
  recovery_lifecycle_state text not null default 'planned',
  recovery_policy_ref text not null,
  recovery_reason text not null,
  recovery_action_kind text not null,
  escalation_eligible boolean not null default false,
  source_history_event_state text not null,
  source_evidence_state text not null,
  correlation_ref text,
  planned_for timestamptz not null,
  recovery_metadata jsonb not null default '{}'::jsonb,
  request_id text not null,
  request_fingerprint text not null,
  planned_by_subject_id uuid,
  planned_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_recoveries_pkey primary key (id),

  constraint communication_recoveries_sequence_key
    unique (recovery_sequence),

  constraint communication_recoveries_intent_sequence_key
    unique (communication_intent_id, intent_recovery_sequence),

  constraint communication_recoveries_history_key
    unique (communication_history_id),

  constraint communication_recoveries_request_key
    unique (communication_intent_id, request_id),

  constraint communication_recoveries_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recoveries_campaign_id_fkey
    foreign key (communication_campaign_id)
    references app.communication_campaigns (id)
    on delete set null,

  constraint communication_recoveries_delivery_id_fkey
    foreign key (communication_delivery_id)
    references app.communication_deliveries (id)
    on delete cascade,

  constraint communication_recoveries_delivery_request_id_fkey
    foreign key (communication_delivery_request_id)
    references app.communication_delivery_requests (id)
    on delete cascade,

  constraint communication_recoveries_evidence_id_fkey
    foreign key (communication_delivery_evidence_id)
    references app.communication_delivery_evidence (id)
    on delete cascade,

  constraint communication_recoveries_history_id_fkey
    foreign key (communication_history_id)
    references app.communication_history_entries (id)
    on delete cascade,

  constraint communication_recoveries_recipient_id_fkey
    foreign key (communication_recipient_id)
    references app.communication_recipients (id)
    on delete cascade,

  constraint communication_recoveries_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recoveries_planned_by_subject_id_fkey
    foreign key (planned_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recoveries_channel_ref_check
    check (btrim(channel_ref) <> '' and length(channel_ref) <= 120),

  constraint communication_recoveries_intent_sequence_check
    check (intent_recovery_sequence > 0),

  constraint communication_recoveries_lifecycle_check
    check (recovery_lifecycle_state in ('planned')),

  constraint communication_recoveries_policy_ref_check
    check (btrim(recovery_policy_ref) <> '' and length(recovery_policy_ref) <= 120),

  constraint communication_recoveries_reason_check
    check (
      recovery_reason ~ '^[a-z0-9_.:-]+$'
      and length(recovery_reason) <= 160
    ),

  constraint communication_recoveries_action_kind_check
    check (
      recovery_action_kind in (
        'schedule_retry',
        'operator_review',
        'escalation_review'
      )
    ),

  constraint communication_recoveries_escalation_check
    check (escalation_eligible = (recovery_action_kind = 'escalation_review')),

  constraint communication_recoveries_source_state_check
    check (
      source_history_event_state in (
        'delivery_rejected',
        'provider_handoff_deferred',
        'provider_handoff_blocked',
        'provider_handoff_unsupported',
        'provider_handoff_adapter_inactive',
        'provider_rejected',
        'not_delivered',
        'expired'
      )
      and source_evidence_state = source_history_event_state
    ),

  constraint communication_recoveries_correlation_ref_check
    check (
      correlation_ref is null
      or (btrim(correlation_ref) <> '' and length(correlation_ref) <= 240)
    ),

  constraint communication_recoveries_metadata_check
    check (jsonb_typeof(recovery_metadata) = 'object'),

  constraint communication_recoveries_no_external_truth_check
    check (
      not recovery_metadata ?| array[
        'analytics',
        'apns_token',
        'communication_projection',
        'dashboard',
        'email_address',
        'fcm_token',
        'projection',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    ),

  constraint communication_recoveries_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_recoveries_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$')
);

create table if not exists app.communication_recovery_actions (
  id uuid not null default gen_random_uuid(),
  communication_recovery_id uuid not null,
  communication_intent_id uuid not null,
  action_sequence bigint generated always as identity,
  recovery_action_sequence bigint not null,
  action_kind text not null,
  action_state text not null default 'planned',
  action_scheduled_for timestamptz not null,
  action_metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint communication_recovery_actions_pkey primary key (id),

  constraint communication_recovery_actions_sequence_key
    unique (action_sequence),

  constraint communication_recovery_actions_recovery_sequence_key
    unique (communication_recovery_id, recovery_action_sequence),

  constraint communication_recovery_actions_recovery_id_fkey
    foreign key (communication_recovery_id)
    references app.communication_recoveries (id)
    on delete cascade,

  constraint communication_recovery_actions_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recovery_actions_sequence_check
    check (recovery_action_sequence > 0),

  constraint communication_recovery_actions_kind_check
    check (action_kind in ('schedule_retry', 'operator_review', 'escalation_review')),

  constraint communication_recovery_actions_state_check
    check (action_state in ('planned')),

  constraint communication_recovery_actions_metadata_check
    check (jsonb_typeof(action_metadata) = 'object'),

  constraint communication_recovery_actions_no_external_truth_check
    check (
      not action_metadata ?| array[
        'analytics',
        'communication_projection',
        'dashboard',
        'projection',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    )
);

create table if not exists app.communication_recovery_events (
  id uuid not null default gen_random_uuid(),
  communication_recovery_id uuid not null,
  communication_recovery_action_id uuid not null,
  communication_intent_id uuid not null,
  event_sequence bigint generated always as identity,
  recovery_event_sequence bigint not null,
  event_type text not null,
  actor_subject_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint communication_recovery_events_pkey primary key (id),

  constraint communication_recovery_events_sequence_key
    unique (event_sequence),

  constraint communication_recovery_events_intent_sequence_key
    unique (communication_intent_id, recovery_event_sequence),

  constraint communication_recovery_events_request_key
    unique (communication_intent_id, request_id),

  constraint communication_recovery_events_recovery_id_fkey
    foreign key (communication_recovery_id)
    references app.communication_recoveries (id)
    on delete cascade,

  constraint communication_recovery_events_action_id_fkey
    foreign key (communication_recovery_action_id)
    references app.communication_recovery_actions (id)
    on delete cascade,

  constraint communication_recovery_events_intent_id_fkey
    foreign key (communication_intent_id)
    references app.communication_intents (id)
    on delete cascade,

  constraint communication_recovery_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint communication_recovery_events_type_check
    check (event_type in ('recovery_planned')),

  constraint communication_recovery_events_sequence_check
    check (recovery_event_sequence > 0),

  constraint communication_recovery_events_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),

  constraint communication_recovery_events_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),

  constraint communication_recovery_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object'),

  constraint communication_recovery_events_no_external_truth_check
    check (
      not audit_metadata ?| array[
        'analytics',
        'communication_projection',
        'dashboard',
        'projection',
        'provider_result',
        'provider_secret',
        'raw_payload',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result'
      ]
    )
);

create index if not exists communication_retries_intent_schedule_idx
  on app.communication_retries (
    communication_intent_id,
    retry_scheduled_for,
    intent_retry_sequence,
    id
  );

create index if not exists communication_retries_request_idx
  on app.communication_retries (
    communication_delivery_request_id,
    delivery_request_retry_attempt
  );

create index if not exists communication_retry_events_retry_idx
  on app.communication_retry_events (
    communication_retry_id,
    retry_event_sequence
  );

create index if not exists communication_recoveries_intent_plan_idx
  on app.communication_recoveries (
    communication_intent_id,
    planned_for,
    intent_recovery_sequence,
    id
  );

create index if not exists communication_recoveries_action_kind_idx
  on app.communication_recoveries (
    recovery_action_kind,
    planned_for,
    id
  );

create index if not exists communication_recovery_actions_recovery_idx
  on app.communication_recovery_actions (
    communication_recovery_id,
    recovery_action_sequence
  );

create index if not exists communication_recovery_events_recovery_idx
  on app.communication_recovery_events (
    communication_recovery_id,
    recovery_event_sequence
  );

create or replace function app.materialize_communication_recovery_action()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  insert into app.communication_recovery_actions (
    communication_recovery_id,
    communication_intent_id,
    recovery_action_sequence,
    action_kind,
    action_state,
    action_scheduled_for,
    action_metadata
  )
  values (
    new.id,
    new.communication_intent_id,
    1,
    new.recovery_action_kind,
    'planned',
    new.planned_for,
    jsonb_build_object(
      'authority_phase', 'CP.12',
      'recovery_authority', true,
      'recovery_action_kind', new.recovery_action_kind,
      'recovery_action_state', 'planned',
      'executes_delivery', false,
      'transport_send', false,
      'frontend_authority', false
    )
  );
  return new;
end;
$$;

drop trigger if exists communication_recovery_actions_materialize
  on app.communication_recoveries;

create trigger communication_recovery_actions_materialize
after insert
on app.communication_recoveries
for each row
execute function app.materialize_communication_recovery_action();

create or replace function app.prevent_communication_retry_recovery_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'communication retry and recovery rows are append-only';
end;
$$;

drop trigger if exists communication_retries_append_only
  on app.communication_retries;

create trigger communication_retries_append_only
before update or delete
on app.communication_retries
for each row
execute function app.prevent_communication_retry_recovery_mutation();

drop trigger if exists communication_retry_events_append_only
  on app.communication_retry_events;

create trigger communication_retry_events_append_only
before update or delete
on app.communication_retry_events
for each row
execute function app.prevent_communication_retry_recovery_mutation();

drop trigger if exists communication_recoveries_append_only
  on app.communication_recoveries;

create trigger communication_recoveries_append_only
before update or delete
on app.communication_recoveries
for each row
execute function app.prevent_communication_retry_recovery_mutation();

drop trigger if exists communication_recovery_actions_append_only
  on app.communication_recovery_actions;

create trigger communication_recovery_actions_append_only
before update or delete
on app.communication_recovery_actions
for each row
execute function app.prevent_communication_retry_recovery_mutation();

drop trigger if exists communication_recovery_events_append_only
  on app.communication_recovery_events;

create trigger communication_recovery_events_append_only
before update or delete
on app.communication_recovery_events
for each row
execute function app.prevent_communication_retry_recovery_mutation();

comment on table app.communication_retries is
  'CP.12 canonical Retry Engine ledger. Schedules future retry attempts from immutable History and objective Evidence without mutating them, executing delivery, invoking providers, creating projection, or owning frontend authority.';

comment on table app.communication_retry_events is
  'CP.12 Retry Engine audit events. Events prove retry scheduling without becoming delivery execution, recovery action execution, projection, analytics, dashboard, or frontend authority.';

comment on table app.communication_recoveries is
  'CP.12 canonical Recovery Engine ledger. Plans recovery from immutable History and objective Evidence without rewriting them, interpreting failure, executing delivery, invoking providers, or creating projection.';

comment on table app.communication_recovery_actions is
  'CP.12 Recovery Engine planned action ledger. Actions are future recovery intent only and do not execute delivery, invoke providers, mutate evidence, or own frontend authority.';

comment on table app.communication_recovery_events is
  'CP.12 Recovery Engine audit events. Events prove recovery planning without becoming projection, analytics, dashboard, transport, provider truth, or frontend authority.';
