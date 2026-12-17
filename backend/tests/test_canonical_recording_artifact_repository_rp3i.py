from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SLOT = (
    ROOT
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0131_canonical_gathering_recording_artifact_runtime.sql"
)


def _sql() -> str:
    return SLOT.read_text(encoding="utf-8").lower()


def test_rp3i_schema_is_gathering_keyed_and_disjoint_from_legacy() -> None:
    sql = _sql()

    expected_relations = {
        "app.gathering_recording_artifact_intakes",
        "app.gathering_recording_artifact_intake_events",
        "app.gathering_recording_artifacts",
        "app.gathering_recording_artifact_work_obligations",
        "app.gathering_recording_artifact_work_events",
        "app.gathering_recording_artifact_validation_evidence",
        "app.gathering_recording_artifact_decisions",
        "app.gathering_recording_artifact_media_promotion_requests",
        "app.gathering_recording_artifact_media_promotion_request_events",
    }
    for relation in expected_relations:
        assert f"create table if not exists {relation}" in sql

    artifact_definition = sql.split(
        "create table if not exists app.gathering_recording_artifacts (", 1
    )[1].split(");", 1)[0]
    assert "gathering_id uuid not null" in artifact_definition
    assert "recording_id uuid not null" in artifact_definition
    assert "unique (recording_id)" in artifact_definition
    assert "classroom_id" not in artifact_definition
    assert "media_id" not in artifact_definition
    assert "replay_id" not in artifact_definition


def test_rp3i_intake_binds_the_complete_recording_lineage() -> None:
    sql = _sql()

    for field in (
        "completed_recording_version",
        "attempt_id",
        "segment_id",
        "start_evidence_decision_id",
        "terminal_evidence_decision_id",
        "output_descriptor_id",
        "handoff_fingerprint",
    ):
        assert field in sql

    assert "gathering_recording_artifact_handoffs_complete_lineage_key" in sql
    assert "artifact intake identity and recording lineage are immutable" in sql
    assert "old.start_evidence_decision_id <> new.start_evidence_decision_id" in sql
    assert "old.terminal_evidence_decision_id <> new.terminal_evidence_decision_id" in sql


def test_rp3i_lifecycle_and_promotion_predicate_are_exact() -> None:
    sql = _sql()

    for state in (
        "validation_pending",
        "validation_rejected",
        "review_pending",
        "review_rejected",
        "moderation_pending",
        "moderation_rejected",
        "retention_pending",
        "retained_only",
        "promotion_ready",
        "reconciliation_required",
        "deleted",
    ):
        assert f"'{state}'" in sql

    assert "illegal canonical artifact lifecycle transition" in sql
    assert "promotion_ready_version = authority_version" in sql
    assert "review_result in ('accepted', 'not_required')" in sql
    assert "moderation_result in ('accepted', 'not_required')" in sql
    assert "retention_disposition = 'retained_until_authorized_deletion'" in sql
    assert "and not unresolved_conflict" in sql
    assert "semantic artifact media promotion request is immutable" in sql
    assert "deleted artifact tombstone is terminal" in sql
    assert "source_cleanup_obligation_id is not null" in sql
    assert "source_cleanup_work_kind = 'source_cleanup'" in sql


def test_rp3i_validation_evidence_represents_every_policy_v1_proof() -> None:
    sql = _sql()

    for proof in (
        "source_identity_fingerprint",
        "source_version_fingerprint",
        "descriptor_resolution_result",
        "existence_result",
        "readability_result",
        "non_empty_result",
        "stability_result",
        "integrity_result",
        "checksum_algorithm",
        "sha256_digest",
        "container_result",
        "video_stream_count",
        "audio_stream_count",
        "container_duration_ms",
        "primary_video_duration_ms",
        "capability_result",
        "decode_eof_result",
        "usability_result",
    ):
        assert proof in sql

    assert "checksum_algorithm = 'sha256'" in sql
    assert "video_stream_count = 1" in sql
    assert "'supported_direct', 'supported_transcode'" in sql
    assert "decode_eof_result = 'accepted'" in sql
    assert "greatest(container_duration_ms, primary_video_duration_ms)" in sql


def test_rp3i_evidence_history_and_tombstones_are_append_only() -> None:
    sql = _sql()

    for trigger in (
        "gathering_recording_artifact_intake_events_append_only",
        "gathering_recording_artifact_work_events_append_only",
        "gathering_recording_artifact_validation_evidence_append_only",
        "gathering_recording_artifact_decisions_append_only",
        "gathering_recording_artifact_media_promotion_request_events_append_only",
    ):
        assert f"create trigger {trigger}" in sql
        assert "before update or delete" in sql

    for trigger in (
        "gathering_recording_artifact_handoffs_no_delete",
        "gathering_recording_artifact_intakes_no_delete",
        "gathering_recording_artifacts_no_delete",
        "gathering_recording_artifact_work_obligations_no_delete",
        "gathering_recording_artifact_media_promotion_requests_no_delete",
    ):
        assert f"create trigger {trigger}" in sql


def test_rp3i_promotion_request_transfers_proof_but_no_media_identity() -> None:
    sql = _sql()
    request_definition = sql.split(
        "create table if not exists "
        "app.gathering_recording_artifact_media_promotion_requests (",
        1,
    )[1].split(");", 1)[0]

    assert "unique (artifact_id)" in request_definition
    assert "promotion_ready_version bigint not null" in request_definition
    assert "validation_evidence_id uuid not null" in request_definition
    assert "review_decision_outcome in ('accepted', 'not_required')" in request_definition
    assert "moderation_decision_outcome in ('accepted', 'not_required')" in request_definition
    assert "media_id" not in request_definition
    assert "replay_id" not in request_definition
    assert "invalidated_by_artifact_deletion" not in request_definition


def test_rp3i_safe_metadata_excludes_protected_source_material() -> None:
    sql = _sql()

    for forbidden_key in (
        "'raw_payload'",
        "'signed_url'",
        "'storage_path'",
        "'object_key'",
        "'checksum'",
        "'content'",
        "'bytes'",
        "'probe_output'",
        "'subject_id'",
    ):
        assert forbidden_key in sql

    assert "no media identity" in sql
    assert "no classroom, media, replay, provider, storage, or frontend identity" in sql
