do $$
begin
  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'auth_subject_deletion_state'
  ) then
    create type app.auth_subject_deletion_state as enum (
      'active',
      'deletion_requested',
      'tombstoned',
      'anonymized'
    );
  end if;

  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'profile_deletion_state'
  ) then
    create type app.profile_deletion_state as enum (
      'active',
      'anonymization_pending',
      'anonymized',
      'retained'
    );
  end if;

  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_request_status'
  ) then
    create type app.account_deletion_request_status as enum (
      'preflight',
      'blocked',
      'ready_for_review',
      'approved',
      'executing',
      'completed',
      'failed',
      'canceled'
    );
  end if;

  if not exists (
    select 1 from pg_type t
    join pg_namespace n on n.oid = t.typnamespace
    where n.nspname = 'app'
      and t.typname = 'account_deletion_event_type'
  ) then
    create type app.account_deletion_event_type as enum (
      'dry_run_completed',
      'request_created',
      'preflight_blocked',
      'preflight_ready',
      'operator_review_required',
      'provider_auth_missing_confirmed',
      'provider_auth_disable_planned',
      'app_subject_tombstone_planned',
      'profile_anonymization_planned',
      'refresh_token_revocation_planned',
      'media_lifecycle_cleanup_planned',
      'storage_cleanup_planned',
      'verification_completed',
      'execution_blocked',
      'execution_completed',
      'execution_failed'
    );
  end if;
end $$;

alter table app.auth_subjects
  add column deletion_state app.auth_subject_deletion_state not null
    default 'active',
  add column deletion_requested_at timestamptz,
  add column tombstoned_at timestamptz,
  add column anonymized_at timestamptz,
  add column deletion_reason text,
  add column deletion_review_required boolean not null default false,
  add constraint auth_subjects_deletion_requested_at_check
    check (
      deletion_state = 'active'::app.auth_subject_deletion_state
      or deletion_requested_at is not null
    ),
  add constraint auth_subjects_tombstone_state_check
    check (
      tombstoned_at is null
      or deletion_state in (
        'tombstoned'::app.auth_subject_deletion_state,
        'anonymized'::app.auth_subject_deletion_state
      )
    ),
  add constraint auth_subjects_anonymized_state_check
    check (
      anonymized_at is null
      or deletion_state = 'anonymized'::app.auth_subject_deletion_state
    ),
  add constraint auth_subjects_deletion_reason_not_blank_check
    check (deletion_reason is null or btrim(deletion_reason) <> '');

create index auth_subjects_deletion_state_idx
  on app.auth_subjects (deletion_state, deletion_requested_at);

alter table app.profiles
  add column deletion_state app.profile_deletion_state not null default 'active',
  add column anonymized_at timestamptz,
  add column anonymization_reason text,
  add column anonymized_display_name text,
  add constraint profiles_anonymized_state_check
    check (
      anonymized_at is null
      or deletion_state = 'anonymized'::app.profile_deletion_state
    ),
  add constraint profiles_anonymization_reason_not_blank_check
    check (anonymization_reason is null or btrim(anonymization_reason) <> ''),
  add constraint profiles_anonymized_display_name_not_blank_check
    check (
      anonymized_display_name is null
      or btrim(anonymized_display_name) <> ''
    );

create index profiles_deletion_state_idx
  on app.profiles (deletion_state, anonymized_at);

create table app.account_deletion_requests (
  id uuid primary key default gen_random_uuid(),
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  requested_by_user_id uuid
    references app.auth_subjects (user_id)
    on delete set null,
  request_status app.account_deletion_request_status not null default 'preflight',
  request_reason text,
  target_auth_user_exists boolean not null,
  target_auth_subject_exists boolean not null,
  target_profile_exists boolean not null,
  requested_at timestamptz not null default now(),
  metadata jsonb not null default '{}'::jsonb,
  constraint account_deletion_requests_reason_not_blank_check
    check (request_reason is null or btrim(request_reason) <> ''),
  constraint account_deletion_requests_metadata_object_check
    check (jsonb_typeof(metadata) = 'object'),
  constraint account_deletion_requests_subject_exists_check
    check (target_auth_user_exists or target_auth_subject_exists)
);

