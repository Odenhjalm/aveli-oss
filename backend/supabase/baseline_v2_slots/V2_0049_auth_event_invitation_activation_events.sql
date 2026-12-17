alter table app.auth_events
  drop constraint if exists auth_events_event_type_check;

alter table app.auth_events
  add constraint auth_events_event_type_check
  check (
    event_type in (
      'admin_bootstrap_consumed',
      'onboarding_completed',
      'teacher_role_granted',
      'teacher_role_revoked',
      'invitation_activation_success',
      'invitation_activation_failed'
    )
  );
