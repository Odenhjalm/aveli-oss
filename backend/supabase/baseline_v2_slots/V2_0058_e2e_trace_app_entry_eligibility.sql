alter table app.e2e_trace_artifacts
  drop constraint if exists e2e_trace_artifacts_type_check;

alter table app.e2e_trace_artifacts
  add constraint e2e_trace_artifacts_type_check check (
    artifact_type in (
      'synthetic_user',
      'auth_subject',
      'onboarding_completion',
      'teacher_role_grant',
      'membership',
      'billing_audit_log',
      'course_family',
      'course',
      'lesson',
      'lesson_media',
      'media_asset',
      'storage_object'
    )
  );

alter table app.e2e_trace_artifacts
  drop constraint if exists e2e_trace_artifacts_cleanup_status_check;

alter table app.e2e_trace_artifacts
  add constraint e2e_trace_artifacts_cleanup_status_check check (
    cleanup_status in (
      'pending',
      'not_applicable',
      'cleanup_in_progress',
      'deleted',
      'verified_deleted',
      'verified_inactive',
      'retained',
      'blocked',
      'failed',
      'not_found'
    )
  );

comment on constraint e2e_trace_artifacts_type_check
  on app.e2e_trace_artifacts is
  'Trace-owned artifact ledger includes onboarding, membership, and append-only audit observability artifacts without creating alternate app-entry authority.';

comment on constraint e2e_trace_artifacts_cleanup_status_check
  on app.e2e_trace_artifacts is
  'Trace cleanup can verify membership authority was made inactive without deleting the canonical app.memberships row.';
