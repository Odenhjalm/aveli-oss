alter type app.media_purpose add value if not exists 'classroom_recording_artifact';

create table if not exists app.classroom_recording_artifacts (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  live_activity_key text,
  source_provider_handoff_evidence_id uuid,
  artifact_status text not null default 'candidate',
  promotion_status text not null default 'not_requested',
  review_status text not null default 'review_pending',
  moderation_status text not null default 'pending',
  retention_status text not null default 'active',
  media_asset_id uuid,
  created_by_subject_id uuid,
  reason_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_recording_artifacts_pkey primary key (id),

  constraint classroom_recording_artifacts_id_classroom_key
    unique (id, classroom_id),

  constraint classroom_recording_artifacts_provider_handoff_key
    unique (source_provider_handoff_evidence_id),

  constraint classroom_recording_artifacts_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_recording_artifacts_provider_handoff_fkey
    foreign key (source_provider_handoff_evidence_id)
    references app.provider_downstream_handoff_evidence (id)
    on delete restrict,

  constraint classroom_recording_artifacts_media_asset_id_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,

  constraint classroom_recording_artifacts_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_recording_artifacts_live_activity_key_check
    check (live_activity_key is null or btrim(live_activity_key) <> ''),

  constraint classroom_recording_artifacts_status_check
    check (
      artifact_status in (
        'candidate',
        'promotion_requested',
        'promotion_processing',
        'promotion_failed',
        'promoted',
        'review_pending',
        'approved',
        'rejected',
        'hidden',
        'archived',
        'removed'
      )
    ),

  constraint classroom_recording_artifacts_promotion_status_check
    check (
      promotion_status in (
        'not_requested',
        'requested',
        'processing',
        'failed',
        'completed'
      )
    ),

  constraint classroom_recording_artifacts_review_status_check
    check (review_status in ('review_pending', 'approved', 'rejected')),

  constraint classroom_recording_artifacts_moderation_status_check
    check (moderation_status in ('pending', 'approved', 'blocked')),

  constraint classroom_recording_artifacts_retention_status_check
    check (retention_status in ('active', 'retention_locked', 'archived', 'removed')),

  constraint classroom_recording_artifacts_promoted_media_check
    check (
      (artifact_status not in ('promoted', 'approved') and promotion_status <> 'completed')
      or media_asset_id is not null
    ),

  constraint classroom_recording_artifacts_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.classroom_replays (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  recording_artifact_id uuid not null,
  replay_status text not null default 'pending',
  visibility text not null default 'hidden',
  title text not null,
  description text,
  display_order integer not null default 0,
  published_by_subject_id uuid,
  published_at timestamptz,
  hidden_at timestamptz,
  archived_at timestamptz,
  removed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_replays_pkey primary key (id),

  constraint classroom_replays_id_classroom_key
    unique (id, classroom_id),

  constraint classroom_replays_artifact_key
    unique (recording_artifact_id),

  constraint classroom_replays_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_replays_artifact_classroom_fkey
    foreign key (recording_artifact_id, classroom_id)
    references app.classroom_recording_artifacts (id, classroom_id)
    on delete restrict,

  constraint classroom_replays_published_by_subject_id_fkey
    foreign key (published_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_replays_status_check
    check (
      replay_status in (
        'unavailable',
        'pending',
        'published',
        'hidden',
        'archived',
        'removed'
      )
    ),

  constraint classroom_replays_visibility_check
    check (visibility in ('visible', 'hidden')),

  constraint classroom_replays_display_order_check
    check (display_order >= 0),

  constraint classroom_replays_title_check
    check (length(btrim(title)) >= 1 and length(title) <= 200),

  constraint classroom_replays_description_check
    check (
      description is null
      or (length(btrim(description)) >= 1 and length(description) <= 2000)
    ),

  constraint classroom_replays_published_state_check
    check (
      replay_status <> 'published'
      or (
        visibility = 'visible'
        and published_by_subject_id is not null
        and published_at is not null
      )
    ),

  constraint classroom_replays_hidden_state_check
    check (replay_status <> 'hidden' or hidden_at is not null),

  constraint classroom_replays_archived_state_check
    check (replay_status <> 'archived' or archived_at is not null),

  constraint classroom_replays_removed_state_check
    check (replay_status <> 'removed' or removed_at is not null)
);

create table if not exists app.classroom_replay_audit_events (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  replay_id uuid,
  recording_artifact_id uuid,
  actor_subject_id uuid,
  event_type text not null,
  reason_code text,
  audit_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_replay_audit_events_pkey primary key (id),

  constraint classroom_replay_audit_events_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_replay_audit_events_replay_classroom_fkey
    foreign key (replay_id, classroom_id)
    references app.classroom_replays (id, classroom_id)
    on delete restrict,

  constraint classroom_replay_audit_events_artifact_classroom_fkey
    foreign key (recording_artifact_id, classroom_id)
    references app.classroom_recording_artifacts (id, classroom_id)
    on delete restrict,

  constraint classroom_replay_audit_events_actor_subject_id_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_replay_audit_events_type_check
    check (
      event_type in (
        'artifact_evaluated',
        'promotion_requested',
        'promotion_completed',
        'review_completed',
        'replay_published',
        'replay_hidden',
        'replay_archived',
        'replay_removed',
        'replay_projected',
        'raw_url_exclusion_verified'
      )
    ),

  constraint classroom_replay_audit_events_reason_code_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),

  constraint classroom_replay_audit_events_metadata_check
    check (jsonb_typeof(audit_metadata) = 'object')
);

create index if not exists classroom_recording_artifacts_classroom_status_idx
  on app.classroom_recording_artifacts (
    classroom_id,
    artifact_status,
    promotion_status,
    review_status,
    updated_at desc
  );

create index if not exists classroom_recording_artifacts_media_asset_idx
  on app.classroom_recording_artifacts (media_asset_id)
  where media_asset_id is not null;

create index if not exists classroom_replays_classroom_status_order_idx
  on app.classroom_replays (
    classroom_id,
    replay_status,
    visibility,
    display_order,
    published_at desc,
    id
  );

create index if not exists classroom_replay_audit_events_classroom_idx
  on app.classroom_replay_audit_events (classroom_id, event_type, occurred_at desc);

create or replace function app.prevent_classroom_replay_audit_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'classroom replay audit events are append-only evidence';
end;
$$;

drop trigger if exists classroom_replay_audit_events_append_only
  on app.classroom_replay_audit_events;

create trigger classroom_replay_audit_events_append_only
before update or delete on app.classroom_replay_audit_events
for each row
execute function app.prevent_classroom_replay_audit_mutation();

comment on table app.classroom_recording_artifacts is
  'Backend-owned Classroom Recording Artifact source truth. Provider recording evidence is evidence only and never artifact identity, Replay publication, media readiness, or frontend output.';

comment on table app.classroom_replays is
  'Backend-owned Classroom Replay source truth. Replays belong only inside their Course Family Classroom and never expose provider recording ids, provider URLs, storage paths, or raw storage URLs.';

comment on table app.classroom_replay_audit_events is
  'Append-only Replay and Recording Artifact audit evidence. Audit metadata must not contain raw provider URLs, raw storage URLs, provider secrets, raw payloads, or Product Authority.';
