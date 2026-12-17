create table if not exists app.e2e_trace_runs (
  id uuid not null default gen_random_uuid(),
  trace_key text not null,
  trace_owner text not null,
  environment text not null,
  status text not null default 'creating',
  requested_by_user_id uuid not null,
  synthetic_user_id uuid,
  synthetic_email text,
  cleanup_started_at timestamptz,
  cleanup_finished_at timestamptz,
  verified_at timestamptz,
  failure_reason text,
  retained_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint e2e_trace_runs_pkey primary key (id),
  constraint e2e_trace_runs_trace_key_key unique (trace_key),
  constraint e2e_trace_runs_trace_key_not_blank_check check (btrim(trace_key) <> ''),
  constraint e2e_trace_runs_trace_owner_not_blank_check check (btrim(trace_owner) <> ''),
  constraint e2e_trace_runs_environment_check check (
    environment in ('local', 'staging', 'production')
  ),
  constraint e2e_trace_runs_status_check check (
    status in (
      'creating',
      'context_ready',
      'cleanup_in_progress',
      'cleanup_verified',
      'cleanup_retained',
      'cleanup_failed',
      'failed'
    )
  ),
  constraint e2e_trace_runs_synthetic_email_not_blank_check check (
    synthetic_email is null or btrim(synthetic_email) <> ''
  )
);

create index if not exists e2e_trace_runs_status_created_idx
  on app.e2e_trace_runs (status, created_at desc, id desc);

create index if not exists e2e_trace_runs_environment_created_idx
  on app.e2e_trace_runs (environment, created_at desc, id desc);

create index if not exists e2e_trace_runs_requested_by_idx
  on app.e2e_trace_runs (requested_by_user_id, created_at desc, id desc);

create table if not exists app.e2e_trace_artifacts (
  id uuid not null default gen_random_uuid(),
  trace_run_id uuid not null,
  artifact_type text not null,
  artifact_ref text not null,
  artifact_uuid uuid,
  artifact_metadata jsonb not null default '{}'::jsonb,
  cleanup_status text not null default 'pending',
  cleanup_order integer not null,
  cleanup_started_at timestamptz,
  cleanup_finished_at timestamptz,
  verified_at timestamptz,
  failure_reason text,
  retained_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint e2e_trace_artifacts_pkey primary key (id),
  constraint e2e_trace_artifacts_trace_run_id_fkey
    foreign key (trace_run_id)
    references app.e2e_trace_runs (id),
  constraint e2e_trace_artifacts_unique_ref_key
    unique (trace_run_id, artifact_type, artifact_ref),
  constraint e2e_trace_artifacts_type_check check (
    artifact_type in (
      'synthetic_user',
      'auth_subject',
      'teacher_role_grant',
      'course_family',
      'course',
      'lesson',
      'lesson_media',
      'media_asset',
      'storage_object'
    )
  ),
  constraint e2e_trace_artifacts_ref_not_blank_check check (btrim(artifact_ref) <> ''),
  constraint e2e_trace_artifacts_cleanup_status_check check (
    cleanup_status in (
      'pending',
      'not_applicable',
      'cleanup_in_progress',
      'deleted',
      'verified_deleted',
      'retained',
      'blocked',
      'failed',
      'not_found'
    )
  ),
  constraint e2e_trace_artifacts_cleanup_order_check check (cleanup_order > 0),
  constraint e2e_trace_artifacts_metadata_object_check check (
    jsonb_typeof(artifact_metadata) = 'object'
  )
);

create index if not exists e2e_trace_artifacts_trace_cleanup_order_idx
  on app.e2e_trace_artifacts (
    trace_run_id,
    cleanup_order desc,
    created_at desc,
    id desc
  );

create index if not exists e2e_trace_artifacts_type_status_idx
  on app.e2e_trace_artifacts (
    artifact_type,
    cleanup_status,
    created_at desc,
    id desc
  );

create index if not exists e2e_trace_artifacts_uuid_idx
  on app.e2e_trace_artifacts (artifact_uuid)
  where artifact_uuid is not null;

comment on table app.e2e_trace_runs is
  'Governed temporary E2E trace run ledger. Operational trace ownership only; not auth, role, course, lesson, media, storage, or ready-state authority.';

comment on table app.e2e_trace_artifacts is
  'Governed temporary E2E artifact ownership ledger. Cleanup evidence only; canonical domain services remain mutation authority.';

comment on column app.e2e_trace_runs.synthetic_email is
  'Synthetic identity email for trace ownership reporting. Passwords, tokens, signed URLs, and storage paths must not be stored in this ledger.';

comment on column app.e2e_trace_artifacts.artifact_metadata is
  'Non-secret operational metadata required to cleanup or report retained artifacts. Do not store passwords, tokens, signed URLs, buckets, or storage object paths.';