create index account_deletion_requests_subject_idx
  on app.account_deletion_requests (subject_user_id, requested_at desc);

create index account_deletion_requests_requested_by_idx
  on app.account_deletion_requests (requested_by_user_id, requested_at desc)
  where requested_by_user_id is not null;

create table app.account_deletion_events (
  id uuid primary key default gen_random_uuid(),
  request_id uuid not null
    references app.account_deletion_requests (id)
    on delete restrict,
  subject_user_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  actor_user_id uuid
    references app.auth_subjects (user_id)
    on delete set null,
  event_type app.account_deletion_event_type not null,
  event_metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint account_deletion_events_metadata_object_check
    check (jsonb_typeof(event_metadata) = 'object')
);

create index account_deletion_events_request_idx
  on app.account_deletion_events (request_id, created_at, id);

create index account_deletion_events_subject_idx
  on app.account_deletion_events (subject_user_id, created_at desc);

create or replace function app.prevent_account_deletion_ledger_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'account deletion ledger rows are append-only'
    using errcode = 'object_not_in_prerequisite_state';
end;
$$;

create trigger account_deletion_requests_append_only_update
before update on app.account_deletion_requests
for each row
execute function app.prevent_account_deletion_ledger_mutation();

create trigger account_deletion_requests_append_only_delete
before delete on app.account_deletion_requests
for each row
execute function app.prevent_account_deletion_ledger_mutation();

create trigger account_deletion_events_append_only_update
before update on app.account_deletion_events
for each row
execute function app.prevent_account_deletion_ledger_mutation();

create trigger account_deletion_events_append_only_delete
before delete on app.account_deletion_events
for each row
execute function app.prevent_account_deletion_ledger_mutation();

alter table app.auth_events
  drop constraint if exists auth_events_subject_user_id_fkey;

alter table app.auth_events
  add constraint auth_events_subject_user_id_fkey
  foreign key (subject_user_id)
  references app.auth_subjects (user_id)
  on delete restrict;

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
      'invitation_activation_failed',
      'account_deletion_requested',
      'account_deletion_preflight_completed',
      'account_deletion_tombstoned',
      'account_deletion_verified'
    )
  );

