alter type app.media_state add value if not exists 'ingesting';
alter type app.media_state add value if not exists 'validating';
alter type app.media_state add value if not exists 'reconciliation_required';
alter type app.media_state add value if not exists 'deleted';

alter table app.media_assets
  add column if not exists recording_media_authority_version bigint,
  add column if not exists recording_media_deleted_at timestamptz;

alter table app.media_assets
  add constraint media_assets_recording_authority_shape_check
  check (
    (
      purpose::text = 'classroom_recording_artifact'
      and (
        (
          recording_media_authority_version is null
          and recording_media_deleted_at is null
        )
        or (
          recording_media_authority_version >= 1
          and (
            (state::text = 'deleted' and recording_media_deleted_at is not null)
            or (state::text <> 'deleted' and recording_media_deleted_at is null)
          )
        )
      )
    )
    or (
      purpose::text <> 'classroom_recording_artifact'
      and recording_media_authority_version is null
      and recording_media_deleted_at is null
    )
  );

alter table app.gathering_recording_artifact_media_promotion_requests
  add constraint gra_media_promotion_requests_exact_source_key
  unique (
    id,
    artifact_id,
    gathering_id,
    recording_id,
    promotion_ready_version,
    output_descriptor_id,
    validation_evidence_id,
    validation_evidence_outcome,
    request_fingerprint
  );

alter table app.gathering_recording_artifact_validation_evidence
  add constraint gathering_recording_artifact_validation_exact_source_key
  unique (
    id,
    artifact_id,
    gathering_id,
    recording_id,
    validation_outcome,
    source_identity_fingerprint,
    source_version_fingerprint,
    container_name,
    capability_result,
    sha256_digest,
    byte_count,
    duration_ms
  );

alter table app.recording_output_descriptors
  add constraint recording_output_descriptors_exact_resolution_key
  unique (
    id,
    recording_id,
    gathering_id,
    resolution_version,
    resolution_policy_version
  );

alter table app.gathering_recording_artifacts
  add constraint gathering_recording_artifacts_exact_media_source_key
  unique (
    id,
    gathering_id,
    recording_id,
    completed_recording_version,
    promotion_ready_version,
    output_descriptor_id,
    accepted_validation_evidence_id
  );

