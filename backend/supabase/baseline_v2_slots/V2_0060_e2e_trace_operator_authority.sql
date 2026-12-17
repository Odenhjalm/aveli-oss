create table if not exists app.e2e_trace_operator_authorities (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  trace_owner text not null,
  environment text not null,
  scope text not null default 'e2e_trace_management',
  status text not null default 'active',
  expires_at timestamptz not null,
  revoked_at timestamptz,
  bound_trace_run_id uuid,
  created_by uuid not null,
  synthetic_identity boolean not null default false,
  membership_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint e2e_trace_operator_authorities_pkey primary key (id),
  constraint e2e_trace_operator_authorities_user_id_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete cascade,
  constraint e2e_trace_operator_authorities_created_by_fkey
    foreign key (created_by)
    references app.auth_subjects (user_id)
    on delete restrict,
  constraint e2e_trace_operator_authorities_trace_run_id_fkey
    foreign key (bound_trace_run_id)
    references app.e2e_trace_runs (id)
    on delete set null,
  constraint e2e_trace_operator_authorities_trace_owner_not_blank_check
    check (btrim(trace_owner) <> ''),
  constraint e2e_trace_operator_authorities_environment_check
    check (environment in ('local', 'staging', 'production')),
  constraint e2e_trace_operator_authorities_scope_check
    check (scope = 'e2e_trace_management'),
  constraint e2e_trace_operator_authorities_status_check
    check (status in ('active', 'revoked')),
  constraint e2e_trace_operator_authorities_expires_after_created_check
    check (expires_at > created_at),
  constraint e2e_trace_operator_authorities_revocation_pair_check
    check (
      (status = 'active' and revoked_at is null)
      or
      (status = 'revoked' and revoked_at is not null)
    )
);

create unique index if not exists e2e_trace_operator_active_user_uidx
  on app.e2e_trace_operator_authorities (user_id)
  where status = 'active'
    and revoked_at is null;

create unique index if not exists e2e_trace_operator_bound_trace_uidx
  on app.e2e_trace_operator_authorities (bound_trace_run_id)
  where bound_trace_run_id is not null;

create index if not exists e2e_trace_operator_active_lookup_idx
  on app.e2e_trace_operator_authorities (
    user_id,
    scope,
    environment,
    expires_at desc
  )
  where status = 'active'
    and revoked_at is null;

comment on table app.e2e_trace_operator_authorities is
  'Governed temporary E2E trace-operator authority. Scope is limited to trace-management routes and never grants app.auth_subjects.admin.';

comment on column app.e2e_trace_operator_authorities.membership_id is
  'Optional trace-owned membership identifier for synthetic operator app-entry cleanup. Passwords, tokens, signed URLs, and secrets must not be stored here.';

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
      'temporary_operator_authority_granted',
      'temporary_operator_authority_revoked',
      'invitation_activation_success',
      'invitation_activation_failed'
    )
  );

comment on constraint e2e_trace_artifacts_type_check
  on app.e2e_trace_artifacts is
  'Trace artifact ledger includes temporary trace-operator authority grant/revoke evidence without creating broad admin authority.';

comment on constraint auth_events_event_type_check
  on app.auth_events is
  'Closed auth event family includes reversible temporary trace-operator authority events for audit evidence only.';
