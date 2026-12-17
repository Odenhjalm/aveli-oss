alter table app.e2e_trace_artifacts
  drop constraint if exists e2e_trace_artifacts_type_check;

alter table app.e2e_trace_artifacts
  add constraint e2e_trace_artifacts_type_check check (
    artifact_type in (
      'synthetic_user',
      'auth_subject',
      'onboarding_completion',
      'teacher_role_grant',
      'classroom',
      'gathering',
      'enrollment',
      'membership',
      'provider_room',
      'media',
      'file',
      'invitation',
      'payment',
      'notification',
      'billing_audit_log',
      'operator_authority_grant',
      'operator_authority_revoke',
      'course_family',
      'course',
      'lesson',
      'lesson_media',
      'media_asset',
      'storage_object'
    )
  );

comment on constraint e2e_trace_artifacts_type_check
  on app.e2e_trace_artifacts is
  'Trace artifact ledger admits the closed SAF acceptance resource projection plus documented trace support artifacts without creating product authority.';
