alter table app.media_upload_sessions
  add column if not exists upload_protocol text not null
    default 'legacy_backend_chunk_spool',
  add column if not exists storage_bucket text,
  add column if not exists storage_object_path text,
  add column if not exists transport_expires_at timestamptz,
  add column if not exists storage_verification_state text not null
    default 'not_applicable',
  add column if not exists storage_verified_at timestamptz,
  add column if not exists cleanup_state text not null
    default 'not_applicable';

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_upload_protocol_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_upload_protocol_check
      check (
        upload_protocol in (
          'legacy_backend_chunk_spool',
          'supabase_tus_signed'
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_storage_verification_state_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_storage_verification_state_check
      check (
        storage_verification_state in (
          'not_applicable',
          'pending',
          'verified',
          'failed'
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_cleanup_state_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_cleanup_state_check
      check (
        cleanup_state in (
          'not_applicable',
          'pending',
          'completed',
          'failed'
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_legacy_transport_metadata_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_legacy_transport_metadata_check
      check (
        upload_protocol <> 'legacy_backend_chunk_spool'
        or (
          storage_bucket is null
          and storage_object_path is null
          and transport_expires_at is null
          and storage_verification_state = 'not_applicable'
          and storage_verified_at is null
          and cleanup_state = 'not_applicable'
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_direct_storage_metadata_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_direct_storage_metadata_check
      check (
        upload_protocol <> 'supabase_tus_signed'
        or (
          storage_bucket is not null
          and length(btrim(storage_bucket)) > 0
          and storage_object_path is not null
          and length(btrim(storage_object_path)) > 0
          and transport_expires_at is not null
          and storage_verification_state in ('pending', 'verified', 'failed')
          and cleanup_state in ('pending', 'completed', 'failed')
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'media_upload_sessions'
      and c.conname = 'media_upload_sessions_storage_verified_at_check'
  ) then
    alter table app.media_upload_sessions
      add constraint media_upload_sessions_storage_verified_at_check
      check (
        (storage_verification_state = 'verified')
        = (storage_verified_at is not null)
      );
  end if;
end $$;

create index if not exists media_upload_sessions_protocol_idx
  on app.media_upload_sessions (upload_protocol, state, expires_at);

create index if not exists media_upload_sessions_storage_target_idx
  on app.media_upload_sessions (storage_bucket, storage_object_path)
  where storage_bucket is not null
    and storage_object_path is not null;

comment on column app.media_upload_sessions.upload_protocol is
  'Closed upload protocol vocabulary. legacy_backend_chunk_spool is the existing backend-local chunk spool flow; supabase_tus_signed is durable direct-to-storage resumable transport.';

comment on column app.media_upload_sessions.storage_bucket is
  'Backend-owned durable storage bucket for direct-to-storage upload sessions only. Not media truth and not frontend runtime truth.';

comment on column app.media_upload_sessions.storage_object_path is
  'Backend-owned durable storage object path for direct-to-storage upload sessions only. Not media truth and not frontend runtime truth.';

comment on column app.media_upload_sessions.transport_expires_at is
  'Expiration of short-lived upload transport credentials. Signed tokens and service-role secrets are never persisted here.';

comment on column app.media_upload_sessions.storage_verification_state is
  'Backend-owned verification state for durable uploaded bytes. It does not mark media uploaded without finalize authority.';

comment on column app.media_upload_sessions.cleanup_state is
  'Cleanup policy state for non-finalized direct-storage upload artifacts. It does not create or delete media meaning.';
