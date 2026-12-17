alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_replay_lineage_key
  unique (id, gathering_id, recording_id, completed_recording_version);

alter table app.gathering_recording_media_source_registrations
  add constraint gathering_recording_media_source_regs_artifact_media_key
  unique (artifact_id, media_asset_id);

create table if not exists app.gathering_replay_creation_envelopes (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  request_id text not null,
  request_fingerprint text not null,
  envelope_state text not null default 'creation_requested',
  envelope_version bigint not null default 1,
  policy_version text not null default 'replay_lifecycle_authority_v1',
  reason_code text,
  replay_id uuid,
  decided_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_replay_creation_envelopes_pkey primary key (id),
  constraint gathering_replay_creation_envelopes_request_key
    unique (gathering_id, request_id),
  constraint gathering_replay_creation_envelopes_id_gathering_key
    unique (id, gathering_id),
  constraint gathering_replay_creation_envelopes_gathering_fkey
    foreign key (gathering_id) references app.gatherings (id) on delete restrict,
  constraint gathering_replay_creation_envelopes_state_check
    check (envelope_state in (
      'creation_requested',
      'rejected',
      'cancelled',
      'reconciliation_required',
      'accepted'
    )),
  constraint gathering_replay_creation_envelopes_version_check
    check (envelope_version >= 1),
  constraint gathering_replay_creation_envelopes_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_replay_creation_envelopes_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_replay_creation_envelopes_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_creation_envelopes_policy_check
    check (policy_version = 'replay_lifecycle_authority_v1'),
  constraint gathering_replay_creation_envelopes_replay_shape_check
    check (
      (envelope_state = 'accepted' and replay_id is not null)
      or (envelope_state <> 'accepted' and replay_id is null)
    ),
  constraint gathering_replay_creation_envelopes_decided_shape_check
    check (
      envelope_state in ('creation_requested', 'reconciliation_required')
      or decided_at is not null
    )
);

create table if not exists app.gathering_replays (
  id uuid not null default gen_random_uuid(),

  gathering_id uuid not null,
  recording_id uuid not null,
  completed_recording_version bigint not null,
  recording_artifact_id uuid not null,
  media_id uuid not null,

  entity_state text not null default 'hidden',
  last_proven_entity_state text not null default 'hidden',
  authority_version bigint not null default 1,

  creation_envelope_id uuid not null,
  created_event_id uuid not null,
  request_id text not null,
  request_fingerprint text not null,
  policy_version text not null default 'replay_lifecycle_authority_v1',
  reason_code text,

  published_at timestamptz,
  archived_at timestamptz,
  removed_at timestamptz,
  reconciliation_required_at timestamptz,
  deleted_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_replays_pkey primary key (id),
  constraint gathering_replays_gathering_key unique (gathering_id),
  constraint gathering_replays_id_gathering_key unique (id, gathering_id),
  constraint gathering_replays_lineage_key
    unique (
      id,
      gathering_id,
      recording_id,
      completed_recording_version,
      recording_artifact_id,
      media_id
    ),
  constraint gathering_replays_envelope_key unique (creation_envelope_id),

  constraint gathering_replays_gathering_fkey
    foreign key (gathering_id) references app.gatherings (id) on delete restrict,
  constraint gathering_replays_recording_fkey
    foreign key (recording_id, gathering_id)
    references app.gathering_recordings (id, gathering_id) on delete restrict,
  constraint gathering_replays_artifact_fkey
    foreign key (
      recording_artifact_id,
      gathering_id,
      recording_id,
      completed_recording_version
    ) references app.gathering_recording_artifacts (
      id,
      gathering_id,
      recording_id,
      completed_recording_version
    ) on delete restrict,
  constraint gathering_replays_media_source_fkey
    foreign key (recording_artifact_id, media_id)
    references app.gathering_recording_media_source_registrations
      (artifact_id, media_asset_id) on delete restrict,
  constraint gathering_replays_envelope_fkey
    foreign key (creation_envelope_id, gathering_id)
    references app.gathering_replay_creation_envelopes (id, gathering_id)
    on delete restrict,

  constraint gathering_replays_state_check
    check (entity_state in (
      'hidden',
      'published',
      'archived',
      'removed',
      'reconciliation_required',
      'deleted'
    )),
  constraint gathering_replays_last_proven_check
    check (last_proven_entity_state in (
      'hidden', 'published', 'archived', 'removed'
    )),
  constraint gathering_replays_version_check check (authority_version >= 1),
  constraint gathering_replays_policy_check
    check (policy_version = 'replay_lifecycle_authority_v1'),
  constraint gathering_replays_completed_version_check
    check (completed_recording_version >= 1),
  constraint gathering_replays_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_replays_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_replays_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replays_deleted_shape_check
    check (entity_state <> 'deleted' or deleted_at is not null),
  constraint gathering_replays_published_shape_check
    check (entity_state <> 'published' or published_at is not null),
  constraint gathering_replays_reconciliation_shape_check
    check (
      entity_state <> 'reconciliation_required'
      or reconciliation_required_at is not null
    )
);