create or replace function app.inspect_account_deletion_dependencies(p_user_id uuid)
returns table (
  surface text,
  classification text,
  row_count bigint,
  blocking boolean
)
language sql
stable
security invoker
set search_path = pg_catalog, app, auth, storage
as $$
  with target_media as (
    select distinct ma.id,
           ma.purpose::text as purpose,
           ma.original_object_path,
           ma.playback_object_path
    from app.media_assets ma
    where ma.owner_user_id = p_user_id
       or exists (
         select 1
         from app.profile_media_placements pmp
         where pmp.media_asset_id = ma.id
           and pmp.subject_user_id = p_user_id
       )
  ),
  storage_refs as (
    select distinct
           case when purpose = 'profile_media' then 'profile-media'
                else 'course-media'
           end as bucket_id,
           original_object_path as object_name
    from target_media
    where original_object_path is not null
      and btrim(original_object_path) <> ''
    union
    select distinct 'public-media' as bucket_id,
           playback_object_path as object_name
    from target_media
    where playback_object_path is not null
      and btrim(playback_object_path) <> ''
  )
  select 'auth.users', 'AUTHORITY_ORPHAN_RISK',
         count(*)::bigint, false
  from auth.users
  where id = p_user_id
  union all
  select 'app.auth_subjects', 'SOFT_DELETE_REQUIRED',
         count(*)::bigint, count(*) = 0
  from app.auth_subjects
  where user_id = p_user_id
  union all
  select 'app.profiles', 'SOFT_DELETE_REQUIRED',
         count(*)::bigint, false
  from app.profiles
  where user_id = p_user_id
  union all
  select 'app.memberships', 'LEGALLY_AUDIT_PRESERVED',
         count(*)::bigint, count(*) > 0
  from app.memberships
  where user_id = p_user_id
  union all
  select 'app.invitations.issuing_teacher', 'LEGALLY_AUDIT_PRESERVED',
         count(*)::bigint, count(*) > 0
  from app.invitations
  where issuing_teacher_id = p_user_id
  union all
  select 'app.invitations.redeemed_by', 'LEGALLY_AUDIT_PRESERVED',
         count(*)::bigint, count(*) > 0
  from app.invitations
  where redeemed_by_user_id = p_user_id
  union all
  select 'app.refresh_tokens', 'HARD_DELETE_SAFE',
         count(*)::bigint, false
  from app.refresh_tokens
  where user_id = p_user_id
  union all
  select 'app.auth_events.subject', 'LEGALLY_AUDIT_PRESERVED',
         count(*)::bigint, count(*) > 0
  from app.auth_events
  where subject_user_id = p_user_id
  union all
  select 'app.auth_events.actor', 'LEGALLY_AUDIT_PRESERVED',
         count(*)::bigint, false
  from app.auth_events
  where actor_user_id = p_user_id
  union all
  select 'app.profile_media_placements', 'HARD_DELETE_SAFE',
         count(*)::bigint, false
  from app.profile_media_placements
  where subject_user_id = p_user_id
  union all
  select 'app.media_assets.user_scoped', 'STORAGE_CLEANUP_REQUIRED',
         count(*)::bigint, count(*) > 0
  from target_media
  union all
  select 'app.media_pipeline_events', 'APPEND_ONLY_IMMUTABLE',
         count(*)::bigint, count(*) > 0
  from app.media_pipeline_events mpe
  where exists (
    select 1
    from target_media tm
    where tm.id = mpe.media_asset_id
  )
  union all
  select 'storage.objects.media_references', 'STORAGE_CLEANUP_REQUIRED',
         count(*)::bigint, count(*) > 0
  from storage.objects o
  where exists (
    select 1
    from storage_refs sr
    where sr.bucket_id = o.bucket_id
      and sr.object_name = o.name
  );
$$;

revoke all on table app.account_deletion_requests from public, anon, authenticated;
revoke all on table app.account_deletion_events from public, anon, authenticated;
revoke all on function app.inspect_account_deletion_dependencies(uuid)
  from public, anon, authenticated;
grant select, insert on table app.account_deletion_requests to service_role;
grant select, insert on table app.account_deletion_events to service_role;
grant execute on function app.inspect_account_deletion_dependencies(uuid)
  to service_role;

comment on table app.account_deletion_requests is
  'Append-only governed account deletion request ledger. It records operator intent and target identity evidence without deleting, anonymizing, revoking, or removing storage.';

comment on table app.account_deletion_events is
  'Append-only governed account deletion lifecycle event ledger. Account deletion evidence survives subject tombstoning.';

comment on function app.inspect_account_deletion_dependencies(uuid) is
  'Read-only preflight helper for account deletion dependency inspection. It is evidence only and performs no mutation.';

comment on function app.prevent_account_deletion_ledger_mutation() is
  'Append-only guard for account deletion request and event ledgers.';

comment on column app.auth_subjects.deletion_state is
  'Canonical account-deletion lifecycle state for the application subject. Active subjects remain active until an operator-governed tombstone flow mutates this field.';

comment on column app.auth_subjects.tombstoned_at is
  'Timestamp set only by the future governed deletion execution authority when the app subject becomes a tombstone anchor.';

comment on column app.profiles.deletion_state is
  'Profile deletion/anonymization projection state. It does not own identity or account deletion authority.';

comment on constraint auth_events_subject_user_id_fkey
  on app.auth_events is
  'Auth audit events must survive account deletion through app.auth_subjects tombstoning; hard-delete cascade is forbidden.';

comment on constraint auth_events_event_type_check
  on app.auth_events is
  'Closed auth event family includes account deletion lifecycle evidence while preserving app.auth_events as audit/observability evidence only.';
