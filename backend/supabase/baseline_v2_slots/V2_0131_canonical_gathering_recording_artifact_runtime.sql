alter table app.gathering_recording_artifact_handoffs
  add constraint gathering_recording_artifact_handoffs_complete_lineage_key
  unique (
    id,
    recording_id,
    gathering_id,
    completed_recording_version,
    attempt_id,
    segment_id,
    start_evidence_decision_id,
    terminal_evidence_decision_id,
    output_descriptor_id,
    payload_fingerprint
  );

create table if not exists app.gathering_recording_artifact_intakes (
  id uuid not null default gen_random_uuid(),
  handoff_id uuid not null,
  recording_id uuid not null,
  gathering_id uuid not null,
  completed_recording_version bigint not null,
  attempt_id uuid not null,
  segment_id uuid not null,
  start_evidence_decision_id uuid not null,
  terminal_evidence_decision_id uuid not null,
  output_descriptor_id uuid not null,
  handoff_fingerprint text not null,
  request_id text not null,
  request_fingerprint text not null,
  intake_state text not null default 'received',
  authority_version bigint not null default 1,
  accepted_artifact_id uuid,
  reason_code text,
  received_at timestamptz not null default now(),
  decided_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_artifact_intakes_pkey primary key (id),
  constraint gathering_recording_artifact_intakes_id_lineage_state_key
    unique (id, handoff_id, recording_id, gathering_id, intake_state),
  constraint gathering_recording_artifact_intakes_id_lineage_key
    unique (id, handoff_id, recording_id, gathering_id),
  constraint gathering_recording_artifact_intakes_handoff_key unique (handoff_id),
  constraint gathering_recording_artifact_intakes_recording_key unique (recording_id),
  constraint gathering_recording_artifact_intakes_handoff_fkey
    foreign key (
      handoff_id,
      recording_id,
      gathering_id,
      completed_recording_version,
      attempt_id,
      segment_id,
      start_evidence_decision_id,
      terminal_evidence_decision_id,
      output_descriptor_id,
      handoff_fingerprint
    ) references app.gathering_recording_artifact_handoffs (
      id,
      recording_id,
      gathering_id,
      completed_recording_version,
      attempt_id,
      segment_id,
      start_evidence_decision_id,
      terminal_evidence_decision_id,
      output_descriptor_id,
      payload_fingerprint
    ) on delete restrict,
  constraint gathering_recording_artifact_intakes_state_check
    check (intake_state in (
      'received',
      'processing',
      'accepted',
      'rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifact_intakes_version_check
    check (authority_version >= 1),
  constraint gathering_recording_artifact_intakes_fingerprint_check
    check (handoff_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_intakes_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_recording_artifact_intakes_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_intakes_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_artifact_intakes_decision_shape_check
    check (
      (intake_state in ('accepted', 'rejected') and decided_at is not null)
      or intake_state not in ('accepted', 'rejected')
    ),
  constraint gathering_recording_artifact_intakes_artifact_shape_check
    check (
      (intake_state = 'accepted' and accepted_artifact_id is not null)
      or (intake_state <> 'accepted' and accepted_artifact_id is null)
    )
);

create table if not exists app.gathering_recording_artifact_intake_events (
  id uuid not null default gen_random_uuid(),
  intake_id uuid not null,
  handoff_id uuid not null,
  recording_id uuid not null,
  gathering_id uuid not null,
  event_sequence integer not null,
  event_type text not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_artifact_intake_events_pkey primary key (id),
  constraint gathering_recording_artifact_intake_events_sequence_key
    unique (intake_id, event_sequence),
  constraint gathering_recording_artifact_intake_events_intake_fkey
    foreign key (intake_id, handoff_id, recording_id, gathering_id)
    references app.gathering_recording_artifact_intakes
      (id, handoff_id, recording_id, gathering_id)
    on delete restrict,
  constraint gathering_recording_artifact_intake_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_recording_artifact_intake_events_type_check
    check (event_type in (
      'received',
      'duplicate',
      'claimed',
      'accepted',
      'rejected',
      'conflict',
      'retry_scheduled',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifact_intake_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_artifact_intake_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

create table if not exists app.gathering_recording_artifacts (
  id uuid not null default gen_random_uuid(),
  gathering_id uuid not null,
  recording_id uuid not null,
  completed_recording_version bigint not null,
  handoff_id uuid not null,
  intake_id uuid not null,
  accepted_intake_state text not null default 'accepted',
  attempt_id uuid not null,
  segment_id uuid not null,
  start_evidence_decision_id uuid not null,
  terminal_evidence_decision_id uuid not null,
  output_descriptor_id uuid not null,
  handoff_fingerprint text not null,
  lifecycle_state text not null default 'validation_pending',
  last_proven_pending_state text not null default 'validation_pending',
  authority_version bigint not null default 1,
  policy_version text not null default 'recording_artifact_operational_policy_v1',
  validation_result text not null default 'pending',
  review_result text not null default 'pending',
  moderation_result text not null default 'pending',
  retention_disposition text not null default 'pending',
  validation_decision_id uuid,
  review_decision_id uuid,
  moderation_decision_id uuid,
  retention_decision_id uuid,
  promotion_readiness_decision_id uuid,
  deletion_decision_id uuid,
  source_cleanup_obligation_id uuid,
  source_cleanup_work_kind text not null default 'source_cleanup',
  accepted_validation_evidence_id uuid,
  promotion_ready_version bigint,
  media_promotion_request_id uuid,
  unresolved_conflict boolean not null default false,
  validation_accepted_at timestamptz,
  review_decided_at timestamptz,
  moderation_decided_at timestamptz,
  retention_accepted_at timestamptz,
  promotion_ready_at timestamptz,
  deleted_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_artifacts_pkey primary key (id),
  constraint gathering_recording_artifacts_recording_key unique (recording_id),
  constraint gathering_recording_artifacts_handoff_key unique (handoff_id),
  constraint gathering_recording_artifacts_intake_key unique (intake_id),
  constraint gathering_recording_artifacts_id_lineage_key
    unique (id, gathering_id, recording_id),
  constraint gathering_recording_artifacts_id_intake_lineage_key
    unique (id, gathering_id, recording_id, intake_id),
  constraint gathering_recording_artifacts_id_promotion_version_key
    unique (id, gathering_id, recording_id, promotion_ready_version),
  constraint gathering_recording_artifacts_handoff_fkey
    foreign key (
      handoff_id,
      recording_id,
      gathering_id,
      completed_recording_version,
      attempt_id,
      segment_id,
      start_evidence_decision_id,
      terminal_evidence_decision_id,
      output_descriptor_id,
      handoff_fingerprint
    ) references app.gathering_recording_artifact_handoffs (
      id,
      recording_id,
      gathering_id,
      completed_recording_version,
      attempt_id,
      segment_id,
      start_evidence_decision_id,
      terminal_evidence_decision_id,
      output_descriptor_id,
      payload_fingerprint
    ) on delete restrict,
  constraint gathering_recording_artifacts_intake_fkey
    foreign key (
      intake_id,
      handoff_id,
      recording_id,
      gathering_id,
      accepted_intake_state
    ) references app.gathering_recording_artifact_intakes (
      id,
      handoff_id,
      recording_id,
      gathering_id,
      intake_state
    ) on delete restrict deferrable initially deferred,
  constraint gathering_recording_artifacts_state_check
    check (lifecycle_state in (
      'validation_pending',
      'validation_rejected',
      'review_pending',
      'review_rejected',
      'moderation_pending',
      'moderation_rejected',
      'retention_pending',
      'retained_only',
      'promotion_ready',
      'reconciliation_required',
      'deleted'
    )),
  constraint gathering_recording_artifacts_pending_stage_check
    check (last_proven_pending_state in (
      'validation_pending',
      'review_pending',
      'moderation_pending',
      'retention_pending'
    )),
  constraint gathering_recording_artifacts_version_check
    check (authority_version >= 1),
  constraint gathering_recording_artifacts_policy_check
    check (policy_version = 'recording_artifact_operational_policy_v1'),
  constraint gathering_recording_artifacts_intake_state_check
    check (accepted_intake_state = 'accepted'),
  constraint gathering_recording_artifacts_handoff_fingerprint_check
    check (handoff_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifacts_cleanup_kind_check
    check (source_cleanup_work_kind = 'source_cleanup'),
  constraint gathering_recording_artifacts_validation_result_check
    check (validation_result in (
      'pending', 'accepted', 'rejected', 'reconciliation_required'
    )),
  constraint gathering_recording_artifacts_review_result_check
    check (review_result in (
      'pending', 'accepted', 'not_required', 'rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifacts_moderation_result_check
    check (moderation_result in (
      'pending', 'accepted', 'not_required', 'rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifacts_retention_check
    check (retention_disposition in (
      'pending',
      'retained_until_authorized_deletion',
      'reconciliation_required'
    )),
  constraint gathering_recording_artifacts_validation_shape_check
    check (
      (validation_result = 'pending' and validation_decision_id is null)
      or (validation_result in ('rejected', 'reconciliation_required')
        and validation_decision_id is not null)
      or (validation_result = 'accepted'
        and validation_decision_id is not null
        and accepted_validation_evidence_id is not null
        and validation_accepted_at is not null)
    ),
  constraint gathering_recording_artifacts_review_shape_check
    check (
      (review_result = 'pending' and review_decision_id is null)
      or (review_result in (
          'accepted', 'not_required', 'rejected', 'reconciliation_required'
        )
        and review_decision_id is not null
        and review_decided_at is not null)
    ),
  constraint gathering_recording_artifacts_moderation_shape_check
    check (
      (moderation_result = 'pending' and moderation_decision_id is null)
      or (moderation_result in (
          'accepted', 'not_required', 'rejected', 'reconciliation_required'
        )
        and moderation_decision_id is not null
        and moderation_decided_at is not null)
    ),
  constraint gathering_recording_artifacts_retention_shape_check
    check (
      (retention_disposition = 'pending' and retention_decision_id is null)
      or (retention_disposition = 'reconciliation_required'
        and retention_decision_id is not null)
      or (retention_disposition = 'retained_until_authorized_deletion'
        and retention_decision_id is not null
        and retention_accepted_at is not null)
    ),
  constraint gathering_recording_artifacts_stage_order_check
    check (
      (lifecycle_state not in (
          'review_pending', 'review_rejected', 'moderation_pending',
          'moderation_rejected', 'retention_pending',
          'promotion_ready'
        ) or validation_result = 'accepted')
      and (lifecycle_state not in (
          'moderation_pending', 'moderation_rejected', 'retention_pending',
          'promotion_ready'
        ) or review_result in ('accepted', 'not_required'))
      and (lifecycle_state not in (
          'retention_pending', 'promotion_ready'
        ) or moderation_result in ('accepted', 'not_required'))
    ),
  constraint gathering_recording_artifacts_rejection_shape_check
    check (
      (lifecycle_state <> 'validation_rejected' or validation_result = 'rejected')
      and (lifecycle_state <> 'review_rejected' or review_result = 'rejected')
      and (lifecycle_state <> 'moderation_rejected' or moderation_result = 'rejected')
      and (lifecycle_state <> 'retained_only'
        or retention_disposition = 'retained_until_authorized_deletion')
    ),
  constraint gathering_recording_artifacts_reconciliation_shape_check
    check (
      lifecycle_state <> 'reconciliation_required'
      or unresolved_conflict
      or validation_result = 'reconciliation_required'
      or review_result = 'reconciliation_required'
      or moderation_result = 'reconciliation_required'
      or retention_disposition = 'reconciliation_required'
    ),
  constraint gathering_recording_artifacts_promotion_ready_shape_check
    check (
      lifecycle_state <> 'promotion_ready'
      or (
        validation_result = 'accepted'
        and review_result in ('accepted', 'not_required')
        and moderation_result in ('accepted', 'not_required')
        and retention_disposition = 'retained_until_authorized_deletion'
        and not unresolved_conflict
        and promotion_readiness_decision_id is not null
        and promotion_ready_version is not null
        and promotion_ready_version = authority_version
        and media_promotion_request_id is not null
        and promotion_ready_at is not null
      )
    ),
  constraint gathering_recording_artifacts_historical_completion_shape_check
    check (
      promotion_ready_version is null
      or (
        promotion_ready_version >= 1
        and promotion_readiness_decision_id is not null
        and media_promotion_request_id is not null
        and promotion_ready_at is not null
      )
    ),
  constraint gathering_recording_artifacts_deleted_shape_check
    check (
      lifecycle_state <> 'deleted'
      or (
        deletion_decision_id is not null
        and source_cleanup_obligation_id is not null
        and deleted_at is not null
      )
    )
);

alter table app.gathering_recording_artifact_intakes
  add constraint gathering_recording_artifact_intakes_artifact_fkey
  foreign key (accepted_artifact_id, gathering_id, recording_id, id)
  references app.gathering_recording_artifacts
    (id, gathering_id, recording_id, intake_id)
  on delete restrict deferrable initially deferred;

create table if not exists app.gathering_recording_artifact_work_obligations (
  id uuid not null default gen_random_uuid(),
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  work_kind text not null,
  policy_version text not null default 'recording_artifact_operational_policy_v1',
  obligation_state text not null default 'pending',
  authority_version bigint not null default 1,
  attempts integer not null default 0,
  max_attempts integer not null,
  next_attempt_at timestamptz,
  claim_token uuid,
  claimed_at timestamptz,
  completed_at timestamptz,
  last_reason_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_artifact_work_obligations_pkey primary key (id),
  constraint gathering_recording_artifact_work_obligations_id_lineage_kind_key
    unique (id, artifact_id, gathering_id, recording_id, work_kind),
  constraint gathering_recording_artifact_work_obligations_semantic_key
    unique (artifact_id, work_kind, policy_version),
  constraint gathering_recording_artifact_work_obligations_artifact_fkey
    foreign key (artifact_id, gathering_id, recording_id)
    references app.gathering_recording_artifacts (id, gathering_id, recording_id)
    on delete restrict,
  constraint gathering_recording_artifact_work_obligations_kind_check
    check (work_kind in (
      'source_validation',
      'review_policy',
      'moderation_policy',
      'retention_policy',
      'reconciliation',
      'source_cleanup'
    )),
  constraint gathering_recording_artifact_work_obligations_policy_check
    check (policy_version = 'recording_artifact_operational_policy_v1'),
  constraint gathering_recording_artifact_work_obligations_state_check
    check (obligation_state in (
      'pending',
      'claimed',
      'retry_wait',
      'succeeded',
      'rejected',
      'reconciliation_required',
      'cancelled'
    )),
  constraint gathering_recording_artifact_work_obligations_version_check
    check (authority_version >= 1),
  constraint gathering_recording_artifact_work_obligations_attempts_check
    check (attempts >= 0 and max_attempts >= 1 and attempts <= max_attempts),
  constraint gathering_recording_artifact_work_obligations_claim_check
    check (
      (obligation_state = 'claimed' and claim_token is not null and claimed_at is not null)
      or obligation_state <> 'claimed'
    ),
  constraint gathering_recording_artifact_work_obligations_completed_check
    check (
      (obligation_state in ('succeeded', 'rejected', 'cancelled')
        and completed_at is not null)
      or obligation_state not in ('succeeded', 'rejected', 'cancelled')
    ),
  constraint gathering_recording_artifact_work_obligations_reason_check
    check (last_reason_code is null or last_reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_artifact_work_events (
  id uuid not null default gen_random_uuid(),
  obligation_id uuid not null,
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  work_kind text not null,
  event_sequence integer not null,
  event_type text not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_artifact_work_events_pkey primary key (id),
  constraint gathering_recording_artifact_work_events_sequence_key
    unique (obligation_id, event_sequence),
  constraint gathering_recording_artifact_work_events_obligation_fkey
    foreign key (obligation_id, artifact_id, gathering_id, recording_id, work_kind)
    references app.gathering_recording_artifact_work_obligations
      (id, artifact_id, gathering_id, recording_id, work_kind)
    on delete restrict,
  constraint gathering_recording_artifact_work_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_recording_artifact_work_events_type_check
    check (event_type in (
      'created',
      'claimed',
      'retry_scheduled',
      'evidence_recorded',
      'succeeded',
      'rejected',
      'reconciliation_required',
      'cancelled',
      'stale_claim_recovered'
    )),
  constraint gathering_recording_artifact_work_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_artifact_work_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_cleanup_obligation_fkey
  foreign key (
    source_cleanup_obligation_id,
    id,
    gathering_id,
    recording_id,
    source_cleanup_work_kind
  ) references app.gathering_recording_artifact_work_obligations (
    id,
    artifact_id,
    gathering_id,
    recording_id,
    work_kind
  ) on delete restrict deferrable initially deferred;

create table if not exists app.gathering_recording_artifact_validation_evidence (
  id uuid not null default gen_random_uuid(),
  obligation_id uuid not null,
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  work_kind text not null default 'source_validation',
  validation_sequence integer not null,
  policy_version text not null default 'recording_artifact_operational_policy_v1',
  resolution_policy_version text not null,
  capability_profile text not null default 'recording_replay_video_source_capability_v1',
  toolchain_version text not null,
  source_identity_fingerprint text,
  source_version_fingerprint text,
  descriptor_resolution_result text not null,
  existence_result text not null,
  readability_result text not null,
  non_empty_result text not null,
  stability_result text not null,
  integrity_result text not null,
  integrity_method text,
  checksum_algorithm text,
  sha256_digest text,
  byte_count bigint,
  container_result text not null,
  container_name text,
  primary_video_codec text,
  video_stream_count integer,
  audio_stream_count integer,
  audio_codecs jsonb not null default '[]'::jsonb,
  duration_result text not null,
  container_duration_ms bigint,
  primary_video_duration_ms bigint,
  duration_ms bigint,
  capability_result text not null,
  decode_eof_result text not null,
  usability_result text not null,
  validation_outcome text not null,
  evidence_fingerprint text not null,
  reason_code text not null,
  created_at timestamptz not null default now(),

  constraint gathering_recording_artifact_validation_evidence_pkey primary key (id),
  constraint gathering_recording_artifact_validation_evidence_id_result_key
    unique (id, artifact_id, gathering_id, recording_id, validation_outcome),
  constraint gathering_recording_artifact_validation_evidence_id_lineage_key
    unique (id, artifact_id, gathering_id, recording_id),
  constraint gathering_recording_artifact_validation_evidence_sequence_key
    unique (obligation_id, validation_sequence),
  constraint gathering_recording_artifact_validation_evidence_fingerprint_key
    unique (artifact_id, evidence_fingerprint),
  constraint gathering_recording_artifact_validation_evidence_obligation_fkey
    foreign key (obligation_id, artifact_id, gathering_id, recording_id, work_kind)
    references app.gathering_recording_artifact_work_obligations
      (id, artifact_id, gathering_id, recording_id, work_kind)
    on delete restrict,
  constraint gathering_recording_artifact_validation_evidence_kind_check
    check (work_kind = 'source_validation'),
  constraint gathering_recording_artifact_validation_evidence_sequence_check
    check (validation_sequence >= 1),
  constraint gathering_recording_artifact_validation_evidence_policy_check
    check (policy_version = 'recording_artifact_operational_policy_v1'),
  constraint gathering_recording_artifact_validation_evidence_capability_check
    check (capability_profile = 'recording_replay_video_source_capability_v1'),
  constraint gathering_recording_artifact_validation_evidence_versions_check
    check (
      btrim(resolution_policy_version) <> ''
      and btrim(toolchain_version) <> ''
    ),
  constraint gathering_recording_artifact_validation_evidence_source_fingerprint_check
    check (
      (source_identity_fingerprint is null
        or source_identity_fingerprint ~ '^[0-9a-f]{64}$')
      and (
        source_version_fingerprint is null
        or source_version_fingerprint ~ '^[0-9a-f]{64}$'
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_check_result_check
    check (
      descriptor_resolution_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and existence_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and readability_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and non_empty_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and stability_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and integrity_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and container_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and duration_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and usability_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
      and decode_eof_result in (
        'accepted', 'rejected', 'retryable', 'reconciliation_required'
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_integrity_method_check
    check (
      integrity_method is null
      or integrity_method in (
        'trusted_sha256_match', 'second_complete_read_match'
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_sha256_check
    check (
      (checksum_algorithm is null and sha256_digest is null)
      or (
        checksum_algorithm = 'sha256'
        and sha256_digest is not null
        and sha256_digest ~ '^[0-9a-f]{64}$'
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_byte_count_check
    check (byte_count is null or byte_count >= 0),
  constraint gathering_recording_artifact_validation_evidence_stream_count_check
    check (
      (video_stream_count is null or video_stream_count >= 0)
      and (audio_stream_count is null or audio_stream_count >= 0)
    ),
  constraint gathering_recording_artifact_validation_evidence_audio_codecs_check
    check (jsonb_typeof(audio_codecs) = 'array'),
  constraint gathering_recording_artifact_validation_evidence_duration_check
    check (
      (container_duration_ms is null or container_duration_ms > 0)
      and (primary_video_duration_ms is null or primary_video_duration_ms > 0)
      and (duration_ms is null or duration_ms > 0)
      and (
        container_duration_ms is null
        or primary_video_duration_ms is null
        or abs(container_duration_ms - primary_video_duration_ms)::numeric
          <= greatest(
            2000::numeric,
            greatest(container_duration_ms, primary_video_duration_ms)::numeric * 0.02
          )
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_capability_result_check
    check (capability_result in (
      'supported_direct', 'supported_transcode', 'unsupported', 'unknown'
    )),
  constraint gathering_recording_artifact_validation_evidence_outcome_check
    check (validation_outcome in (
      'accepted', 'rejected', 'retryable', 'reconciliation_required'
    )),
  constraint gathering_recording_artifact_validation_evidence_accepted_shape_check
    check (
      validation_outcome <> 'accepted'
      or (
        source_identity_fingerprint is not null
        and source_identity_fingerprint ~ '^[0-9a-f]{64}$'
        and source_version_fingerprint is not null
        and source_version_fingerprint ~ '^[0-9a-f]{64}$'
        and descriptor_resolution_result = 'accepted'
        and existence_result = 'accepted'
        and readability_result = 'accepted'
        and non_empty_result = 'accepted'
        and stability_result = 'accepted'
        and integrity_result = 'accepted'
        and integrity_method in (
          'trusted_sha256_match', 'second_complete_read_match'
        )
        and checksum_algorithm = 'sha256'
        and sha256_digest is not null
        and sha256_digest ~ '^[0-9a-f]{64}$'
        and byte_count is not null
        and byte_count > 0
        and container_result = 'accepted'
        and container_name is not null
        and btrim(container_name) <> ''
        and primary_video_codec is not null
        and btrim(primary_video_codec) <> ''
        and video_stream_count is not null
        and video_stream_count = 1
        and audio_stream_count is not null
        and audio_stream_count >= 0
        and duration_result = 'accepted'
        and (
          container_duration_ms is not null
          or primary_video_duration_ms is not null
        )
        and duration_ms is not null
        and duration_ms > 0
        and capability_result in ('supported_direct', 'supported_transcode')
        and decode_eof_result = 'accepted'
        and usability_result = 'accepted'
      )
    ),
  constraint gathering_recording_artifact_validation_evidence_fingerprint_check
    check (evidence_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_validation_evidence_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_artifact_decisions (
  id uuid not null default gen_random_uuid(),
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  decision_sequence integer not null,
  observed_artifact_version bigint not null,
  resulting_artifact_version bigint,
  decision_stage text not null,
  decision_outcome text not null,
  previous_lifecycle_state text,
  resulting_lifecycle_state text,
  actor_class text not null,
  policy_version text not null default 'recording_artifact_operational_policy_v1',
  validation_evidence_id uuid,
  request_id text not null,
  request_fingerprint text not null,
  authority_evidence_fingerprint text not null,
  reason_code text not null,
  safe_metadata jsonb not null default '{}'::jsonb,
  decided_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_artifact_decisions_pkey primary key (id),
  constraint gathering_recording_artifact_decisions_id_lineage_key
    unique (id, artifact_id, gathering_id, recording_id),
  constraint gathering_recording_artifact_decisions_id_stage_outcome_key
    unique (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ),
  constraint gathering_recording_artifact_decisions_sequence_key
    unique (artifact_id, decision_sequence),
  constraint gathering_recording_artifact_decisions_request_key
    unique (artifact_id, request_id),
  constraint gathering_recording_artifact_decisions_artifact_fkey
    foreign key (artifact_id, gathering_id, recording_id)
    references app.gathering_recording_artifacts (id, gathering_id, recording_id)
    on delete restrict,
  constraint gathering_recording_artifact_decisions_validation_evidence_fkey
    foreign key (validation_evidence_id, artifact_id, gathering_id, recording_id)
    references app.gathering_recording_artifact_validation_evidence
      (id, artifact_id, gathering_id, recording_id)
    on delete restrict,
  constraint gathering_recording_artifact_decisions_sequence_check
    check (decision_sequence >= 1),
  constraint gathering_recording_artifact_decisions_version_check
    check (
      observed_artifact_version >= 1
      and (
        resulting_artifact_version is null
        or resulting_artifact_version = observed_artifact_version + 1
      )
    ),
  constraint gathering_recording_artifact_decisions_stage_check
    check (decision_stage in (
      'intake',
      'validation',
      'review',
      'moderation',
      'retention',
      'reconciliation',
      'deletion',
      'promotion_readiness'
    )),
  constraint gathering_recording_artifact_decisions_outcome_check
    check (decision_outcome in (
      'accepted',
      'rejected',
      'retryable',
      'not_required',
      'reconciliation_required',
      'retained_until_authorized_deletion',
      'retained_only',
      'deleted',
      'promotion_ready'
    )),
  constraint gathering_recording_artifact_decisions_stage_outcome_check
    check (
      (decision_stage = 'intake'
        and decision_outcome in ('accepted', 'rejected', 'reconciliation_required'))
      or (decision_stage = 'validation'
        and decision_outcome in (
          'accepted', 'rejected', 'retryable', 'reconciliation_required'
        ))
      or (decision_stage in ('review', 'moderation')
        and decision_outcome in (
          'accepted', 'rejected', 'not_required', 'reconciliation_required'
        ))
      or (decision_stage = 'retention'
        and decision_outcome in (
          'retained_until_authorized_deletion',
          'reconciliation_required'
        ))
      or (decision_stage = 'reconciliation'
        and decision_outcome in (
          'accepted', 'rejected', 'reconciliation_required',
          'retained_only', 'deleted', 'promotion_ready'
        ))
      or (decision_stage = 'deletion'
        and decision_outcome in ('accepted', 'rejected', 'reconciliation_required', 'deleted'))
      or (decision_stage = 'promotion_readiness'
        and decision_outcome in ('promotion_ready', 'reconciliation_required'))
    ),
  constraint gathering_recording_artifact_decisions_state_check
    check (
      (previous_lifecycle_state is null or previous_lifecycle_state in (
        'validation_pending', 'validation_rejected', 'review_pending',
        'review_rejected', 'moderation_pending', 'moderation_rejected',
        'retention_pending', 'retained_only', 'promotion_ready',
        'reconciliation_required', 'deleted'
      ))
      and (resulting_lifecycle_state is null or resulting_lifecycle_state in (
        'validation_pending', 'validation_rejected', 'review_pending',
        'review_rejected', 'moderation_pending', 'moderation_rejected',
        'retention_pending', 'retained_only', 'promotion_ready',
        'reconciliation_required', 'deleted'
      ))
    ),
  constraint gathering_recording_artifact_decisions_actor_check
    check (actor_class in (
      'artifact_authority',
      'system_policy',
      'authorized_operator_intent',
      'authorized_teacher_intent'
    )),
  constraint gathering_recording_artifact_decisions_policy_check
    check (policy_version = 'recording_artifact_operational_policy_v1'),
  constraint gathering_recording_artifact_decisions_request_id_check
    check (btrim(request_id) <> '' and length(request_id) <= 128),
  constraint gathering_recording_artifact_decisions_request_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_decisions_evidence_fingerprint_check
    check (authority_evidence_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_artifact_decisions_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_artifact_decisions_validation_evidence_shape_check
    check (
      (decision_stage = 'validation' and validation_evidence_id is not null)
      or (decision_stage <> 'validation' and validation_evidence_id is null)
    ),
  constraint gathering_recording_artifact_decisions_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id',
        'reviewer_notes', 'moderation_material'
      ])
    )
);

create table if not exists app.gathering_recording_artifact_media_promotion_requests (
  id uuid not null default gen_random_uuid(),
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  promotion_ready_version bigint not null,
  output_descriptor_id uuid not null,
  validation_evidence_id uuid not null,
  validation_evidence_outcome text not null default 'accepted',
  validation_decision_id uuid not null,
  validation_decision_stage text not null default 'validation',
  validation_decision_outcome text not null default 'accepted',
  review_decision_id uuid not null,
  review_decision_stage text not null default 'review',
  review_decision_outcome text not null,
  moderation_decision_id uuid not null,
  moderation_decision_stage text not null default 'moderation',
  moderation_decision_outcome text not null,
  retention_decision_id uuid not null,
  retention_decision_stage text not null default 'retention',
  retention_decision_outcome text not null default 'retained_until_authorized_deletion',
  promotion_readiness_decision_id uuid not null,
  promotion_readiness_decision_stage text not null default 'promotion_readiness',
  promotion_readiness_decision_outcome text not null default 'promotion_ready',
  request_fingerprint text not null,
  request_state text not null default 'pending',
  authority_version bigint not null default 1,
  delivery_attempts integer not null default 0,
  next_attempt_at timestamptz,
  locked_at timestamptz,
  last_reason_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gra_media_promotion_requests_pkey
    primary key (id),
  constraint gra_media_promotion_requests_id_lineage_version_key
    unique (id, artifact_id, gathering_id, recording_id, promotion_ready_version),
  constraint gra_media_promotion_requests_artifact_key
    unique (artifact_id),
  constraint gra_media_promotion_requests_fingerprint_key
    unique (request_fingerprint),
  constraint gra_media_promotion_requests_artifact_fkey
    foreign key (artifact_id, gathering_id, recording_id, promotion_ready_version)
    references app.gathering_recording_artifacts
      (id, gathering_id, recording_id, promotion_ready_version)
    on delete restrict deferrable initially deferred,
  constraint gra_media_promotion_requests_descriptor_fkey
    foreign key (output_descriptor_id, recording_id, gathering_id)
    references app.recording_output_descriptors (id, recording_id, gathering_id)
    on delete restrict,
  constraint gra_media_promotion_requests_validation_evidence_fkey
    foreign key (
      validation_evidence_id,
      artifact_id,
      gathering_id,
      recording_id,
      validation_evidence_outcome
    ) references app.gathering_recording_artifact_validation_evidence (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      validation_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_validation_decision_fkey
    foreign key (
      validation_decision_id,
      artifact_id,
      gathering_id,
      recording_id,
      validation_decision_stage,
      validation_decision_outcome
    ) references app.gathering_recording_artifact_decisions (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_review_decision_fkey
    foreign key (
      review_decision_id,
      artifact_id,
      gathering_id,
      recording_id,
      review_decision_stage,
      review_decision_outcome
    ) references app.gathering_recording_artifact_decisions (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_moderation_decision_fkey
    foreign key (
      moderation_decision_id,
      artifact_id,
      gathering_id,
      recording_id,
      moderation_decision_stage,
      moderation_decision_outcome
    ) references app.gathering_recording_artifact_decisions (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_retention_decision_fkey
    foreign key (
      retention_decision_id,
      artifact_id,
      gathering_id,
      recording_id,
      retention_decision_stage,
      retention_decision_outcome
    ) references app.gathering_recording_artifact_decisions (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_readiness_decision_fkey
    foreign key (
      promotion_readiness_decision_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_readiness_decision_stage,
      promotion_readiness_decision_outcome
    ) references app.gathering_recording_artifact_decisions (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      decision_stage,
      decision_outcome
    ) on delete restrict,
  constraint gra_media_promotion_requests_version_check
    check (promotion_ready_version >= 1 and authority_version >= 1),
  constraint gra_media_promotion_requests_validation_check
    check (
      validation_evidence_outcome = 'accepted'
      and validation_decision_stage = 'validation'
      and validation_decision_outcome = 'accepted'
    ),
  constraint gra_media_promotion_requests_review_check
    check (
      review_decision_stage = 'review'
      and review_decision_outcome in ('accepted', 'not_required')
    ),
  constraint gra_media_promotion_requests_moderation_check
    check (
      moderation_decision_stage = 'moderation'
      and moderation_decision_outcome in ('accepted', 'not_required')
    ),
  constraint gra_media_promotion_requests_retention_check
    check (
      retention_decision_stage = 'retention'
      and retention_decision_outcome = 'retained_until_authorized_deletion'
    ),
  constraint gra_media_promotion_requests_readiness_check
    check (
      promotion_readiness_decision_stage = 'promotion_readiness'
      and promotion_readiness_decision_outcome = 'promotion_ready'
    ),
  constraint gra_media_promotion_requests_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gra_media_promotion_requests_state_check
    check (request_state in (
      'pending',
      'processing',
      'retry_wait',
      'delivered',
      'receiver_accepted',
      'receiver_rejected',
      'reconciliation_required'
    )),
  constraint gra_media_promotion_requests_attempts_check
    check (delivery_attempts >= 0),
  constraint gra_media_promotion_requests_reason_check
    check (last_reason_code is null or last_reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_artifact_media_promotion_request_events (
  id uuid not null default gen_random_uuid(),
  request_id uuid not null,
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  promotion_ready_version bigint not null,
  event_sequence integer not null,
  event_type text not null,
  reason_code text,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gra_media_promotion_request_events_pkey
    primary key (id),
  constraint gra_media_promotion_request_events_sequence_key
    unique (request_id, event_sequence),
  constraint gra_media_promotion_request_events_request_fkey
    foreign key (
      request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version
    ) references app.gathering_recording_artifact_media_promotion_requests (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version
    ) on delete restrict,
  constraint gra_media_promotion_request_events_sequence_check
    check (event_sequence >= 1),
  constraint gra_media_promotion_request_events_type_check
    check (event_type in (
      'created',
      'claimed',
      'delivered',
      'retry_scheduled',
      'receiver_accepted',
      'receiver_rejected',
      'reconciliation_required',
      'artifact_deleted_preacceptance',
      'stale_claim_recovered'
    )),
  constraint gra_media_promotion_request_events_reason_check
    check (reason_code is null or reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gra_media_promotion_request_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and not (safe_metadata ?| array[
        'raw_payload', 'signed_url', 'url', 'storage_path', 'object_key',
        'checksum', 'content', 'bytes', 'probe_output', 'subject_id'
      ])
    )
);

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_validation_evidence_fkey
  foreign key (accepted_validation_evidence_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_validation_evidence
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_validation_decision_fkey
  foreign key (validation_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_review_decision_fkey
  foreign key (review_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_moderation_decision_fkey
  foreign key (moderation_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_retention_decision_fkey
  foreign key (retention_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_readiness_decision_fkey
  foreign key (promotion_readiness_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_deletion_decision_fkey
  foreign key (deletion_decision_id, id, gathering_id, recording_id)
  references app.gathering_recording_artifact_decisions
    (id, artifact_id, gathering_id, recording_id)
  on delete restrict;

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_promotion_request_fkey
  foreign key (
    media_promotion_request_id,
    id,
    gathering_id,
    recording_id,
    promotion_ready_version
  ) references app.gathering_recording_artifact_media_promotion_requests (
    id,
    artifact_id,
    gathering_id,
    recording_id,
    promotion_ready_version
  ) on delete restrict deferrable initially deferred;

create or replace function app.guard_recording_lineage_current_row_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_table_name = 'gathering_recording_attempts' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id
       or old.attempt_number <> new.attempt_number
       or old.provider_name <> new.provider_name
       or old.provider_room_mapping_id <> new.provider_room_mapping_id
       or old.request_id <> new.request_id
       or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'Recording attempt identity and correlation are immutable'; end if;
    if old.closed_at is not null then raise exception 'closed Recording attempt is immutable'; end if;
    if old.provider_egress_reference is not null
       and new.provider_egress_reference is distinct from old.provider_egress_reference
    then raise exception 'Recording attempt provider egress mapping is immutable'; end if;
  elsif tg_table_name = 'gathering_recording_closure_obligations' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id or old.attempt_id <> new.attempt_id
       or old.request_id <> new.request_id or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'Recording closure obligation identity is immutable'; end if;
  elsif tg_table_name = 'recording_provider_commands' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id or old.attempt_id <> new.attempt_id
       or old.command_kind <> new.command_kind
       or old.output_slot_id is distinct from new.output_slot_id
       or old.provider_room_mapping_id <> new.provider_room_mapping_id
       or old.request_id <> new.request_id or old.request_fingerprint <> new.request_fingerprint
    then raise exception 'semantic Recording provider command identity is immutable'; end if;
  elsif tg_table_name = 'recording_provider_evidence_queue' then
    if old.id <> new.id or old.event_identity_id <> new.event_identity_id
       or old.receipt_id <> new.receipt_id or old.provider_name <> new.provider_name
       or old.classifier_profile <> new.classifier_profile
       or old.normalized_status <> new.normalized_status
       or old.terminal_outcome_class <> new.terminal_outcome_class
       or old.gathering_id is distinct from new.gathering_id
       or old.recording_id is distinct from new.recording_id
       or old.attempt_id is distinct from new.attempt_id
       or old.command_id is distinct from new.command_id
       or old.segment_id is distinct from new.segment_id
    then raise exception 'normalized Recording provider evidence is immutable'; end if;
  elsif tg_table_name = 'gathering_recording_artifact_handoffs' then
    if old.id <> new.id or old.recording_id <> new.recording_id
       or old.gathering_id <> new.gathering_id
       or old.completed_recording_version <> new.completed_recording_version
       or old.attempt_id <> new.attempt_id or old.segment_id <> new.segment_id
       or old.start_evidence_decision_id <> new.start_evidence_decision_id
       or old.terminal_evidence_decision_id <> new.terminal_evidence_decision_id
       or old.output_descriptor_id <> new.output_descriptor_id
       or old.payload_fingerprint <> new.payload_fingerprint
    then raise exception 'Recording Artifact handoff lineage is immutable'; end if;
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create or replace function app.guard_canonical_recording_artifact_intake_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.handoff_id is distinct from new.handoff_id
     or old.recording_id is distinct from new.recording_id
     or old.gathering_id is distinct from new.gathering_id
     or old.completed_recording_version is distinct from new.completed_recording_version
     or old.attempt_id is distinct from new.attempt_id
     or old.segment_id is distinct from new.segment_id
     or old.start_evidence_decision_id is distinct from new.start_evidence_decision_id
     or old.terminal_evidence_decision_id is distinct from new.terminal_evidence_decision_id
     or old.output_descriptor_id is distinct from new.output_descriptor_id
     or old.handoff_fingerprint is distinct from new.handoff_fingerprint
  then
    raise exception 'Artifact intake identity and Recording lineage are immutable';
  end if;

  if old.intake_state in ('accepted', 'rejected') then
    raise exception 'decided Artifact intake is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Artifact intake authority_version must increase by exactly one';
  end if;

  if new.intake_state <> old.intake_state and not (
    (old.intake_state = 'received' and new.intake_state in (
      'processing', 'accepted', 'rejected', 'reconciliation_required'
    ))
    or (old.intake_state = 'processing' and new.intake_state in (
      'accepted', 'rejected', 'reconciliation_required'
    ))
    or (old.intake_state = 'reconciliation_required' and new.intake_state in (
      'processing', 'accepted', 'rejected'
    ))
  ) then
    raise exception 'illegal Artifact intake transition: % -> %',
      old.intake_state, new.intake_state;
  end if;

  if new.intake_state in ('accepted', 'rejected') and new.decided_at is null then
    new.decided_at := clock_timestamp();
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_artifact_intakes_guard_update
before update on app.gathering_recording_artifact_intakes
for each row execute function app.guard_canonical_recording_artifact_intake_update();

create or replace function app.enforce_canonical_gathering_recording_artifact_insert()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if new.lifecycle_state <> 'validation_pending'
     or new.last_proven_pending_state <> 'validation_pending'
     or new.authority_version <> 1
     or new.validation_result <> 'pending'
     or new.review_result <> 'pending'
     or new.moderation_result <> 'pending'
     or new.retention_disposition <> 'pending'
     or new.validation_decision_id is not null
     or new.review_decision_id is not null
     or new.moderation_decision_id is not null
     or new.retention_decision_id is not null
     or new.promotion_readiness_decision_id is not null
     or new.deletion_decision_id is not null
     or new.source_cleanup_obligation_id is not null
     or new.accepted_validation_evidence_id is not null
     or new.promotion_ready_version is not null
     or new.media_promotion_request_id is not null
     or new.unresolved_conflict
     or new.promotion_ready_at is not null
     or new.deleted_at is not null
  then
    raise exception 'canonical Artifact identity must begin in validation_pending';
  end if;
  return new;
end;
$$;

create trigger gathering_recording_artifacts_enforce_insert
before insert on app.gathering_recording_artifacts
for each row execute function app.enforce_canonical_gathering_recording_artifact_insert();

create or replace function app.guard_canonical_gathering_recording_artifact_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.completed_recording_version is distinct from new.completed_recording_version
     or old.handoff_id is distinct from new.handoff_id
     or old.intake_id is distinct from new.intake_id
     or old.accepted_intake_state is distinct from new.accepted_intake_state
     or old.attempt_id is distinct from new.attempt_id
     or old.segment_id is distinct from new.segment_id
     or old.start_evidence_decision_id is distinct from new.start_evidence_decision_id
     or old.terminal_evidence_decision_id is distinct from new.terminal_evidence_decision_id
     or old.output_descriptor_id is distinct from new.output_descriptor_id
     or old.handoff_fingerprint is distinct from new.handoff_fingerprint
     or old.policy_version is distinct from new.policy_version
  then
    raise exception 'canonical Artifact identity, policy, and source lineage are immutable';
  end if;

  if old.lifecycle_state = 'deleted' then
    raise exception 'deleted Artifact tombstone is terminal';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'canonical Artifact authority_version must increase by exactly one';
  end if;

  if (old.validation_decision_id is not null
        and old.validation_result <> 'reconciliation_required'
        and new.validation_decision_id is distinct from old.validation_decision_id)
     or (old.review_decision_id is not null
        and old.review_result <> 'reconciliation_required'
        and new.review_decision_id is distinct from old.review_decision_id)
     or (old.moderation_decision_id is not null
        and old.moderation_result <> 'reconciliation_required'
        and new.moderation_decision_id is distinct from old.moderation_decision_id)
     or (old.retention_decision_id is not null
        and old.retention_disposition <> 'reconciliation_required'
        and new.retention_decision_id is distinct from old.retention_decision_id)
     or (old.promotion_readiness_decision_id is not null
        and new.promotion_readiness_decision_id is distinct from old.promotion_readiness_decision_id)
     or (old.deletion_decision_id is not null
        and new.deletion_decision_id is distinct from old.deletion_decision_id)
     or (old.source_cleanup_obligation_id is not null
        and new.source_cleanup_obligation_id is distinct from old.source_cleanup_obligation_id)
     or (old.accepted_validation_evidence_id is not null
        and new.accepted_validation_evidence_id is distinct from old.accepted_validation_evidence_id)
  then
    raise exception 'accepted Artifact decision and evidence pointers are write-once';
  end if;

  if old.validation_result in ('accepted', 'rejected')
     and new.validation_result is distinct from old.validation_result
  then
    raise exception 'proven Artifact validation result is immutable';
  end if;
  if old.review_result in ('accepted', 'not_required', 'rejected')
     and new.review_result is distinct from old.review_result
  then
    raise exception 'proven Artifact review result is immutable';
  end if;
  if old.moderation_result in ('accepted', 'not_required', 'rejected')
     and new.moderation_result is distinct from old.moderation_result
  then
    raise exception 'proven Artifact moderation result is immutable';
  end if;
  if old.retention_disposition = 'retained_until_authorized_deletion'
     and new.retention_disposition is distinct from old.retention_disposition
  then
    raise exception 'accepted Artifact retention disposition is immutable';
  end if;

  if (old.validation_accepted_at is not null
        and new.validation_accepted_at is distinct from old.validation_accepted_at)
     or (old.review_decided_at is not null
        and old.review_result <> 'reconciliation_required'
        and new.review_decided_at is distinct from old.review_decided_at)
     or (old.moderation_decided_at is not null
        and old.moderation_result <> 'reconciliation_required'
        and new.moderation_decided_at is distinct from old.moderation_decided_at)
     or (old.retention_accepted_at is not null
        and new.retention_accepted_at is distinct from old.retention_accepted_at)
     or (old.deleted_at is not null
        and new.deleted_at is distinct from old.deleted_at)
  then
    raise exception 'Artifact decision timestamps are write-once';
  end if;

  if old.promotion_ready_version is not null
     and new.promotion_ready_version is distinct from old.promotion_ready_version
  then
    raise exception 'Artifact historical completion version is immutable';
  end if;
  if old.promotion_ready_at is not null
     and new.promotion_ready_at is distinct from old.promotion_ready_at
  then
    raise exception 'Artifact historical completion time is immutable';
  end if;
  if old.media_promotion_request_id is not null
     and new.media_promotion_request_id is distinct from old.media_promotion_request_id
  then
    raise exception 'semantic Artifact Media promotion request is immutable';
  end if;

  if new.lifecycle_state <> old.lifecycle_state and not (
    (old.lifecycle_state = 'validation_pending' and new.lifecycle_state in (
      'review_pending', 'validation_rejected', 'reconciliation_required', 'deleted'
    ))
    or (old.lifecycle_state = 'review_pending' and new.lifecycle_state in (
      'moderation_pending', 'review_rejected', 'retained_only',
      'reconciliation_required', 'deleted'
    ))
    or (old.lifecycle_state = 'moderation_pending' and new.lifecycle_state in (
      'retention_pending', 'moderation_rejected', 'retained_only',
      'reconciliation_required', 'deleted'
    ))
    or (old.lifecycle_state = 'retention_pending' and new.lifecycle_state in (
      'promotion_ready', 'retained_only', 'reconciliation_required', 'deleted'
    ))
    or (old.lifecycle_state in (
      'validation_rejected', 'review_rejected', 'moderation_rejected'
    ) and new.lifecycle_state in ('retained_only', 'deleted'))
    or (old.lifecycle_state = 'retained_only' and new.lifecycle_state = 'deleted')
    or (old.lifecycle_state = 'promotion_ready' and new.lifecycle_state = 'deleted')
    or (old.lifecycle_state = 'reconciliation_required' and new.lifecycle_state in (
      'validation_pending', 'validation_rejected', 'review_pending',
      'review_rejected', 'moderation_pending', 'moderation_rejected',
      'retention_pending', 'retained_only', 'promotion_ready', 'deleted'
    ))
  ) then
    raise exception 'illegal canonical Artifact lifecycle transition: % -> %',
      old.lifecycle_state, new.lifecycle_state;
  end if;

  if new.lifecycle_state in (
    'validation_pending', 'review_pending', 'moderation_pending', 'retention_pending'
  ) then
    new.last_proven_pending_state := new.lifecycle_state;
  end if;

  if new.lifecycle_state = 'promotion_ready' and old.lifecycle_state <> 'promotion_ready' then
    if new.promotion_ready_version is null then
      new.promotion_ready_version := new.authority_version;
    end if;
    if new.promotion_ready_at is null then
      new.promotion_ready_at := clock_timestamp();
    end if;
  elsif new.lifecycle_state = 'deleted' and new.deleted_at is null then
    new.deleted_at := clock_timestamp();
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_artifacts_guard_update
before update on app.gathering_recording_artifacts
for each row execute function app.guard_canonical_gathering_recording_artifact_update();

create or replace function app.guard_canonical_recording_artifact_work_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.artifact_id is distinct from new.artifact_id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.work_kind is distinct from new.work_kind
     or old.policy_version is distinct from new.policy_version
     or old.max_attempts is distinct from new.max_attempts
  then
    raise exception 'Artifact work obligation identity and policy are immutable';
  end if;

  if old.obligation_state in ('succeeded', 'rejected', 'cancelled') then
    raise exception 'terminal Artifact work obligation is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Artifact work authority_version must increase by exactly one';
  end if;

  if new.obligation_state <> old.obligation_state and not (
    (old.obligation_state = 'pending' and new.obligation_state in (
      'claimed', 'retry_wait', 'succeeded', 'rejected',
      'reconciliation_required', 'cancelled'
    ))
    or (old.obligation_state = 'claimed' and new.obligation_state in (
      'retry_wait', 'succeeded', 'rejected', 'reconciliation_required', 'cancelled'
    ))
    or (old.obligation_state = 'retry_wait' and new.obligation_state in (
      'claimed', 'reconciliation_required', 'cancelled'
    ))
    or (old.obligation_state = 'reconciliation_required'
      and new.obligation_state in ('pending', 'claimed', 'succeeded', 'rejected', 'cancelled'))
  ) then
    raise exception 'illegal Artifact work transition: % -> %',
      old.obligation_state, new.obligation_state;
  end if;

  if new.obligation_state in ('succeeded', 'rejected', 'cancelled')
     and new.completed_at is null
  then
    new.completed_at := clock_timestamp();
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_artifact_work_obligations_guard_update
before update on app.gathering_recording_artifact_work_obligations
for each row execute function app.guard_canonical_recording_artifact_work_update();

create or replace function app.enforce_canonical_artifact_promotion_request_insert()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if new.request_state <> 'pending'
     or new.authority_version <> 1
     or new.delivery_attempts <> 0
     or new.locked_at is not null
  then
    raise exception 'semantic Artifact Media promotion request must begin pending';
  end if;
  return new;
end;
$$;

create trigger gathering_recording_artifact_media_promotion_requests_enforce_insert
before insert on app.gathering_recording_artifact_media_promotion_requests
for each row execute function app.enforce_canonical_artifact_promotion_request_insert();

create or replace function app.guard_canonical_artifact_promotion_request_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.artifact_id is distinct from new.artifact_id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.promotion_ready_version is distinct from new.promotion_ready_version
     or old.output_descriptor_id is distinct from new.output_descriptor_id
     or old.validation_evidence_id is distinct from new.validation_evidence_id
     or old.validation_decision_id is distinct from new.validation_decision_id
     or old.review_decision_id is distinct from new.review_decision_id
     or old.moderation_decision_id is distinct from new.moderation_decision_id
     or old.retention_decision_id is distinct from new.retention_decision_id
     or old.promotion_readiness_decision_id is distinct from new.promotion_readiness_decision_id
     or old.request_fingerprint is distinct from new.request_fingerprint
  then
    raise exception 'Artifact Media promotion request identity and lineage are immutable';
  end if;

  if old.request_state in ('receiver_accepted', 'receiver_rejected') then
    raise exception 'terminal Artifact Media promotion request is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Artifact Media promotion request version must increase by exactly one';
  end if;

  if new.request_state <> old.request_state and not (
    (old.request_state = 'pending' and new.request_state in (
      'processing', 'delivered', 'retry_wait', 'receiver_rejected',
      'reconciliation_required'
    ))
    or (old.request_state = 'processing' and new.request_state in (
      'delivered', 'retry_wait', 'receiver_accepted', 'receiver_rejected',
      'reconciliation_required'
    ))
    or (old.request_state = 'delivered' and new.request_state in (
      'receiver_accepted', 'receiver_rejected', 'retry_wait',
      'reconciliation_required'
    ))
    or (old.request_state = 'retry_wait' and new.request_state in (
      'processing', 'reconciliation_required'
    ))
    or (old.request_state = 'reconciliation_required' and new.request_state in (
      'pending', 'processing', 'delivered', 'receiver_accepted',
      'receiver_rejected'
    ))
  ) then
    raise exception 'illegal Artifact Media promotion request transition: % -> %',
      old.request_state, new.request_state;
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_artifact_media_promotion_requests_guard_update
before update on app.gathering_recording_artifact_media_promotion_requests
for each row execute function app.guard_canonical_artifact_promotion_request_update();

create or replace function app.reject_canonical_recording_artifact_append_only_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% is append-only canonical Artifact evidence', tg_table_name;
end;
$$;

create trigger gathering_recording_artifact_intake_events_append_only
before update or delete on app.gathering_recording_artifact_intake_events
for each row execute function app.reject_canonical_recording_artifact_append_only_mutation();

create trigger gathering_recording_artifact_work_events_append_only
before update or delete on app.gathering_recording_artifact_work_events
for each row execute function app.reject_canonical_recording_artifact_append_only_mutation();

create trigger gathering_recording_artifact_validation_evidence_append_only
before update or delete on app.gathering_recording_artifact_validation_evidence
for each row execute function app.reject_canonical_recording_artifact_append_only_mutation();

create trigger gathering_recording_artifact_decisions_append_only
before update or delete on app.gathering_recording_artifact_decisions
for each row execute function app.reject_canonical_recording_artifact_append_only_mutation();

create trigger gathering_recording_artifact_media_promotion_request_events_append_only
before update or delete on app.gathering_recording_artifact_media_promotion_request_events
for each row execute function app.reject_canonical_recording_artifact_append_only_mutation();

create or replace function app.reject_canonical_recording_artifact_delete()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% identity/evidence cannot be physically deleted', tg_table_name;
end;
$$;

create trigger gathering_recording_artifact_handoffs_no_delete
before delete on app.gathering_recording_artifact_handoffs
for each row execute function app.reject_canonical_recording_artifact_delete();

create trigger gathering_recording_artifact_intakes_no_delete
before delete on app.gathering_recording_artifact_intakes
for each row execute function app.reject_canonical_recording_artifact_delete();

create trigger gathering_recording_artifacts_no_delete
before delete on app.gathering_recording_artifacts
for each row execute function app.reject_canonical_recording_artifact_delete();

create trigger gathering_recording_artifact_work_obligations_no_delete
before delete on app.gathering_recording_artifact_work_obligations
for each row execute function app.reject_canonical_recording_artifact_delete();

create trigger gathering_recording_artifact_media_promotion_requests_no_delete
before delete on app.gathering_recording_artifact_media_promotion_requests
for each row execute function app.reject_canonical_recording_artifact_delete();

create index if not exists gathering_recording_artifact_intakes_claim_idx
  on app.gathering_recording_artifact_intakes
    (intake_state, updated_at, id);

create index if not exists gathering_recording_artifacts_state_idx
  on app.gathering_recording_artifacts
    (lifecycle_state, updated_at, id);

create index if not exists gathering_recording_artifact_work_claim_idx
  on app.gathering_recording_artifact_work_obligations
    (work_kind, obligation_state, next_attempt_at, created_at, id);

create index if not exists gathering_recording_artifact_media_promotion_claim_idx
  on app.gathering_recording_artifact_media_promotion_requests
    (request_state, next_attempt_at, created_at, id);

comment on table app.gathering_recording_artifact_intakes is
  'Artifact-owned idempotent intake of one completed Recording handoff. Rejection creates no Artifact identity; exact redelivery reuses this semantic intake.';

comment on table app.gathering_recording_artifacts is
  'Canonical Backend Gathering Artifact Authority current state. One stable non-reusable identity per accepted completed Recording; no Classroom, Media, Replay, provider, storage, or frontend identity owns this row.';

comment on table app.gathering_recording_artifact_validation_evidence is
  'Protected source-validation evidence under APA policy v1. Never expose source coordinates, checksums, byte counts, duration, codec/container details, or tool output to frontend or ordinary observability.';

comment on table app.gathering_recording_artifact_decisions is
  'Append-only Artifact authority decision and lifecycle history. Safe metadata excludes raw content, source coordinates, checksums, probe output, private notes, and unnecessary subject identity.';

comment on table app.gathering_recording_artifact_media_promotion_requests is
  'One semantic outbound Media-promotion request per historically promotion-ready Artifact. It contains no Media identity and cannot create or mutate Media or Replay truth.';

comment on column app.gathering_recording_artifacts.promotion_ready_version is
  'Write-once historical Artifact completion version, preserved after later Artifact deletion.';