create table if not exists app.gathering_replay_source_binding_events (
  id uuid not null default gen_random_uuid(),
  replay_id uuid not null,
  envelope_id uuid not null,

  gathering_id uuid not null,
  recording_id uuid not null,
  completed_recording_version bigint not null,
  recording_artifact_id uuid not null,
  media_id uuid not null,

  event_type text not null default 'created',
  authority_version bigint not null default 1,
  request_id text not null,
  request_fingerprint text not null,
  policy_version text not null default 'replay_lifecycle_authority_v1',
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_source_binding_events_pkey primary key (id),
  constraint gathering_replay_source_binding_events_replay_key unique (replay_id),
  constraint gathering_replay_source_binding_events_id_replay_key
    unique (id, replay_id),
  constraint gathering_replay_source_binding_events_replay_fkey
    foreign key (
      replay_id,
      gathering_id,
      recording_id,
      completed_recording_version,
      recording_artifact_id,
      media_id
    ) references app.gathering_replays (
      id,
      gathering_id,
      recording_id,
      completed_recording_version,
      recording_artifact_id,
      media_id
    ) on delete restrict deferrable initially deferred,
  constraint gathering_replay_source_binding_events_envelope_fkey
    foreign key (envelope_id, gathering_id)
    references app.gathering_replay_creation_envelopes (id, gathering_id)
    on delete restrict,
  constraint gathering_replay_source_binding_events_type_check
    check (event_type = 'created'),
  constraint gathering_replay_source_binding_events_version_check
    check (authority_version = 1),
  constraint gathering_replay_source_binding_events_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_replay_source_binding_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

alter table app.gathering_replays
  add constraint gathering_replays_created_event_fkey
  foreign key (created_event_id, id)
  references app.gathering_replay_source_binding_events (id, replay_id)
  on delete restrict deferrable initially deferred;

create table if not exists app.gathering_replay_creation_events (
  id uuid not null default gen_random_uuid(),
  envelope_id uuid not null,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null,
  resulting_envelope_state text not null,
  envelope_version bigint not null,
  request_id text not null,
  request_fingerprint text not null,
  reason_code text,
  replay_id uuid,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_creation_events_pkey primary key (id),
  constraint gathering_replay_creation_events_sequence_key
    unique (envelope_id, event_sequence),
  constraint gathering_replay_creation_events_envelope_fkey
    foreign key (envelope_id, gathering_id)
    references app.gathering_replay_creation_envelopes (id, gathering_id)
    on delete restrict,
  constraint gathering_replay_creation_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_replay_creation_events_type_check
    check (event_type in (
      'creation_requested', 'rejected', 'cancelled', 'accepted'
    )),
  constraint gathering_replay_creation_events_state_check
    check (resulting_envelope_state in (
      'creation_requested', 'rejected', 'cancelled', 'accepted'
    )),
  constraint gathering_replay_creation_events_version_check
    check (envelope_version >= 1),
  constraint gathering_replay_creation_events_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_replay_creation_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_creation_events_replay_shape_check
    check (
      (event_type = 'accepted' and replay_id is not null)
      or (event_type <> 'accepted' and replay_id is null)
    ),
  constraint gathering_replay_creation_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create table if not exists app.gathering_replay_lifecycle_events (
  id uuid not null default gen_random_uuid(),
  event_scope text not null,
  envelope_id uuid,
  replay_id uuid,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null,
  from_state text,
  to_state text,
  authority_version bigint,
  envelope_version bigint,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_lifecycle_events_pkey primary key (id),
  constraint gathering_replay_lifecycle_events_sequence_key
    unique (gathering_id, event_sequence),
  constraint gathering_replay_lifecycle_events_gathering_fkey
    foreign key (gathering_id) references app.gatherings (id) on delete restrict,
  constraint gathering_replay_lifecycle_events_envelope_fkey
    foreign key (envelope_id, gathering_id)
    references app.gathering_replay_creation_envelopes (id, gathering_id)
    on delete restrict,
  constraint gathering_replay_lifecycle_events_replay_fkey
    foreign key (replay_id, gathering_id)
    references app.gathering_replays (id, gathering_id) on delete restrict,
  constraint gathering_replay_lifecycle_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_replay_lifecycle_events_scope_check
    check (event_scope in ('envelope', 'entity')),
  constraint gathering_replay_lifecycle_events_type_check
    check (event_type in (
      'lifecycle_transition',
      'reconciliation_required',
      'reconciliation_resolved'
    )),
  constraint gathering_replay_lifecycle_events_owner_shape_check
    check (
      (event_scope = 'envelope'
        and envelope_id is not null and replay_id is null)
      or (event_scope = 'entity'
        and replay_id is not null and envelope_id is null)
    ),
  constraint gathering_replay_lifecycle_events_transition_scope_check
    check (event_type <> 'lifecycle_transition' or event_scope = 'entity'),
  constraint gathering_replay_lifecycle_events_entity_state_check
    check (
      event_scope <> 'entity'
      or (
        (from_state is null or from_state in (
          'hidden', 'published', 'archived', 'removed',
          'reconciliation_required', 'deleted'
        ))
        and (to_state is null or to_state in (
          'hidden', 'published', 'archived', 'removed',
          'reconciliation_required', 'deleted'
        ))
      )
    ),
  constraint gathering_replay_lifecycle_events_envelope_state_check
    check (
      event_scope <> 'envelope'
      or (
        (from_state is null or from_state in (
          'creation_requested', 'rejected', 'cancelled',
          'reconciliation_required', 'accepted'
        ))
        and (to_state is null or to_state in (
          'creation_requested', 'rejected', 'cancelled',
          'reconciliation_required', 'accepted'
        ))
      )
    ),
  constraint gathering_replay_lifecycle_events_transition_shape_check
    check (event_type <> 'lifecycle_transition' or to_state is not null),
  constraint gathering_replay_lifecycle_events_version_check
    check (
      (authority_version is null or authority_version >= 1)
      and (envelope_version is null or envelope_version >= 1)
    ),
  constraint gathering_replay_lifecycle_events_scope_version_check
    check (
      (event_scope = 'entity' and envelope_version is null)
      or (event_scope = 'envelope' and authority_version is null)
    ),
  constraint gathering_replay_lifecycle_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_lifecycle_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create table if not exists app.gathering_replay_publication_events (
  id uuid not null default gen_random_uuid(),
  replay_id uuid not null,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null,
  from_state text,
  to_state text not null,
  authority_version bigint not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_publication_events_pkey primary key (id),
  constraint gathering_replay_publication_events_sequence_key
    unique (replay_id, event_sequence),
  constraint gathering_replay_publication_events_replay_fkey
    foreign key (replay_id, gathering_id)
    references app.gathering_replays (id, gathering_id) on delete restrict,
  constraint gathering_replay_publication_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_replay_publication_events_type_check
    check (event_type in (
      'publish', 'hide', 'archive', 'remove', 'restore', 'delete'
    )),
  constraint gathering_replay_publication_events_state_check
    check (
      (from_state is null or from_state in (
        'hidden', 'published', 'archived', 'removed',
        'reconciliation_required', 'deleted'
      ))
      and to_state in (
        'hidden', 'published', 'archived', 'removed',
        'reconciliation_required', 'deleted'
      )
    ),
  constraint gathering_replay_publication_events_restore_check
    check (event_type <> 'restore' or to_state = 'hidden'),
  constraint gathering_replay_publication_events_version_check
    check (authority_version >= 1),
  constraint gathering_replay_publication_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_publication_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create table if not exists app.gathering_replay_metadata_events (
  id uuid not null default gen_random_uuid(),
  replay_id uuid not null,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null default 'display_metadata_accepted',
  authority_version bigint not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_metadata_events_pkey primary key (id),
  constraint gathering_replay_metadata_events_sequence_key
    unique (replay_id, event_sequence),
  constraint gathering_replay_metadata_events_replay_fkey
    foreign key (replay_id, gathering_id)
    references app.gathering_replays (id, gathering_id) on delete restrict,
  constraint gathering_replay_metadata_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_replay_metadata_events_type_check
    check (event_type = 'display_metadata_accepted'),
  constraint gathering_replay_metadata_events_version_check
    check (authority_version >= 1),
  constraint gathering_replay_metadata_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_metadata_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create table if not exists app.gathering_replay_ordering_events (
  id uuid not null default gen_random_uuid(),
  replay_id uuid not null,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null default 'ordering_accepted',
  authority_version bigint not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_replay_ordering_events_pkey primary key (id),
  constraint gathering_replay_ordering_events_sequence_key
    unique (replay_id, event_sequence),
  constraint gathering_replay_ordering_events_replay_fkey
    foreign key (replay_id, gathering_id)
    references app.gathering_replays (id, gathering_id) on delete restrict,
  constraint gathering_replay_ordering_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_replay_ordering_events_type_check
    check (event_type = 'ordering_accepted'),
  constraint gathering_replay_ordering_events_version_check
    check (authority_version >= 1),
  constraint gathering_replay_ordering_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:,-]+$'),
  constraint gathering_replay_ordering_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create or replace function app.guard_canonical_gathering_replay_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.completed_recording_version is distinct from new.completed_recording_version
     or old.recording_artifact_id is distinct from new.recording_artifact_id
     or old.media_id is distinct from new.media_id
     or old.creation_envelope_id is distinct from new.creation_envelope_id
     or old.created_event_id is distinct from new.created_event_id
     or old.request_id is distinct from new.request_id
     or old.request_fingerprint is distinct from new.request_fingerprint
     or old.policy_version is distinct from new.policy_version
  then
    raise exception 'canonical Replay identity, policy, and source lineage are immutable';
  end if;

  if old.entity_state = 'deleted' then
    raise exception 'deleted Replay tombstone is terminal';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'canonical Replay authority_version must increase by exactly one';
  end if;

  if new.entity_state <> old.entity_state and not (
    (old.entity_state = 'hidden' and new.entity_state in (
      'published', 'archived', 'removed', 'reconciliation_required'
    ))
    or (old.entity_state = 'published' and new.entity_state in (
      'hidden', 'archived', 'reconciliation_required'
    ))
    or (old.entity_state = 'archived' and new.entity_state in (
      'hidden', 'removed', 'reconciliation_required'
    ))
    or (old.entity_state = 'removed' and new.entity_state in (
      'hidden', 'deleted', 'reconciliation_required'
    ))
    or (old.entity_state = 'reconciliation_required' and new.entity_state in (
      old.last_proven_entity_state, 'deleted'
    ))
  ) then
    raise exception 'illegal canonical Replay lifecycle transition: % -> %',
      old.entity_state, new.entity_state;
  end if;

  if new.entity_state in ('hidden', 'published', 'archived', 'removed') then
    new.last_proven_entity_state := new.entity_state;
  end if;

  if new.entity_state = 'published' and new.published_at is null then
    new.published_at := clock_timestamp();
  elsif new.entity_state = 'archived' and new.archived_at is null then
    new.archived_at := clock_timestamp();
  elsif new.entity_state = 'removed' and new.removed_at is null then
    new.removed_at := clock_timestamp();
  elsif new.entity_state = 'reconciliation_required' then
    new.reconciliation_required_at := clock_timestamp();
  elsif new.entity_state = 'deleted' and new.deleted_at is null then
    new.deleted_at := clock_timestamp();
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_replays_guard_update
before update on app.gathering_replays
for each row execute function app.guard_canonical_gathering_replay_update();

create or replace function app.guard_canonical_gathering_replay_envelope_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.gathering_id is distinct from new.gathering_id
     or old.request_id is distinct from new.request_id
     or old.policy_version is distinct from new.policy_version
  then
    raise exception 'Replay creation envelope identity and request are immutable';
  end if;

  if old.envelope_state = 'accepted' and new.envelope_state <> 'accepted' then
    raise exception 'accepted Replay creation envelope is terminal';
  end if;

  if old.replay_id is not null
     and new.replay_id is distinct from old.replay_id
  then
    raise exception 'accepted Replay identity reference is immutable';
  end if;

  if new.envelope_version < old.envelope_version then
    raise exception 'Replay creation envelope_version must not decrease';
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_replay_creation_envelopes_guard_update
before update on app.gathering_replay_creation_envelopes
for each row execute function app.guard_canonical_gathering_replay_envelope_update();

create or replace function app.reject_canonical_gathering_replay_append_only_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% is append-only canonical Replay history', tg_table_name;
end;
$$;

create trigger gathering_replay_creation_events_append_only
before update or delete on app.gathering_replay_creation_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create trigger gathering_replay_source_binding_events_append_only
before update or delete on app.gathering_replay_source_binding_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create trigger gathering_replay_lifecycle_events_append_only
before update or delete on app.gathering_replay_lifecycle_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create trigger gathering_replay_publication_events_append_only
before update or delete on app.gathering_replay_publication_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create trigger gathering_replay_metadata_events_append_only
before update or delete on app.gathering_replay_metadata_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create trigger gathering_replay_ordering_events_append_only
before update or delete on app.gathering_replay_ordering_events
for each row execute function app.reject_canonical_gathering_replay_append_only_mutation();

create or replace function app.reject_canonical_gathering_replay_delete()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% identity/evidence cannot be physically deleted', tg_table_name;
end;
$$;

create trigger gathering_replays_no_delete
before delete on app.gathering_replays
for each row execute function app.reject_canonical_gathering_replay_delete();

create trigger gathering_replay_creation_envelopes_no_delete
before delete on app.gathering_replay_creation_envelopes
for each row execute function app.reject_canonical_gathering_replay_delete();

create index if not exists gathering_replays_state_updated_idx
  on app.gathering_replays (entity_state, updated_at, id);

create index if not exists gathering_replay_creation_envelopes_state_idx
  on app.gathering_replay_creation_envelopes (envelope_state, updated_at, id);

create index if not exists gathering_replay_lifecycle_events_scope_idx
  on app.gathering_replay_lifecycle_events
    (gathering_id, event_scope, event_sequence);
