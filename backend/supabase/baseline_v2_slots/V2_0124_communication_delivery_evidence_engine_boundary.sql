drop trigger if exists communication_delivery_failures_append_only
  on app.communication_delivery_failures;

drop index if exists app.communication_delivery_evidence_delivery_idx;
drop index if exists app.communication_delivery_evidence_intent_idx;
drop index if exists app.communication_delivery_evidence_handoff_idx;

alter table app.communication_delivery_evidence
  drop constraint if exists communication_delivery_evidence_state_check,
  drop constraint if exists communication_delivery_evidence_source_kind_check,
  drop constraint if exists communication_delivery_evidence_signal_kind_check,
  drop constraint if exists communication_delivery_evidence_signal_state_check,
  drop constraint if exists communication_delivery_evidence_handoff_source_check,
  drop constraint if exists communication_delivery_evidence_source_completion_check,
  drop constraint if exists communication_delivery_evidence_source_recovery_check,
  drop constraint if exists communication_delivery_evidence_failure_code_check,
  drop constraint if exists communication_delivery_evidence_failure_detail_check,
  drop constraint if exists communication_delivery_evidence_failure_state_check,
  drop constraint if exists communication_delivery_evidence_source_product_ref_check,
  drop constraint if exists communication_delivery_evidence_policy_ref_check,
  drop constraint if exists communication_delivery_evidence_no_downstream_truth_check;

alter table app.communication_delivery_evidence
  drop column if exists failure_code,
  drop column if exists failure_detail,
  drop column if exists source_product_ref,
  drop column if exists policy_ref;

do $$
begin
  if exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'communication_delivery_evidence'
       and column_name = 'normalized_at'
  ) and not exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'communication_delivery_evidence'
       and column_name = 'recorded_at'
  ) then
    alter table app.communication_delivery_evidence
      rename column normalized_at to recorded_at;
  end if;
end $$;

alter table app.communication_delivery_evidence
  add column if not exists evidence_lifecycle_state text not null default 'accepted',
  add column if not exists correlation_ref text,
  add column if not exists provider_event_at timestamptz,
  add column if not exists evidence_observed_at timestamptz not null default now();

alter table app.communication_delivery_evidence
  add constraint communication_delivery_evidence_state_check
    check (
      evidence_state in (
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
  add constraint communication_delivery_evidence_lifecycle_check
    check (evidence_lifecycle_state in ('accepted')),
  add constraint communication_delivery_evidence_source_kind_check
    check (
      evidence_source_kind in (
        'delivery_request',
        'provider_adapter_handoff',
        'provider_signal',
        'channel_signal',
        'backend_evidence'
      )
    ),
  add constraint communication_delivery_evidence_signal_kind_check
    check (
      evidence_signal_kind in (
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
  add constraint communication_delivery_evidence_signal_state_check
    check (evidence_signal_kind = evidence_state),
  add constraint communication_delivery_evidence_source_state_check
    check (
      (
        evidence_source_kind = 'delivery_request'
        and evidence_state in (
          'delivery_requested',
          'delivery_accepted',
          'delivery_rejected',
          'delivery_queued',
          'delivery_dispatched'
        )
      )
      or (
        evidence_source_kind = 'provider_adapter_handoff'
        and evidence_state in (
          'provider_handoff_prepared',
          'provider_handoff_deferred',
          'provider_handoff_blocked',
          'provider_handoff_unsupported',
          'provider_handoff_adapter_inactive'
        )
      )
      or (
        evidence_source_kind = 'provider_signal'
        and evidence_state in (
          'provider_accepted',
          'provider_rejected',
          'provider_queued',
          'provider_dispatched',
          'delivered',
          'not_delivered',
          'expired'
        )
      )
      or (
        evidence_source_kind = 'channel_signal'
        and evidence_state in ('delivered', 'not_delivered', 'expired')
      )
      or evidence_source_kind = 'backend_evidence'
    ),
  add constraint communication_delivery_evidence_correlation_ref_check
    check (
      correlation_ref is null
      or (btrim(correlation_ref) <> '' and length(correlation_ref) <= 240)
    ),
  add constraint communication_delivery_evidence_no_interpretation_truth_check
    check (
      not evidence_metadata ?| array[
        'apns_token',
        'communication_history',
        'delivery_truth',
        'email_address',
        'fcm_token',
        'history',
        'projection',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recipient_resolution',
        'recovery',
        'recovery_action',
        'retry',
        'routing_truth',
        'source_product_truth',
        'source_truth',
        'template',
        'transport_result',
        'transport_send'
      ]
    );

alter table app.communication_delivery_evidence_events
  drop constraint if exists communication_delivery_evidence_events_failure_id_fkey,
  drop constraint if exists communication_delivery_evidence_events_type_check,
  drop constraint if exists communication_delivery_evidence_events_state_check,
  drop constraint if exists communication_delivery_evidence_events_failure_temporality_check,
  drop constraint if exists communication_delivery_evidence_events_failure_type_check,
  drop constraint if exists communication_delivery_evidence_events_no_history_recovery_check;

alter table app.communication_delivery_evidence_events
  drop column if exists communication_delivery_failure_id,
  drop column if exists failure_temporality;

drop table if exists app.communication_delivery_failures;

alter table app.communication_delivery_evidence_events
  add constraint communication_delivery_evidence_events_type_check
    check (event_type in ('evidence_recorded')),
  add constraint communication_delivery_evidence_events_state_check
    check (
      evidence_state in (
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
  add constraint communication_delivery_evidence_events_no_interpretation_truth_check
    check (
      not audit_metadata ?| array[
        'communication_history',
        'history',
        'projection',
        'provider_result',
        'provider_secret',
        'provider_truth',
        'raw_payload',
        'recovery',
        'recovery_action',
        'retry',
        'source_product_truth',
        'source_truth',
        'transport_result',
        'transport_send'
      ]
    );

create index if not exists communication_delivery_evidence_delivery_idx
  on app.communication_delivery_evidence (
    communication_delivery_id,
    evidence_state,
    recorded_at desc,
    id
  );

create index if not exists communication_delivery_evidence_intent_idx
  on app.communication_delivery_evidence (
    communication_intent_id,
    evidence_state,
    recorded_at desc,
    id
  );

create index if not exists communication_delivery_evidence_handoff_idx
  on app.communication_delivery_evidence (
    communication_provider_adapter_handoff_id,
    evidence_state
  )
  where communication_provider_adapter_handoff_id is not null;

create or replace function app.prevent_communication_delivery_evidence_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'communication delivery evidence rows are append-only';
end;
$$;

comment on table app.communication_delivery_evidence is
  'CP.10 canonical Delivery Evidence Engine ledger. Records objective delivery, provider, channel, correlation, timestamp, and provider-response facts only; interpretation, History, Retry, Recovery, Projection, transport, and frontend authority remain future phases.';

comment on table app.communication_delivery_evidence_events is
  'CP.10 Delivery Evidence Engine audit events. Events prove evidence recording without becoming Communication History or failure interpretation.';