create table if not exists app.gathering_recording_media_intakes (
  id uuid not null default gen_random_uuid(),
  promotion_request_id uuid not null,
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  promotion_ready_version bigint not null,
  request_fingerprint text not null,
  intake_state text not null default 'intake_requested',
  intake_result text not null default 'pending',
  media_asset_id uuid,
  authority_version bigint not null default 1,
  claim_token uuid,
  claimed_at timestamptz,
  attempts integer not null default 0,
  max_attempts integer not null default 3,
  next_attempt_at timestamptz,
  unresolved_conflict boolean not null default false,
  last_reason_code text not null default 'media_intake_received',
  received_at timestamptz not null default now(),
  decided_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_media_intakes_pkey primary key (id),
  constraint gathering_recording_media_intakes_request_key
    unique (promotion_request_id),
  constraint gathering_recording_media_intakes_artifact_key
    unique (artifact_id),
  constraint gathering_recording_media_intakes_fingerprint_key
    unique (request_fingerprint),
  constraint gathering_recording_media_intakes_media_key
    unique (media_asset_id),
  constraint gathering_recording_media_intakes_id_lineage_key
    unique (
      id,
      promotion_request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version
    ),
  constraint gathering_recording_media_intakes_id_media_lineage_key
    unique (
      id,
      promotion_request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version,
      media_asset_id
    ),
  constraint gathering_recording_media_intakes_request_fkey
    foreign key (
      promotion_request_id,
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
  constraint gathering_recording_media_intakes_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict
    deferrable initially deferred,
  constraint gathering_recording_media_intakes_version_check
    check (
      promotion_ready_version >= 1
      and authority_version >= 1
      and attempts >= 0
      and max_attempts between 1 and 10
      and attempts <= max_attempts
    ),
  constraint gathering_recording_media_intakes_fingerprint_check
    check (request_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_media_intakes_state_check
    check (intake_state in (
      'intake_requested',
      'intake_rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_media_intakes_result_check
    check (intake_result in (
      'pending',
      'accepted',
      'rejected',
      'reconciliation_required'
    )),
  constraint gathering_recording_media_intakes_result_shape_check
    check (
      (
        intake_result = 'pending'
        and intake_state = 'intake_requested'
        and media_asset_id is null
        and decided_at is null
        and not unresolved_conflict
      )
      or (
        intake_result = 'accepted'
        and intake_state = 'intake_requested'
        and media_asset_id is not null
        and decided_at is not null
        and not unresolved_conflict
      )
      or (
        intake_result = 'rejected'
        and intake_state = 'intake_rejected'
        and media_asset_id is null
        and decided_at is not null
        and not unresolved_conflict
      )
      or (
        intake_result = 'reconciliation_required'
        and intake_state = 'reconciliation_required'
        and decided_at is not null
        and unresolved_conflict
      )
    ),
  constraint gathering_recording_media_intakes_claim_check
    check (
      (
        claim_token is not null
        and claimed_at is not null
        and intake_result = 'pending'
      )
      or (claim_token is null and claimed_at is null)
    ),
  constraint gathering_recording_media_intakes_retry_check
    check (intake_result = 'pending' or next_attempt_at is null),
  constraint gathering_recording_media_intakes_reason_check
    check (last_reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_media_source_registrations (
  id uuid not null default gen_random_uuid(),
  intake_id uuid not null,
  promotion_request_id uuid not null,
  media_asset_id uuid not null,
  artifact_id uuid not null,
  gathering_id uuid not null,
  recording_id uuid not null,
  completed_recording_version bigint not null,
  promotion_ready_version bigint not null,
  request_fingerprint text not null,
  output_descriptor_id uuid not null,
  artifact_validation_evidence_id uuid not null,
  artifact_validation_evidence_outcome text not null default 'accepted',
  descriptor_resolution_version integer not null,
  descriptor_resolution_policy_version text not null,
  source_identity_fingerprint text not null,
  source_version_fingerprint text not null,
  source_container_name text not null,
  source_capability_result text not null,
  accepted_source_sha256_digest text not null,
  accepted_source_byte_count bigint not null,
  accepted_source_duration_ms bigint not null,
  source_policy_version text not null,
  processing_policy_version text not null
    default 'recording_media_operational_policy_v1',
  source_registration_fingerprint text not null,
  registered_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_source_regs_pkey primary key (id),
  constraint gathering_recording_media_source_regs_intake_key unique (intake_id),
  constraint gathering_recording_media_source_regs_media_key unique (media_asset_id),
  constraint gathering_recording_media_source_regs_artifact_key unique (artifact_id),
  constraint gathering_recording_media_source_regs_fingerprint_key
    unique (source_registration_fingerprint),
  constraint gathering_recording_media_source_regs_id_media_key
    unique (id, media_asset_id),
  constraint gathering_recording_media_source_regs_intake_fkey
    foreign key (
      intake_id,
      promotion_request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version,
      media_asset_id
    ) references app.gathering_recording_media_intakes (
      id,
      promotion_request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version,
      media_asset_id
    ) on delete restrict,
  constraint gathering_recording_media_source_regs_request_fkey
    foreign key (
      promotion_request_id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version,
      output_descriptor_id,
      artifact_validation_evidence_id,
      artifact_validation_evidence_outcome,
      request_fingerprint
    ) references app.gathering_recording_artifact_media_promotion_requests (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      promotion_ready_version,
      output_descriptor_id,
      validation_evidence_id,
      validation_evidence_outcome,
      request_fingerprint
    ) on delete restrict,
  constraint gathering_recording_media_source_regs_artifact_fkey
    foreign key (
      artifact_id,
      gathering_id,
      recording_id,
      completed_recording_version,
      promotion_ready_version,
      output_descriptor_id,
      artifact_validation_evidence_id
    ) references app.gathering_recording_artifacts (
      id,
      gathering_id,
      recording_id,
      completed_recording_version,
      promotion_ready_version,
      output_descriptor_id,
      accepted_validation_evidence_id
    )
    on delete restrict,
  constraint gathering_recording_media_source_regs_descriptor_fkey
    foreign key (
      output_descriptor_id,
      recording_id,
      gathering_id,
      descriptor_resolution_version,
      descriptor_resolution_policy_version
    ) references app.recording_output_descriptors (
      id,
      recording_id,
      gathering_id,
      resolution_version,
      resolution_policy_version
    )
    on delete restrict,
  constraint gathering_recording_media_source_regs_validation_fkey
    foreign key (
      artifact_validation_evidence_id,
      artifact_id,
      gathering_id,
      recording_id,
      artifact_validation_evidence_outcome,
      source_identity_fingerprint,
      source_version_fingerprint,
      source_container_name,
      source_capability_result,
      accepted_source_sha256_digest,
      accepted_source_byte_count,
      accepted_source_duration_ms
    ) references app.gathering_recording_artifact_validation_evidence (
      id,
      artifact_id,
      gathering_id,
      recording_id,
      validation_outcome,
      source_identity_fingerprint,
      source_version_fingerprint,
      container_name,
      capability_result,
      sha256_digest,
      byte_count,
      duration_ms
    ) on delete restrict,
  constraint gathering_recording_media_source_regs_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,
  constraint gathering_recording_media_source_regs_version_check
    check (
      completed_recording_version >= 1
      and promotion_ready_version >= 1
      and descriptor_resolution_version >= 1
    ),
  constraint gathering_recording_media_source_regs_resolution_policy_check
    check (btrim(descriptor_resolution_policy_version) <> ''),
  constraint gathering_recording_media_source_regs_container_check
    check (
      source_container_name ~ '^[a-z0-9][a-z0-9_.+-]{0,31}$'
      and source_capability_result in ('supported_direct', 'supported_transcode')
    ),
  constraint gathering_recording_media_source_regs_accepted_integrity_check
    check (
      accepted_source_sha256_digest ~ '^[0-9a-f]{64}$'
      and accepted_source_byte_count > 0
      and accepted_source_duration_ms > 0
    ),
  constraint gathering_recording_media_source_regs_source_policy_check
    check (source_policy_version = 'recording_artifact_operational_policy_v1'),
  constraint gathering_recording_media_source_regs_validation_outcome_check
    check (artifact_validation_evidence_outcome = 'accepted'),
  constraint gathering_recording_media_source_regs_media_policy_check
    check (processing_policy_version = 'recording_media_operational_policy_v1'),
  constraint gathering_recording_media_source_regs_fingerprints_check
    check (
      source_identity_fingerprint ~ '^[0-9a-f]{64}$'
      and source_version_fingerprint ~ '^[0-9a-f]{64}$'
      and request_fingerprint ~ '^[0-9a-f]{64}$'
      and source_registration_fingerprint ~ '^[0-9a-f]{64}$'
    )
);

create table if not exists app.gathering_recording_media_processing_attempts (
  id uuid not null default gen_random_uuid(),
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  attempt_number integer not null,
  output_version integer not null,
  output_family_id uuid not null default gen_random_uuid(),
  attempt_state text not null default 'pending',
  execution_kind text not null default 'undetermined',
  authority_version bigint not null default 1,
  claim_token uuid,
  max_attempts integer not null default 3,
  next_attempt_at timestamptz,
  claimed_at timestamptz,
  completed_at timestamptz,
  output_family_fingerprint text,
  last_reason_code text not null default 'media_processing_scheduled',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_media_processing_attempts_pkey primary key (id),
  constraint gathering_recording_media_processing_attempts_sequence_key
    unique (media_asset_id, attempt_number),
  constraint gathering_recording_media_processing_attempts_output_key
    unique (media_asset_id, output_version),
  constraint gathering_recording_media_processing_attempts_family_key
    unique (output_family_id),
  constraint gathering_recording_media_processing_attempts_id_source_key
    unique (id, media_asset_id, source_registration_id),
  constraint gathering_recording_media_processing_attempts_id_lineage_key
    unique (
      id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ),
  constraint gathering_recording_media_processing_attempts_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,
  constraint gathering_recording_media_processing_attempts_source_fkey
    foreign key (source_registration_id, media_asset_id)
    references app.gathering_recording_media_source_registrations (id, media_asset_id)
    on delete restrict,
  constraint gathering_recording_media_processing_attempts_numbers_check
    check (
      attempt_number >= 1
      and output_version >= 1
      and max_attempts between 1 and 10
      and attempt_number <= max_attempts
      and authority_version >= 1
    ),
  constraint gathering_recording_media_processing_attempts_state_check
    check (attempt_state in (
      'pending',
      'claimed',
      'succeeded',
      'failed',
      'reconciliation_required',
      'cancelled'
    )),
  constraint gathering_recording_media_processing_attempts_kind_check
    check (execution_kind in ('undetermined', 'copy_remux', 'encode_transcode')),
  constraint gathering_recording_media_processing_attempts_claim_check
    check (
      (
        attempt_state = 'claimed'
        and claim_token is not null
        and claimed_at is not null
        and completed_at is null
      )
      or (
        attempt_state <> 'claimed'
        and claim_token is null
        and claimed_at is null
      )
    ),
  constraint gathering_recording_media_processing_attempts_completion_check
    check (
      (attempt_state = 'succeeded'
        and completed_at is not null
        and execution_kind in ('copy_remux', 'encode_transcode')
        and output_family_fingerprint ~ '^[0-9a-f]{64}$')
      or (attempt_state in ('failed', 'cancelled')
        and completed_at is not null
        and output_family_fingerprint is null)
      or (attempt_state not in ('succeeded', 'failed', 'cancelled')
        and completed_at is null
        and output_family_fingerprint is null)
    ),
  constraint gathering_recording_media_processing_attempts_retry_check
    check (attempt_state = 'pending' or next_attempt_at is null),
  constraint gathering_recording_media_processing_attempts_reason_check
    check (last_reason_code ~ '^[a-z0-9_.:-]+$')
);

create unique index if not exists gathering_recording_media_one_open_attempt_idx
  on app.gathering_recording_media_processing_attempts (media_asset_id)
  where attempt_state in ('pending', 'claimed', 'reconciliation_required');

create index if not exists gathering_recording_media_attempt_claim_idx
  on app.gathering_recording_media_processing_attempts
    (attempt_state, next_attempt_at, created_at, id);

create table if not exists app.gathering_recording_media_postprocessing_obligations (
  id uuid not null default gen_random_uuid(),
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  processing_attempt_id uuid not null,
  output_version integer not null,
  output_family_id uuid not null,
  work_stage text not null default 'validation',
  work_state text not null default 'pending',
  authority_version bigint not null default 1,
  claim_token uuid,
  claimed_at timestamptz,
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  next_attempt_at timestamptz,
  validation_evidence_id uuid,
  validation_evidence_outcome text,
  delivery_evidence_id uuid,
  delivery_evidence_outcome text,
  last_evidence_fingerprint text,
  last_reason_code text not null default 'media_validation_pending',
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_media_postprocessing_pkey primary key (id),
  constraint gathering_recording_media_postprocessing_attempt_key
    unique (processing_attempt_id),
  constraint gathering_recording_media_postprocessing_family_key
    unique (media_asset_id, output_family_id),
  constraint gathering_recording_media_postprocessing_id_lineage_key
    unique (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id
    ),
  constraint gathering_recording_media_postprocessing_attempt_fkey
    foreign key (
      processing_attempt_id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) references app.gathering_recording_media_processing_attempts (
      id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) on delete restrict,
  constraint gathering_recording_media_postprocessing_stage_check
    check (work_stage in ('validation', 'delivery')),
  constraint gathering_recording_media_postprocessing_state_check
    check (work_state in (
      'pending', 'claimed', 'succeeded', 'failed', 'reconciliation_required'
    )),
  constraint gathering_recording_media_postprocessing_version_check
    check (
      authority_version >= 1
      and attempts >= 0
      and max_attempts between 1 and 20
      and attempts <= max_attempts
    ),
  constraint gathering_recording_media_postprocessing_claim_check
    check (
      (
        work_state = 'claimed'
        and claim_token is not null
        and claimed_at is not null
        and completed_at is null
      )
      or (
        work_state <> 'claimed'
        and claim_token is null
        and claimed_at is null
      )
    ),
  constraint gathering_recording_media_postprocessing_evidence_shape_check
    check (
      (
        work_stage = 'validation'
        and validation_evidence_id is null
        and validation_evidence_outcome is null
        and delivery_evidence_id is null
        and delivery_evidence_outcome is null
        and work_state <> 'succeeded'
      )
      or (
        work_stage = 'delivery'
        and validation_evidence_id is not null
        and validation_evidence_outcome = 'accepted'
        and (
          (
            work_state not in ('succeeded', 'failed')
            and delivery_evidence_id is null
            and delivery_evidence_outcome is null
            and completed_at is null
          )
          or (
            work_state = 'failed'
            and delivery_evidence_id is null
            and delivery_evidence_outcome is null
            and completed_at is not null
          )
          or (
            work_state = 'succeeded'
            and delivery_evidence_id is not null
            and delivery_evidence_outcome = 'accepted'
            and completed_at is not null
          )
        )
      )
    ),
  constraint gathering_recording_media_postprocessing_completion_check
    check (
      (work_state in ('succeeded', 'failed') and completed_at is not null)
      or (work_state not in ('succeeded', 'failed') and completed_at is null)
    ),
  constraint gathering_recording_media_postprocessing_retry_check
    check (work_state = 'pending' or next_attempt_at is null),
  constraint gathering_recording_media_postprocessing_fingerprint_check
    check (
      last_evidence_fingerprint is null
      or last_evidence_fingerprint ~ '^[0-9a-f]{64}$'
    ),
  constraint gathering_recording_media_postprocessing_reason_check
    check (last_reason_code ~ '^[a-z0-9_.:-]+$')
);

create index if not exists gathering_recording_media_postprocessing_claim_idx
  on app.gathering_recording_media_postprocessing_obligations
    (work_state, work_stage, next_attempt_at, created_at, id);

create table if not exists app.gathering_recording_media_ingest_evidence (
  id uuid not null default gen_random_uuid(),
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  processing_attempt_id uuid not null,
  evidence_sequence integer not null,
  policy_version text not null default 'recording_media_operational_policy_v1',
  storage_locator text not null,
  storage_version text not null,
  sha256_digest text not null,
  byte_count bigint not null,
  stability_result text not null,
  integrity_result text not null,
  ingest_outcome text not null,
  evidence_fingerprint text not null,
  reason_code text not null,
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_ingest_evidence_pkey primary key (id),
  constraint gathering_recording_media_ingest_sequence_key
    unique (processing_attempt_id, evidence_sequence),
  constraint gathering_recording_media_ingest_fingerprint_key
    unique (media_asset_id, evidence_fingerprint),
  constraint gathering_recording_media_ingest_id_lineage_key
    unique (id, media_asset_id, source_registration_id, processing_attempt_id),
  constraint gathering_recording_media_ingest_attempt_fkey
    foreign key (processing_attempt_id, media_asset_id, source_registration_id)
    references app.gathering_recording_media_processing_attempts
      (id, media_asset_id, source_registration_id)
    on delete restrict,
  constraint gathering_recording_media_ingest_sequence_check
    check (evidence_sequence >= 1),
  constraint gathering_recording_media_ingest_policy_check
    check (policy_version = 'recording_media_operational_policy_v1'),
  constraint gathering_recording_media_ingest_storage_check
    check (
      btrim(storage_locator) <> ''
      and storage_locator !~* '^https?://'
      and btrim(storage_version) <> ''
      and length(storage_version) <= 256
    ),
  constraint gathering_recording_media_ingest_integrity_check
    check (sha256_digest ~ '^[0-9a-f]{64}$' and byte_count > 0),
  constraint gathering_recording_media_ingest_result_check
    check (
      stability_result in ('accepted', 'rejected', 'reconciliation_required')
      and integrity_result in ('accepted', 'rejected', 'reconciliation_required')
      and ingest_outcome in ('accepted', 'rejected', 'reconciliation_required')
    ),
  constraint gathering_recording_media_ingest_accepted_check
    check (
      ingest_outcome <> 'accepted'
      or (stability_result = 'accepted' and integrity_result = 'accepted')
    ),
  constraint gathering_recording_media_ingest_fingerprint_check
    check (evidence_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_media_ingest_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$')
);

create table if not exists app.gathering_recording_media_hls_output_members (
  id uuid not null default gen_random_uuid(),
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  processing_attempt_id uuid not null,
  output_version integer not null,
  output_family_id uuid not null,
  member_kind text not null,
  member_ordinal integer not null,
  logical_uri text not null,
  storage_locator text not null,
  storage_version text not null,
  content_type text not null,
  sha256_digest text not null,
  byte_count bigint not null,
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_hls_members_pkey primary key (id),
  constraint gathering_recording_media_hls_members_logical_uri_key
    unique (output_family_id, logical_uri),
  constraint gathering_recording_media_hls_members_storage_key
    unique (output_family_id, storage_locator, storage_version),
  constraint gathering_recording_media_hls_members_ordinal_key
    unique (processing_attempt_id, member_kind, member_ordinal),
  constraint gathering_recording_media_hls_members_attempt_fkey
    foreign key (
      processing_attempt_id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) references app.gathering_recording_media_processing_attempts (
      id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) on delete restrict,
  constraint gathering_recording_media_hls_members_kind_check
    check (member_kind in ('entry_manifest', 'media_playlist', 'segment')),
  constraint gathering_recording_media_hls_members_ordinal_check
    check (member_ordinal >= 0),
  constraint gathering_recording_media_hls_members_logical_uri_check
    check (
      btrim(logical_uri) <> ''
      and logical_uri !~* '^https?://'
      and logical_uri !~ '^/'
      and logical_uri !~ '[\\\\?#%]'
      and logical_uri !~ '(^|/)\.\.?(/|$)'
    ),
  constraint gathering_recording_media_hls_members_storage_check
    check (
      btrim(storage_locator) <> ''
      and storage_locator !~* '^https?://'
      and btrim(storage_version) <> ''
      and length(storage_version) <= 256
    ),
  constraint gathering_recording_media_hls_members_content_type_check
    check (
      (member_kind in ('entry_manifest', 'media_playlist')
        and content_type = 'application/vnd.apple.mpegurl')
      or (member_kind = 'segment' and content_type = 'video/mp2t')
    ),
  constraint gathering_recording_media_hls_members_integrity_check
    check (sha256_digest ~ '^[0-9a-f]{64}$' and byte_count > 0),
  constraint gathering_recording_media_hls_members_entry_shape_check
    check (
      member_kind <> 'entry_manifest'
      or (
        member_ordinal = 0
        and logical_uri = 'index.m3u8'
      )
    )
);

create unique index if not exists gathering_recording_media_one_entry_manifest_idx
  on app.gathering_recording_media_hls_output_members
    (processing_attempt_id, output_version)
  where member_kind = 'entry_manifest';

create table if not exists app.gathering_recording_media_validation_evidence (
  id uuid not null default gen_random_uuid(),
  postprocessing_obligation_id uuid not null,
  work_claim_token uuid not null,
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  processing_attempt_id uuid not null,
  output_version integer not null,
  output_family_id uuid not null,
  evidence_sequence integer not null,
  policy_version text not null default 'recording_media_operational_policy_v1',
  profile_version text not null,
  toolchain_version text not null,
  output_family_result text not null,
  manifest_coherence_result text not null,
  member_integrity_result text not null,
  exact_profile_result text not null,
  timeline_result text not null,
  terminal_decode_result text not null,
  playback_representation_result text not null,
  entry_manifest_count integer not null,
  playlist_count integer not null,
  segment_count integer not null,
  verified_member_count integer not null,
  validation_outcome text not null,
  evidence_fingerprint text not null,
  reason_code text not null,
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_validation_evidence_pkey primary key (id),
  constraint gathering_recording_media_validation_sequence_key
    unique (processing_attempt_id, evidence_sequence),
  constraint gathering_recording_media_validation_fingerprint_key
    unique (media_asset_id, evidence_fingerprint),
  constraint gathering_recording_media_validation_id_lineage_key
    unique (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id,
      validation_outcome
    ),
  constraint gathering_recording_media_validation_attempt_fkey
    foreign key (
      processing_attempt_id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) references app.gathering_recording_media_processing_attempts (
      id,
      media_asset_id,
      source_registration_id,
      output_version,
      output_family_id
    ) on delete restrict,
  constraint gathering_recording_media_validation_obligation_fkey
    foreign key (
      postprocessing_obligation_id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id
    ) references app.gathering_recording_media_postprocessing_obligations (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id
    ) on delete restrict,
  constraint gathering_recording_media_validation_sequence_check
    check (evidence_sequence >= 1),
  constraint gathering_recording_media_validation_policy_check
    check (policy_version = 'recording_media_operational_policy_v1'),
  constraint gathering_recording_media_validation_versions_check
    check (
      profile_version = 'recording_replay_hls_v1'
      and btrim(toolchain_version) <> ''
    ),
  constraint gathering_recording_media_validation_result_check
    check (
      output_family_result in ('accepted', 'rejected', 'reconciliation_required')
      and manifest_coherence_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and member_integrity_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and exact_profile_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and timeline_result in ('accepted', 'rejected', 'reconciliation_required')
      and terminal_decode_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and playback_representation_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and validation_outcome in (
        'accepted', 'rejected', 'reconciliation_required'
      )
    ),
  constraint gathering_recording_media_validation_counts_check
    check (
      entry_manifest_count >= 0
      and playlist_count >= 0
      and segment_count >= 0
      and verified_member_count >= 0
    ),
  constraint gathering_recording_media_validation_accepted_check
    check (
      validation_outcome <> 'accepted'
      or (
        output_family_result = 'accepted'
        and manifest_coherence_result = 'accepted'
        and member_integrity_result = 'accepted'
        and exact_profile_result = 'accepted'
        and timeline_result = 'accepted'
        and terminal_decode_result = 'accepted'
        and playback_representation_result = 'accepted'
        and entry_manifest_count = 1
        and playlist_count >= 1
        and segment_count >= 1
        and verified_member_count = (playlist_count + segment_count)
      )
    ),
  constraint gathering_recording_media_validation_fingerprint_check
    check (evidence_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_media_validation_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$')
);

create unique index if not exists gathering_recording_media_one_accepted_validation_idx
  on app.gathering_recording_media_validation_evidence (
    processing_attempt_id,
    output_family_id
  )
  where validation_outcome = 'accepted';

create table if not exists app.gathering_recording_media_delivery_evidence (
  id uuid not null default gen_random_uuid(),
  postprocessing_obligation_id uuid not null,
  work_claim_token uuid not null,
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  processing_attempt_id uuid not null,
  output_version integer not null,
  output_family_id uuid not null,
  validation_evidence_id uuid not null,
  validation_evidence_outcome text not null default 'accepted',
  evidence_sequence integer not null,
  policy_version text not null default 'recording_media_operational_policy_v1',
  authorization_result text not null,
  family_membership_result text not null,
  storage_resolution_result text not null,
  byte_integrity_result text not null,
  storage_coordinates_hidden_result text not null,
  fail_closed_result text not null,
  segment_delivery_traversal_result text not null,
  download_readiness_applicability text not null default 'not_required',
  range_readiness_applicability text not null default 'not_required',
  resolver_result text not null,
  gateway_result text not null,
  manifest_delivery_result text not null,
  segment_traversal_result text not null,
  delivered_byte_integrity_result text not null,
  storage_coordinate_hidden_result text not null,
  source_fallback_absent_result text not null,
  download_applicability text not null default 'not_required',
  range_applicability text not null default 'not_required',
  delivery_outcome text not null,
  evidence_fingerprint text not null,
  reason_code text not null,
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_delivery_evidence_pkey primary key (id),
  constraint gathering_recording_media_delivery_sequence_key
    unique (processing_attempt_id, evidence_sequence),
  constraint gathering_recording_media_delivery_fingerprint_key
    unique (media_asset_id, evidence_fingerprint),
  constraint gathering_recording_media_delivery_id_lineage_key
    unique (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id,
      delivery_outcome
    ),
  constraint gathering_recording_media_delivery_validation_fkey
    foreign key (
      validation_evidence_id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id,
      validation_evidence_outcome
    ) references app.gathering_recording_media_validation_evidence (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id,
      validation_outcome
    ) on delete restrict,
  constraint gathering_recording_media_delivery_obligation_fkey
    foreign key (
      postprocessing_obligation_id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id
    ) references app.gathering_recording_media_postprocessing_obligations (
      id,
      media_asset_id,
      source_registration_id,
      processing_attempt_id,
      output_version,
      output_family_id
    ) on delete restrict,
  constraint gathering_recording_media_delivery_sequence_check
    check (evidence_sequence >= 1),
  constraint gathering_recording_media_delivery_policy_check
    check (policy_version = 'recording_media_operational_policy_v1'),
  constraint gathering_recording_media_delivery_validation_outcome_check
    check (validation_evidence_outcome = 'accepted'),
  constraint gathering_recording_media_delivery_result_check
    check (
      resolver_result in ('accepted', 'rejected', 'reconciliation_required')
      and gateway_result in ('accepted', 'rejected', 'reconciliation_required')
      and authorization_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and family_membership_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and storage_resolution_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and byte_integrity_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and storage_coordinates_hidden_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and fail_closed_result in ('enforced', 'not_enforced')
      and manifest_delivery_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and segment_traversal_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and segment_delivery_traversal_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and delivered_byte_integrity_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and storage_coordinate_hidden_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and source_fallback_absent_result in (
        'accepted', 'rejected', 'reconciliation_required'
      )
      and delivery_outcome in ('accepted', 'rejected', 'reconciliation_required')
    ),
  constraint gathering_recording_media_delivery_applicability_check
    check (
      download_applicability = 'not_required'
      and range_applicability = 'not_required'
      and download_readiness_applicability = 'not_required'
      and range_readiness_applicability = 'not_required'
    ),
  constraint gathering_recording_media_delivery_accepted_check
    check (
      delivery_outcome <> 'accepted'
      or (
        resolver_result = 'accepted'
        and gateway_result = 'accepted'
        and authorization_result = 'accepted'
        and family_membership_result = 'accepted'
        and storage_resolution_result = 'accepted'
        and byte_integrity_result = 'accepted'
        and storage_coordinates_hidden_result = 'accepted'
        and fail_closed_result = 'enforced'
        and manifest_delivery_result = 'accepted'
        and segment_traversal_result = 'accepted'
        and segment_delivery_traversal_result = 'accepted'
        and delivered_byte_integrity_result = 'accepted'
        and storage_coordinate_hidden_result = 'accepted'
        and source_fallback_absent_result = 'accepted'
      )
    ),
  constraint gathering_recording_media_delivery_fingerprint_check
    check (evidence_fingerprint ~ '^[0-9a-f]{64}$'),
  constraint gathering_recording_media_delivery_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$')
);

alter table app.gathering_recording_media_postprocessing_obligations
  add constraint gathering_recording_media_postprocessing_validation_fkey
  foreign key (
    validation_evidence_id,
    media_asset_id,
    source_registration_id,
    processing_attempt_id,
    output_version,
    output_family_id,
    validation_evidence_outcome
  ) references app.gathering_recording_media_validation_evidence (
    id,
    media_asset_id,
    source_registration_id,
    processing_attempt_id,
    output_version,
    output_family_id,
    validation_outcome
  ) on delete restrict;

alter table app.gathering_recording_media_postprocessing_obligations
  add constraint gathering_recording_media_postprocessing_delivery_fkey
  foreign key (
    delivery_evidence_id,
    media_asset_id,
    source_registration_id,
    processing_attempt_id,
    output_version,
    output_family_id,
    delivery_evidence_outcome
  ) references app.gathering_recording_media_delivery_evidence (
    id,
    media_asset_id,
    source_registration_id,
    processing_attempt_id,
    output_version,
    output_family_id,
    delivery_outcome
  ) on delete restrict;

create unique index if not exists gathering_recording_media_one_accepted_delivery_idx
  on app.gathering_recording_media_delivery_evidence (
    processing_attempt_id,
    output_family_id
  )
  where delivery_outcome = 'accepted';

create table if not exists app.gathering_recording_media_cleanup_obligations (
  id uuid not null default gen_random_uuid(),
  media_asset_id uuid not null,
  source_registration_id uuid not null,
  cleanup_state text not null default 'pending',
  authority_version bigint not null default 1,
  claim_token uuid,
  claimed_at timestamptz,
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  next_attempt_at timestamptz,
  completed_at timestamptz,
  last_evidence_fingerprint text,
  last_reason_code text not null default 'media_cleanup_pending',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint gathering_recording_media_cleanup_pkey primary key (id),
  constraint gathering_recording_media_cleanup_media_key unique (media_asset_id),
  constraint gathering_recording_media_cleanup_id_media_key
    unique (id, media_asset_id),
  constraint gathering_recording_media_cleanup_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,
  constraint gathering_recording_media_cleanup_source_fkey
    foreign key (source_registration_id, media_asset_id)
    references app.gathering_recording_media_source_registrations (id, media_asset_id)
    on delete restrict,
  constraint gathering_recording_media_cleanup_state_check
    check (cleanup_state in (
      'pending', 'claimed', 'succeeded', 'reconciliation_required'
    )),
  constraint gathering_recording_media_cleanup_version_check
    check (
      authority_version >= 1
      and attempts >= 0
      and max_attempts between 1 and 20
      and attempts <= max_attempts
    ),
  constraint gathering_recording_media_cleanup_claim_check
    check (
      (
        cleanup_state = 'claimed'
        and claim_token is not null
        and claimed_at is not null
        and completed_at is null
      )
      or (
        cleanup_state <> 'claimed'
        and claim_token is null
        and claimed_at is null
      )
    ),
  constraint gathering_recording_media_cleanup_completion_check
    check (
      (cleanup_state = 'succeeded' and completed_at is not null)
      or (cleanup_state <> 'succeeded' and completed_at is null)
    ),
  constraint gathering_recording_media_cleanup_retry_check
    check (cleanup_state = 'pending' or next_attempt_at is null),
  constraint gathering_recording_media_cleanup_reason_check
    check (last_reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_media_cleanup_evidence_check
    check (
      last_evidence_fingerprint is null
      or last_evidence_fingerprint ~ '^[0-9a-f]{64}$'
    )
);

create index if not exists gathering_recording_media_cleanup_claim_idx
  on app.gathering_recording_media_cleanup_obligations
    (cleanup_state, next_attempt_at, created_at, id);

create or replace function app.gathering_recording_media_safe_jsonb(payload jsonb)
returns boolean
language plpgsql
immutable
strict
parallel safe
set search_path = pg_catalog, app
as $$
declare
  item record;
  normalized_key text;
begin
  if pg_catalog.jsonb_typeof(payload) = 'object' then
    for item in
      select entry.object_key, entry.child_value
      from pg_catalog.jsonb_each(payload)
        as entry(object_key, child_value)
    loop
      normalized_key := pg_catalog.lower(item.object_key);
      if normalized_key ~ '(^|_)(raw_payload|manifest|playlist|segment|member_name|signed_url|url|storage|object|locator|coordinate|checksum|sha256|digest|codec|content|bytes?|probe_output|provider|source_descriptor|token|range|subject_id)($|_)'
      then
        return false;
      end if;
      if not app.gathering_recording_media_safe_jsonb(item.child_value) then
        return false;
      end if;
    end loop;
  elsif pg_catalog.jsonb_typeof(payload) = 'array' then
    for item in
      select child_value
      from pg_catalog.jsonb_array_elements(payload) as child(child_value)
    loop
      if not app.gathering_recording_media_safe_jsonb(item.child_value) then
        return false;
      end if;
    end loop;
  end if;
  return true;
end;
$$;

create table if not exists app.gathering_recording_media_decisions (
  id uuid not null default gen_random_uuid(),
  intake_id uuid not null,
  media_asset_id uuid,
  decision_sequence integer not null,
  decision_scope text not null,
  decision_stage text not null,
  decision_outcome text not null,
  observed_authority_version bigint not null,
  resulting_authority_version bigint,
  previous_lifecycle_state text,
  resulting_lifecycle_state text,
  processing_attempt_id uuid,
  validation_evidence_id uuid,
  delivery_evidence_id uuid,
  request_fingerprint text not null,
  authority_evidence_fingerprint text not null,
  reason_code text not null,
  safe_metadata jsonb not null default '{}'::jsonb,
  decided_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_decisions_pkey primary key (id),
  constraint gathering_recording_media_decisions_sequence_key
    unique (intake_id, decision_sequence),
  constraint gathering_recording_media_decisions_intake_fkey
    foreign key (intake_id)
    references app.gathering_recording_media_intakes (id)
    on delete restrict,
  constraint gathering_recording_media_decisions_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,
  constraint gathering_recording_media_decisions_attempt_fkey
    foreign key (processing_attempt_id)
    references app.gathering_recording_media_processing_attempts (id)
    on delete restrict,
  constraint gathering_recording_media_decisions_validation_fkey
    foreign key (validation_evidence_id)
    references app.gathering_recording_media_validation_evidence (id)
    on delete restrict,
  constraint gathering_recording_media_decisions_delivery_fkey
    foreign key (delivery_evidence_id)
    references app.gathering_recording_media_delivery_evidence (id)
    on delete restrict,
  constraint gathering_recording_media_decisions_sequence_check
    check (decision_sequence >= 1),
  constraint gathering_recording_media_decisions_scope_check
    check (decision_scope in ('intake', 'media')),
  constraint gathering_recording_media_decisions_stage_check
    check (decision_stage in (
      'intake',
      'ingest',
      'processing',
      'validation',
      'delivery',
      'readiness',
      'retry',
      'reconciliation',
      'deletion'
    )),
  constraint gathering_recording_media_decisions_outcome_check
    check (decision_outcome in (
      'accepted',
      'rejected',
      'failed',
      'retry_scheduled',
      'reconciliation_required',
      'ready',
      'deleted'
    )),
  constraint gathering_recording_media_decisions_version_check
    check (
      observed_authority_version >= 1
      and (
        resulting_authority_version is null
        or resulting_authority_version = observed_authority_version + 1
      )
    ),
  constraint gathering_recording_media_decisions_state_check
    check (
      (previous_lifecycle_state is null or previous_lifecycle_state in (
        'intake_requested', 'intake_rejected', 'ingesting', 'processing',
        'validating', 'ready', 'failed', 'reconciliation_required', 'deleted'
      ))
      and (resulting_lifecycle_state is null or resulting_lifecycle_state in (
        'intake_requested', 'intake_rejected', 'ingesting', 'processing',
        'validating', 'ready', 'failed', 'reconciliation_required', 'deleted'
      ))
    ),
  constraint gathering_recording_media_decisions_fingerprints_check
    check (
      request_fingerprint ~ '^[0-9a-f]{64}$'
      and authority_evidence_fingerprint ~ '^[0-9a-f]{64}$'
    ),
  constraint gathering_recording_media_decisions_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_media_decisions_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and app.gathering_recording_media_safe_jsonb(safe_metadata)
    )
);

create table if not exists app.gathering_recording_media_events (
  id uuid not null default gen_random_uuid(),
  intake_id uuid not null,
  media_asset_id uuid,
  processing_attempt_id uuid,
  event_sequence integer not null,
  event_type text not null,
  reason_code text not null,
  safe_metadata jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint gathering_recording_media_events_pkey primary key (id),
  constraint gathering_recording_media_events_sequence_key
    unique (intake_id, event_sequence),
  constraint gathering_recording_media_events_intake_fkey
    foreign key (intake_id)
    references app.gathering_recording_media_intakes (id)
    on delete restrict,
  constraint gathering_recording_media_events_media_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,
  constraint gathering_recording_media_events_attempt_fkey
    foreign key (processing_attempt_id)
    references app.gathering_recording_media_processing_attempts (id)
    on delete restrict,
  constraint gathering_recording_media_events_sequence_check
    check (event_sequence >= 1),
  constraint gathering_recording_media_events_type_check
    check (event_type in (
      'intake_received',
      'intake_replayed',
      'intake_rejected',
      'intake_conflict',
      'intake_accepted',
      'attempt_scheduled',
      'attempt_claimed',
      'ingest_completed',
      'attempt_succeeded',
      'attempt_failed',
      'retry_scheduled',
      'validation_recorded',
      'delivery_recorded',
      'media_ready',
      'reconciliation_required',
      'reconciliation_resolved',
      'media_deleted',
      'stale_claim_recovered'
    )),
  constraint gathering_recording_media_events_reason_check
    check (reason_code ~ '^[a-z0-9_.:-]+$'),
  constraint gathering_recording_media_events_metadata_check
    check (
      jsonb_typeof(safe_metadata) = 'object'
      and app.gathering_recording_media_safe_jsonb(safe_metadata)
    )
);

create or replace function app.guard_gathering_recording_media_intake_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.promotion_request_id is distinct from new.promotion_request_id
     or old.artifact_id is distinct from new.artifact_id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.promotion_ready_version is distinct from new.promotion_ready_version
     or old.request_fingerprint is distinct from new.request_fingerprint
     or old.received_at is distinct from new.received_at
     or old.created_at is distinct from new.created_at
  then
    raise exception 'Media intake identity, request correlation, and lineage are immutable';
  end if;

  if old.intake_result in ('accepted', 'rejected') then
    raise exception 'terminal Media intake result is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Media intake authority version must increase by exactly one';
  end if;

  if not (
    (old.intake_result = 'pending' and new.intake_result = 'pending')
    or
    (old.intake_result = 'pending' and new.intake_result in (
      'accepted', 'rejected', 'reconciliation_required'
    ))
    or (old.intake_result = 'reconciliation_required' and new.intake_result in (
      'pending', 'accepted', 'rejected'
    ))
  ) then
    raise exception 'illegal Media intake result transition: % -> %',
      old.intake_result, new.intake_result;
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_media_intakes_guard_update
before update on app.gathering_recording_media_intakes
for each row execute function app.guard_gathering_recording_media_intake_update();

create or replace function app.guard_gathering_recording_media_attempt_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.media_asset_id is distinct from new.media_asset_id
     or old.source_registration_id is distinct from new.source_registration_id
     or old.attempt_number is distinct from new.attempt_number
     or old.output_version is distinct from new.output_version
     or old.output_family_id is distinct from new.output_family_id
     or old.max_attempts is distinct from new.max_attempts
     or old.created_at is distinct from new.created_at
  then
    raise exception 'Media processing attempt identity and lineage are immutable';
  end if;

  if old.execution_kind is distinct from new.execution_kind and not (
    old.execution_kind = 'undetermined'
    and new.execution_kind in ('copy_remux', 'encode_transcode')
    and old.attempt_state = 'claimed'
    and new.attempt_state = 'claimed'
    and old.claim_token = new.claim_token
  ) then
    raise exception 'Media processing execution decision is immutable once accepted';
  end if;

  if old.output_family_fingerprint is not null
     and old.output_family_fingerprint is distinct from new.output_family_fingerprint
  then
    raise exception 'Media processing output family identity is immutable';
  end if;

  if old.attempt_state in ('succeeded', 'failed', 'cancelled') then
    raise exception 'closed Media processing attempt is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Media processing attempt version must increase by exactly one';
  end if;

  if new.attempt_state <> old.attempt_state and not (
    (old.attempt_state = 'pending' and new.attempt_state in (
      'claimed', 'cancelled', 'reconciliation_required'
    ))
    or (old.attempt_state = 'claimed' and new.attempt_state in (
      'succeeded', 'failed', 'reconciliation_required', 'cancelled'
    ))
    or (old.attempt_state = 'reconciliation_required'
      and new.attempt_state in ('failed', 'cancelled'))
  ) then
    raise exception 'illegal Media processing attempt transition: % -> %',
      old.attempt_state, new.attempt_state;
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_media_attempts_guard_update
before update on app.gathering_recording_media_processing_attempts
for each row execute function app.guard_gathering_recording_media_attempt_update();

create or replace function app.guard_gathering_recording_media_postprocessing_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.media_asset_id is distinct from new.media_asset_id
     or old.source_registration_id is distinct from new.source_registration_id
     or old.processing_attempt_id is distinct from new.processing_attempt_id
     or old.output_version is distinct from new.output_version
     or old.output_family_id is distinct from new.output_family_id
     or old.max_attempts is distinct from new.max_attempts
     or old.created_at is distinct from new.created_at
  then
    raise exception 'Media postprocessing obligation identity and lineage are immutable';
  end if;

  if old.validation_evidence_id is not null and (
    old.validation_evidence_id is distinct from new.validation_evidence_id
    or old.validation_evidence_outcome is distinct from
      new.validation_evidence_outcome
  ) then
    raise exception 'accepted Media validation evidence pointer is immutable';
  end if;

  if old.delivery_evidence_id is not null and (
    old.delivery_evidence_id is distinct from new.delivery_evidence_id
    or old.delivery_evidence_outcome is distinct from new.delivery_evidence_outcome
  ) then
    raise exception 'accepted Media delivery evidence pointer is immutable';
  end if;

  if old.work_state in ('succeeded', 'failed') then
    raise exception 'completed Media postprocessing obligation is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Media postprocessing authority version must increase exactly once';
  end if;

  if not (
    (old.work_state = 'pending' and new.work_state = 'claimed'
      and new.work_stage = old.work_stage)
    or (old.work_state = 'claimed' and new.work_state = 'pending' and (
      new.work_stage = old.work_stage
      or (
        old.work_stage = 'validation'
        and new.work_stage = 'delivery'
        and new.validation_evidence_id is not null
        and new.validation_evidence_outcome = 'accepted'
      )
    ))
    or (old.work_state = 'claimed'
      and new.work_state = 'succeeded'
      and old.work_stage = 'delivery'
      and new.work_stage = 'delivery')
    or (old.work_state = 'claimed'
      and new.work_state = 'failed'
      and new.work_stage = old.work_stage)
    or (old.work_state = 'claimed'
      and new.work_state = 'reconciliation_required'
      and new.work_stage = old.work_stage)
    or (old.work_state = 'reconciliation_required'
      and new.work_state = 'pending'
      and new.work_stage = old.work_stage)
    or (old.work_state = 'reconciliation_required'
      and new.work_state = 'failed'
      and new.work_stage = old.work_stage)
  ) then
    raise exception 'illegal Media postprocessing obligation transition';
  end if;

  if new.work_state = 'claimed' and new.attempts <> old.attempts + 1 then
    raise exception 'Media postprocessing claim must increment attempts exactly once';
  elsif new.work_state <> 'claimed' and new.attempts <> old.attempts then
    raise exception 'Media postprocessing attempts change only on claim';
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_media_postprocessing_guard_update
before update on app.gathering_recording_media_postprocessing_obligations
for each row execute function app.guard_gathering_recording_media_postprocessing_update();

create or replace function app.guard_gathering_recording_media_cleanup_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.media_asset_id is distinct from new.media_asset_id
     or old.source_registration_id is distinct from new.source_registration_id
     or old.max_attempts is distinct from new.max_attempts
     or old.created_at is distinct from new.created_at
  then
    raise exception 'Media cleanup identity and lineage are immutable';
  end if;

  if old.cleanup_state = 'succeeded' then
    raise exception 'completed Media cleanup obligation is immutable';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'Media cleanup authority version must increase exactly once';
  end if;

  if new.cleanup_state <> old.cleanup_state and not (
    (old.cleanup_state = 'pending' and new.cleanup_state in (
      'claimed', 'reconciliation_required'
    ))
    or (old.cleanup_state = 'claimed' and new.cleanup_state in (
      'succeeded', 'reconciliation_required'
    ))
    or (old.cleanup_state = 'reconciliation_required'
      and new.cleanup_state = 'pending')
  ) then
    raise exception 'illegal Media cleanup obligation transition';
  end if;

  if new.cleanup_state = 'claimed' and new.attempts <> old.attempts + 1 then
    raise exception 'Media cleanup claim must increment attempts exactly once';
  elsif new.cleanup_state <> 'claimed' and new.attempts <> old.attempts then
    raise exception 'Media cleanup attempts change only on claim';
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger gathering_recording_media_cleanup_guard_update
before update on app.gathering_recording_media_cleanup_obligations
for each row execute function app.guard_gathering_recording_media_cleanup_update();

create or replace function app.guard_recording_artifact_media_asset_lifecycle()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  external_reference record;
  has_external_reference boolean;
begin
  if tg_op = 'INSERT' then
    if new.purpose::text = 'classroom_recording_artifact' and not (
      new.media_type::text = 'video'
      and new.state::text = 'ingesting'
      and new.recording_media_authority_version = 1
      and new.recording_media_deleted_at is null
      and new.original_object_path = ('media/' || new.id::text || '/source')
      and new.ingest_format ~ '^[a-z0-9][a-z0-9_.+-]{0,31}$'
      and new.playback_object_path is null
      and new.playback_format is null
    ) then
      raise exception 'Recording Artifact Media must begin as canonical video ingesting';
    end if;
    return new;
  end if;

  if old.purpose::text <> 'classroom_recording_artifact' then
    return new;
  end if;

  if old.recording_media_authority_version is null then
    raise exception 'legacy classroom Recording Artifact media is outside RP4 authority';
  end if;

  if old.state::text = 'deleted' then
    raise exception 'deleted Recording Artifact Media tombstone is terminal';
  end if;

  if new.state::text = old.state::text
     or new.recording_media_authority_version
       <> old.recording_media_authority_version + 1
  then
    raise exception 'Recording Artifact Media lifecycle version must advance once';
  end if;

  if new.state::text <> old.state::text and not (
    (old.state::text = 'ingesting' and new.state::text in (
      'processing', 'failed', 'reconciliation_required', 'deleted'
    ))
    or (old.state::text = 'processing' and new.state::text in (
      'validating', 'failed', 'reconciliation_required', 'deleted'
    ))
    or (old.state::text = 'validating' and new.state::text in (
      'ready', 'failed', 'reconciliation_required', 'deleted'
    ))
    or (old.state::text = 'ready' and new.state::text in (
      'reconciliation_required', 'deleted'
    ))
    or (old.state::text = 'failed' and new.state::text in (
      'ingesting', 'processing', 'validating',
      'reconciliation_required', 'deleted'
    ))
    or (old.state::text = 'reconciliation_required' and new.state::text in (
      'ingesting', 'processing', 'validating', 'ready', 'failed', 'deleted'
    ))
  ) then
    raise exception 'illegal Recording Artifact Media lifecycle transition: % -> %',
      old.state::text, new.state::text;
  end if;

  if new.state::text = 'ready' and not (
    new.playback_format = 'hls'
    and new.playback_object_path = (
      'media/' || new.id::text || '/playback/hls/index.m3u8'
    )
  ) then
    raise exception 'ready Recording Artifact Media requires canonical HLS identity';
  end if;

  if new.state::text = 'ready' and not exists (
    select 1
    from app.gathering_recording_media_processing_attempts attempt
    join app.gathering_recording_media_postprocessing_obligations obligation
      on obligation.media_asset_id = attempt.media_asset_id
     and obligation.source_registration_id = attempt.source_registration_id
     and obligation.processing_attempt_id = attempt.id
     and obligation.output_version = attempt.output_version
     and obligation.output_family_id = attempt.output_family_id
     and obligation.work_stage = 'delivery'
     and obligation.work_state = 'succeeded'
    join app.gathering_recording_media_validation_evidence validation
      on validation.media_asset_id = attempt.media_asset_id
     and validation.source_registration_id = attempt.source_registration_id
     and validation.processing_attempt_id = attempt.id
     and validation.output_version = attempt.output_version
     and validation.output_family_id = attempt.output_family_id
     and validation.validation_outcome = 'accepted'
    join app.gathering_recording_media_delivery_evidence delivery
      on delivery.media_asset_id = attempt.media_asset_id
     and delivery.source_registration_id = attempt.source_registration_id
     and delivery.processing_attempt_id = attempt.id
     and delivery.output_version = attempt.output_version
     and delivery.output_family_id = attempt.output_family_id
     and delivery.validation_evidence_id = validation.id
     and delivery.validation_evidence_outcome = validation.validation_outcome
     and delivery.delivery_outcome = 'accepted'
     and obligation.validation_evidence_id = validation.id
     and obligation.delivery_evidence_id = delivery.id
    where attempt.media_asset_id = new.id
      and attempt.attempt_state = 'succeeded'
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts newer
        where newer.media_asset_id = attempt.media_asset_id
          and newer.attempt_number > attempt.attempt_number
      )
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts open_attempt
        where open_attempt.media_asset_id = attempt.media_asset_id
          and open_attempt.attempt_state in (
            'pending', 'claimed', 'reconciliation_required'
          )
      )
  ) then
    raise exception 'ready Recording Artifact Media requires accepted current-family delivery evidence';
  end if;

  if new.state::text = 'deleted' and exists (
    select 1
    from app.gathering_recording_media_processing_attempts attempt
    where attempt.media_asset_id = new.id
      and attempt.attempt_state in ('pending', 'claimed', 'reconciliation_required')
  ) then
    raise exception 'Recording Artifact Media deletion requires quiescent work';
  end if;

  if new.state::text = 'deleted' and exists (
    select 1
    from app.gathering_recording_media_postprocessing_obligations obligation
    where obligation.media_asset_id = new.id
      and obligation.work_state in (
        'pending', 'claimed', 'reconciliation_required'
      )
  ) then
    raise exception 'Recording Artifact Media deletion requires quiescent postprocessing';
  end if;

  if new.state::text = 'deleted' and not exists (
    select 1
    from app.gathering_recording_media_source_registrations registration
    join app.gathering_recording_media_intakes intake
      on intake.id = registration.intake_id
     and intake.media_asset_id = registration.media_asset_id
    join app.gathering_recording_artifacts artifact
      on artifact.id = registration.artifact_id
     and artifact.gathering_id = registration.gathering_id
     and artifact.recording_id = registration.recording_id
     and artifact.completed_recording_version =
       registration.completed_recording_version
     and artifact.promotion_ready_version = registration.promotion_ready_version
     and artifact.output_descriptor_id = registration.output_descriptor_id
     and artifact.accepted_validation_evidence_id =
       registration.artifact_validation_evidence_id
    where registration.media_asset_id = new.id
      and intake.intake_result = 'accepted'
      and not intake.unresolved_conflict
      and artifact.retention_disposition =
        'retained_until_authorized_deletion'
      and artifact.retention_decision_id is not null
  ) then
    raise exception 'Recording Artifact Media deletion requires coherent retained lineage';
  end if;

  if new.state::text = 'deleted' then
    for external_reference in
      select
        namespace.nspname as schema_name,
        child.relname as relation_name,
        child_attribute.attname as column_name
      from pg_catalog.pg_constraint constraint_row
      join pg_catalog.pg_class child
        on child.oid = constraint_row.conrelid
      join pg_catalog.pg_namespace namespace
        on namespace.oid = child.relnamespace
      cross join lateral pg_catalog.unnest(constraint_row.conkey)
        with ordinality as child_key(attnum, position)
      join lateral pg_catalog.unnest(constraint_row.confkey)
        with ordinality as parent_key(attnum, position)
        on parent_key.position = child_key.position
      join pg_catalog.pg_attribute child_attribute
        on child_attribute.attrelid = constraint_row.conrelid
       and child_attribute.attnum = child_key.attnum
      join pg_catalog.pg_attribute parent_attribute
        on parent_attribute.attrelid = constraint_row.confrelid
       and parent_attribute.attnum = parent_key.attnum
      where constraint_row.contype = 'f'
        and constraint_row.confrelid = 'app.media_assets'::regclass
        and parent_attribute.attname = 'id'
        and child.relname not in (
          'gathering_recording_media_intakes',
          'gathering_recording_media_source_registrations',
          'gathering_recording_media_processing_attempts',
          'gathering_recording_media_postprocessing_obligations',
          'gathering_recording_media_ingest_evidence',
          'gathering_recording_media_hls_output_members',
          'gathering_recording_media_validation_evidence',
          'gathering_recording_media_delivery_evidence',
          'gathering_recording_media_cleanup_obligations',
          'gathering_recording_media_decisions',
          'gathering_recording_media_events'
        )
    loop
      execute pg_catalog.format(
        'select exists (select 1 from %I.%I where %I = $1)',
        external_reference.schema_name,
        external_reference.relation_name,
        external_reference.column_name
      ) into has_external_reference using new.id;
      if has_external_reference then
        raise exception 'Recording Artifact Media deletion blocked by governed reference in %.%',
          external_reference.schema_name,
          external_reference.relation_name;
      end if;
    end loop;
  end if;

  if (new.state::text = 'deleted') is distinct from
     (new.recording_media_deleted_at is not null)
  then
    raise exception 'Recording Artifact Media deleted timestamp must match state';
  end if;

  if new.state::text <> 'ready' and (
    new.playback_object_path is not null or new.playback_format is not null
  ) then
    raise exception 'non-ready Recording Artifact Media cannot expose playback identity';
  end if;

  return new;
end;
$$;

create trigger media_assets_recording_artifact_lifecycle_guard
before insert or update on app.media_assets
for each row execute function app.guard_recording_artifact_media_asset_lifecycle();

alter table app.media_assets
  drop constraint if exists media_assets_ready_canonical_format_matrix_check;

alter table app.media_assets
  add constraint media_assets_ready_canonical_format_matrix_check
  check (
    state::text <> 'ready'
    or (
      (media_type::text = 'audio' and playback_format = 'mp3')
      or (
        media_type::text = 'image'
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media',
          'teacher_presence_asset'
        )
        and playback_format in ('jpg', 'png')
      )
      or (
        media_type::text = 'video'
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media',
          'classroom_recording_artifact'
        )
        and playback_format = 'hls'
        and playback_object_path = (
          'media/' || id::text || '/playback/hls/index.m3u8'
        )
      )
      or (
        media_type::text = 'document'
        and purpose::text in (
          'lesson_media', 'lesson_exercise_media', 'teacher_identity_media'
        )
        and playback_format = 'pdf'
      )
      or (
        media_type::text = 'image'
        and purpose::text in (
          'course_cover',
          'profile_media',
          'special_offer_composite_image',
          'special_offer_key_art_source'
        )
        and playback_format = 'jpg'
      )
    )
  );

create or replace function app.require_recording_artifact_media_lineage()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if new.purpose::text = 'classroom_recording_artifact'
     and not exists (
       select 1
       from app.gathering_recording_media_source_registrations registration
       where registration.media_asset_id = new.id
     )
  then
    raise exception 'Recording Artifact Media requires immutable Media-side lineage';
  end if;
  return null;
end;
$$;

create constraint trigger media_assets_recording_artifact_lineage_required
after insert or update on app.media_assets
deferrable initially deferred
for each row execute function app.require_recording_artifact_media_lineage();

create or replace function app.reject_recording_artifact_media_delete()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.purpose::text = 'classroom_recording_artifact' then
    raise exception 'Recording Artifact Media identity is a permanent tombstone';
  end if;
  return old;
end;
$$;

create trigger media_assets_recording_artifact_no_delete
before delete on app.media_assets
for each row execute function app.reject_recording_artifact_media_delete();

create or replace function app.guard_gathering_recording_media_hls_member_insert()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if not exists (
    select 1
    from app.gathering_recording_media_processing_attempts attempt
    where attempt.id = new.processing_attempt_id
      and attempt.media_asset_id = new.media_asset_id
      and attempt.source_registration_id = new.source_registration_id
      and attempt.output_version = new.output_version
      and attempt.output_family_id = new.output_family_id
      and attempt.attempt_state = 'claimed'
      and attempt.claim_token is not null
      and attempt.output_family_fingerprint is null
  ) then
    raise exception 'HLS output members may be appended only to the exact claimed attempt';
  end if;
  return new;
end;
$$;

create trigger gathering_recording_media_hls_members_guard_insert
before insert on app.gathering_recording_media_hls_output_members
for each row execute function app.guard_gathering_recording_media_hls_member_insert();

create or replace function app.guard_gathering_recording_media_validation_insert()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  actual_entry_count integer;
  actual_playlist_count integer;
  actual_segment_count integer;
  actual_member_count integer;
begin
  if not exists (
    select 1
    from app.gathering_recording_media_processing_attempts attempt
    join app.gathering_recording_media_postprocessing_obligations obligation
      on obligation.id = new.postprocessing_obligation_id
     and obligation.media_asset_id = attempt.media_asset_id
     and obligation.source_registration_id = attempt.source_registration_id
     and obligation.processing_attempt_id = attempt.id
     and obligation.output_version = attempt.output_version
     and obligation.output_family_id = attempt.output_family_id
    join app.media_assets media on media.id = attempt.media_asset_id
    join app.gathering_recording_media_source_registrations registration
      on registration.id = attempt.source_registration_id
     and registration.media_asset_id = attempt.media_asset_id
    join app.gathering_recording_media_intakes intake
      on intake.id = registration.intake_id
     and intake.media_asset_id = media.id
    where attempt.id = new.processing_attempt_id
      and attempt.media_asset_id = new.media_asset_id
      and attempt.source_registration_id = new.source_registration_id
      and attempt.output_version = new.output_version
      and attempt.output_family_id = new.output_family_id
      and attempt.attempt_state = 'succeeded'
      and obligation.work_stage = 'validation'
      and obligation.work_state = 'claimed'
      and obligation.claim_token = new.work_claim_token
      and media.state::text = 'validating'
      and intake.intake_result = 'accepted'
      and not intake.unresolved_conflict
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts newer
        where newer.media_asset_id = attempt.media_asset_id
          and newer.attempt_number > attempt.attempt_number
      )
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts open_attempt
        where open_attempt.media_asset_id = attempt.media_asset_id
          and open_attempt.attempt_state in (
            'pending', 'claimed', 'reconciliation_required'
          )
      )
  ) then
    raise exception 'Media validation requires the current quiescent output family';
  end if;

  select
    count(*) filter (where member_kind = 'entry_manifest')::integer,
    count(*) filter (
      where member_kind in ('entry_manifest', 'media_playlist')
    )::integer,
    count(*) filter (where member_kind = 'segment')::integer,
    count(*)::integer
  into
    actual_entry_count,
    actual_playlist_count,
    actual_segment_count,
    actual_member_count
  from app.gathering_recording_media_hls_output_members member
  where member.processing_attempt_id = new.processing_attempt_id
    and member.media_asset_id = new.media_asset_id
    and member.source_registration_id = new.source_registration_id
    and member.output_version = new.output_version
    and member.output_family_id = new.output_family_id;

  if new.entry_manifest_count <> actual_entry_count
     or new.playlist_count <> actual_playlist_count
     or new.segment_count <> actual_segment_count
     or new.verified_member_count <> actual_member_count
  then
    raise exception 'Media validation member counts do not match the exact family';
  end if;
  return new;
end;
$$;

create trigger gathering_recording_media_validation_guard_insert
before insert on app.gathering_recording_media_validation_evidence
for each row execute function app.guard_gathering_recording_media_validation_insert();

create or replace function app.guard_gathering_recording_media_delivery_insert()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if new.validation_evidence_outcome <> 'accepted' or not exists (
    select 1
    from app.gathering_recording_media_processing_attempts attempt
    join app.gathering_recording_media_postprocessing_obligations obligation
      on obligation.id = new.postprocessing_obligation_id
     and obligation.media_asset_id = attempt.media_asset_id
     and obligation.source_registration_id = attempt.source_registration_id
     and obligation.processing_attempt_id = attempt.id
     and obligation.output_version = attempt.output_version
     and obligation.output_family_id = attempt.output_family_id
    join app.media_assets media on media.id = attempt.media_asset_id
    join app.gathering_recording_media_validation_evidence validation
      on validation.id = new.validation_evidence_id
     and validation.media_asset_id = attempt.media_asset_id
     and validation.source_registration_id = attempt.source_registration_id
     and validation.processing_attempt_id = attempt.id
     and validation.output_version = attempt.output_version
     and validation.output_family_id = attempt.output_family_id
     and validation.validation_outcome = 'accepted'
    where attempt.id = new.processing_attempt_id
      and attempt.media_asset_id = new.media_asset_id
      and attempt.source_registration_id = new.source_registration_id
      and attempt.output_version = new.output_version
      and attempt.output_family_id = new.output_family_id
      and attempt.attempt_state = 'succeeded'
      and obligation.work_stage = 'delivery'
      and obligation.work_state = 'claimed'
      and obligation.claim_token = new.work_claim_token
      and obligation.validation_evidence_id = validation.id
      and obligation.validation_evidence_outcome = validation.validation_outcome
      and media.state::text = 'validating'
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts newer
        where newer.media_asset_id = attempt.media_asset_id
          and newer.attempt_number > attempt.attempt_number
      )
      and not exists (
        select 1
        from app.gathering_recording_media_processing_attempts open_attempt
        where open_attempt.media_asset_id = attempt.media_asset_id
          and open_attempt.attempt_state in (
            'pending', 'claimed', 'reconciliation_required'
          )
      )
  ) then
    raise exception 'Media delivery requires accepted validation of the current quiescent family';
  end if;
  return new;
end;
$$;

create trigger gathering_recording_media_delivery_guard_insert
before insert on app.gathering_recording_media_delivery_evidence
for each row execute function app.guard_gathering_recording_media_delivery_insert();

create or replace function app.reject_gathering_recording_media_append_only_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% is append-only canonical Media evidence', tg_table_name;
end;
$$;

create trigger gathering_recording_media_source_regs_append_only
before update or delete on app.gathering_recording_media_source_registrations
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_ingest_evidence_append_only
before update or delete on app.gathering_recording_media_ingest_evidence
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_hls_members_append_only
before update or delete on app.gathering_recording_media_hls_output_members
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_validation_append_only
before update or delete on app.gathering_recording_media_validation_evidence
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_delivery_append_only
before update or delete on app.gathering_recording_media_delivery_evidence
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_decisions_append_only
before update or delete on app.gathering_recording_media_decisions
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create trigger gathering_recording_media_events_append_only
before update or delete on app.gathering_recording_media_events
for each row execute function app.reject_gathering_recording_media_append_only_mutation();

create or replace function app.reject_gathering_recording_media_identity_delete()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception '% canonical identity cannot be physically deleted', tg_table_name;
end;
$$;

create trigger gathering_recording_media_intakes_no_delete
before delete on app.gathering_recording_media_intakes
for each row execute function app.reject_gathering_recording_media_identity_delete();

create trigger gathering_recording_media_attempts_no_delete
before delete on app.gathering_recording_media_processing_attempts
for each row execute function app.reject_gathering_recording_media_identity_delete();

create trigger gathering_recording_media_postprocessing_no_delete
before delete on app.gathering_recording_media_postprocessing_obligations
for each row execute function app.reject_gathering_recording_media_identity_delete();

create trigger gathering_recording_media_cleanup_no_delete
before delete on app.gathering_recording_media_cleanup_obligations
for each row execute function app.reject_gathering_recording_media_identity_delete();

create index if not exists gathering_recording_media_intake_state_idx
  on app.gathering_recording_media_intakes
    (intake_state, intake_result, next_attempt_at, updated_at, id);

create index if not exists gathering_recording_media_lifecycle_idx
  on app.media_assets (purpose, state, updated_at, id);

comment on table app.gathering_recording_media_intakes is
  'Media-owned stable pre-Media intake identity/result for one Artifact-owned semantic promotion request. intake_requested is retained on accepted intake; acceptance creates Media directly in ingesting and never creates an intake_accepted state.';

comment on table app.gathering_recording_media_source_registrations is
  'Immutable Media-owned source registration binding the accepted intake and sole app.media_assets identity to exact Artifact/Gathering/Recording/source/version/policy lineage.';

comment on table app.gathering_recording_media_processing_attempts is
  'Serial, fenced, bounded Media processing attempts. Retries create subordinate attempts under the same Media identity and only after authoritative closure.';

comment on table app.gathering_recording_media_postprocessing_obligations is
  'Durable fenced validation/delivery work for one exact succeeded output family. Validation acceptance advances atomically to pending delivery; accepted delivery closes the obligation before Media becomes ready.';

comment on table app.gathering_recording_media_ingest_evidence is
  'Immutable Media-side ingest availability, stability, integrity, private versioned placement, and outcome evidence for the exact source registration and processing attempt.';

comment on table app.gathering_recording_media_cleanup_obligations is
  'Fenced subordinate physical cleanup obligation created only with a terminal Media deleted tombstone; cleanup completion never removes canonical Media identity or lineage.';

comment on table app.gathering_recording_media_hls_output_members is
  'Immutable governed HLS VOD output-family members. Public logical URI and opaque member reference remain distinct from private attempt-scoped storage locator/version; each member has SHA-256 and positive byte count.';

comment on table app.gathering_recording_media_validation_evidence is
  'Append-only Media-derived output validation evidence; accepted evidence proves the complete HLS family, exact profile, integrity, timeline, terminal decode, and playback representation.';

comment on table app.gathering_recording_media_delivery_evidence is
  'Append-only governed resolver/gateway delivery-readiness proof including manifest delivery and one complete segment traversal without source fallback or storage-coordinate exposure.';

comment on table app.gathering_recording_media_decisions is
  'Append-only Canonical Media Authority decision history. It never creates Artifact request intent, Replay, Classroom, provider, storage, or frontend truth.';

comment on table app.gathering_recording_media_events is
  'Evidence-only privacy-safe RP4-I observability ledger. Events never establish or mutate canonical lifecycle truth.';
