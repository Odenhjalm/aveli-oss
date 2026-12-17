alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_verified'
  before 'reauth_proof_issued';

alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_verification_failed'
  after 'provider_auth_verified';

alter type app.account_deletion_event_type
  add value if not exists 'device_invalidation_completed'
  after 'provider_auth_verification_failed';

alter type app.account_deletion_event_type
  add value if not exists 'notification_delivery_suppressed'
  after 'device_invalidation_completed';

alter type app.account_deletion_event_type
  add value if not exists 'operator_recovery_started'
  after 'notification_delivery_suppressed';

alter type app.account_deletion_event_type
  add value if not exists 'operator_recovery_completed'
  after 'operator_recovery_started';

alter type app.account_deletion_event_type
  add value if not exists 'request_status_synchronized'
  after 'operator_recovery_completed';

alter table app.notification_deliveries
  drop constraint if exists notification_deliveries_status_check;

alter table app.notification_deliveries
  add constraint notification_deliveries_status_check
    check (status in ('pending', 'sent', 'failed', 'suppressed'));

alter table app.notification_push_device_deliveries
  drop constraint if exists notification_push_device_deliveries_status_check;

alter table app.notification_push_device_deliveries
  add constraint notification_push_device_deliveries_status_check
    check (status in ('pending', 'sent', 'failed', 'suppressed'));

create or replace view app.account_deletion_lifecycle_state as
select
  r.id as request_id,
  r.subject_user_id,
  r.requested_by_user_id,
  r.request_status::text as request_status,
  r.requested_at,
  count(e.id)::bigint as event_count,
  coalesce(bool_or(e.event_type::text = 'dry_run_completed'), false) as dry_run_completed,
  coalesce(bool_or(e.event_type::text = 'execution_started'), false) as execution_started,
  coalesce(bool_or(e.event_type::text = 'refresh_tokens_revoked'), false) as refresh_tokens_revoked,
  coalesce(bool_or(e.event_type::text = 'profile_media_detached'), false) as profile_media_detached,
  coalesce(bool_or(e.event_type::text = 'profile_anonymized'), false) as profile_anonymized,
  coalesce(bool_or(e.event_type::text = 'app_subject_tombstoned'), false) as app_subject_tombstoned,
  coalesce(bool_or(e.event_type::text = 'provider_auth_disabled'), false) as provider_auth_disabled,
  coalesce(bool_or(e.event_type::text = 'provider_auth_missing_tolerated'), false) as provider_auth_missing_tolerated,
  coalesce(bool_or(e.event_type::text = 'media_lifecycle_cleanup_requested'), false) as media_lifecycle_cleanup_requested,
  coalesce(bool_or(e.event_type::text = 'storage_cleanup_deferred'), false) as storage_cleanup_deferred,
  coalesce(bool_or(e.event_type::text = 'verification_completed'), false) as verification_completed,
  coalesce(bool_or(e.event_type::text = 'execution_completed'), false) as execution_completed,
  coalesce(bool_or(e.event_type::text = 'execution_failed'), false) as execution_failed,
  coalesce(bool_or(e.event_type::text = 'post_execution_verification_failed'), false) as post_execution_verification_failed,
  max(e.created_at) filter (where e.event_type::text = 'execution_started') as execution_started_at,
  max(e.created_at) filter (where e.event_type::text = 'verification_completed') as verification_completed_at,
  max(e.created_at) filter (where e.event_type::text = 'execution_completed') as execution_completed_at,
  max(e.created_at) filter (
    where e.event_type::text in (
      'execution_failed',
      'post_execution_verification_failed',
      'provider_auth_verification_failed'
    )
  ) as failure_recorded_at,
  coalesce(bool_or(e.event_type::text = 'device_invalidation_completed'), false) as device_invalidation_completed,
  coalesce(bool_or(e.event_type::text = 'provider_auth_verified'), false) as provider_auth_verified,
  coalesce(bool_or(e.event_type::text = 'provider_auth_verification_failed'), false) as provider_auth_verification_failed,
  coalesce(bool_or(e.event_type::text = 'notification_delivery_suppressed'), false) as notification_delivery_suppressed,
  coalesce(bool_or(e.event_type::text = 'operator_recovery_started'), false) as operator_recovery_started,
  coalesce(bool_or(e.event_type::text = 'operator_recovery_completed'), false) as operator_recovery_completed,
  coalesce(bool_or(e.event_type::text = 'request_status_synchronized'), false) as request_status_synchronized,
  max(e.created_at) as last_event_at,
  max(e.created_at) filter (where e.event_type::text = 'operator_recovery_completed') as operator_recovery_completed_at
from app.account_deletion_requests r
left join app.account_deletion_events e
  on e.request_id = r.id
group by
  r.id,
  r.subject_user_id,
  r.requested_by_user_id,
  r.request_status,
  r.requested_at;

comment on view app.account_deletion_lifecycle_state is
  'Read-only event-derived lifecycle summary for governed account deletion execution, replay, and operator recovery diagnostics.';

comment on view app.account_deletion_lifecycle_projection is
  'Backend-owned account deletion lifecycle projection for self-service status; includes billing resolution rollup, preserves rollout-hardening convergence, and never exposes raw billing rows.';

revoke all on app.account_deletion_lifecycle_state from anon, authenticated;
grant select on app.account_deletion_lifecycle_state to service_role;
