from __future__ import annotations

import inspect
from pathlib import Path

from app.repositories import gathering_recording_media as repository


ROOT = Path(__file__).resolve().parents[1]
SLOT = (
    ROOT
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0132_canonical_recording_artifact_media_promotion_runtime.sql"
)


def _sql() -> str:
    return SLOT.read_text(encoding="utf-8").lower()


def test_intake_and_media_claims_are_skip_locked_and_token_fenced() -> None:
    intake_claim = inspect.getsource(repository.claim_next_promotion_intake).lower()
    media_claim = inspect.getsource(repository.claim_next_media_work).lower()
    intake_assert = inspect.getsource(repository.assert_intake_claim).lower()
    media_assert = inspect.getsource(repository.assert_media_work_claim).lower()

    assert "for update of request skip locked" in intake_claim
    assert "claim_token=%s::uuid" in intake_claim
    assert "authority_version=authority_version+1" in intake_claim
    assert "for update skip locked" in media_claim
    assert "claim_token=%s::uuid" in media_claim
    assert "authority_version=authority_version+1" in media_claim
    assert "claim_token" in intake_assert and "for_update=true" in intake_assert
    assert "claim_token=%s::uuid" in media_assert and "for update" in media_assert


def test_acceptance_creates_initial_pending_attempt_before_ingest_work() -> None:
    acceptance = inspect.getsource(repository.accept_or_reuse_claimed_intake).lower()
    ingest = inspect.getsource(repository.record_ingest_completed).lower()
    output = inspect.getsource(
        repository.record_output_family_and_begin_validation
    ).lower()

    assert "insert into app.gathering_recording_media_processing_attempts" in acceptance
    assert "assert_media_work_claim" in ingest
    assert "processing_attempt_id" in ingest
    assert "claim_token" in ingest
    assert "execution_kind='undetermined'" in ingest
    assert "assert_media_work_claim" in output
    assert "claim_token" in output
    assert "max_attempts: int = 3" in acceptance
    assert "bounded_max_attempts" in acceptance


def test_schema_allows_only_one_open_serial_attempt_per_media() -> None:
    sql = _sql()

    assert "gathering_recording_media_one_open_attempt_idx" in sql
    assert (
        "where attempt_state in ('pending', 'claimed', 'reconciliation_required')"
        in sql
    )
    assert "unique (media_asset_id, attempt_number)" in sql
    assert "unique (media_asset_id, output_version)" in sql
    assert "media processing attempt version must increase by exactly one" in sql
    assert "media processing execution decision is immutable once accepted" in sql


def test_stale_work_reconciles_instead_of_blindly_reexecuting() -> None:
    source = inspect.getsource(repository.release_stale_media_work).lower()

    assert "attempt_state='claimed'" in source
    assert "for update skip locked" in source
    assert "attempt_state='reconciliation_required'" in source
    assert 'target_state="reconciliation_required"' in source
    assert "retry_wait" not in source


def test_validation_delivery_failure_can_fail_current_closed_family() -> None:
    source = inspect.getsource(repository.record_media_failure).lower()

    assert "attempt_state='succeeded'" in source
    assert "newer.output_version > attempt.output_version" in source
    assert 'media["media_state"] != "validating"' in source
    assert 'target_state="failed"' in source


def test_post_validation_ambiguity_reconciles_the_current_closed_family() -> None:
    source = inspect.getsource(repository.record_media_reconciliation).lower()

    assert "attempt.attempt_state='succeeded'" in source
    assert "newer.output_version > attempt.output_version" in source
    assert "processing_attempt_id=processing_attempt_id" in source
    assert 'target_state="reconciliation_required"' in source


def test_validation_and_ready_require_latest_quiescent_family() -> None:
    validation = inspect.getsource(repository.record_validation_accepted).lower()
    delivery = inspect.getsource(repository.record_delivery_and_mark_ready).lower()

    for source in (validation, delivery):
        assert "newer.attempt_number > attempt.attempt_number" in source
        assert "'pending','claimed','reconciliation_required'" in source
        assert "output_family_id" in source
    assert "media_validation_evidence_conflict" in validation
    assert "validation_replay_conflict" in validation


def test_postprocessing_claim_resumes_validation_and_delivery_durably() -> None:
    claim = inspect.getsource(repository.claim_next_postprocessing).lower()
    claim_assert = inspect.getsource(repository.assert_postprocessing_claim).lower()
    stale = inspect.getsource(repository.release_stale_postprocessing).lower()
    retry = inspect.getsource(repository.retry_postprocessing).lower()

    assert "for update of obligation skip locked" in claim
    assert "work_state='pending'" in claim
    assert "attempts < obligation.max_attempts" in claim
    assert "media.state::text='validating'" in claim
    assert "attempt.attempt_state='succeeded'" in claim
    assert "validation_evidence_id" in claim
    assert "output_family_id" in claim
    assert "accepted_source_sha256_digest" in claim
    assert "accepted_source_byte_count" in claim
    assert "accepted_source_duration_ms" in claim
    assert "accepted_ingest_storage_locator" in claim
    assert "accepted_ingest_storage_version" in claim
    assert "accepted_ingest_sha256_digest" in claim
    assert "accepted_ingest_byte_count" in claim
    assert "attempt.execution_kind" in claim
    assert "claim_token=%s::uuid" in claim_assert
    assert "expected_stage" in claim_assert
    assert "work_state='claimed'" in claim_assert
    assert "work_state=%s" in stale
    assert '"reconciliation_required" if exhausted else "pending"' in stale
    assert "claim_token=null" in stale
    assert 'target_state="reconciliation_required"' in stale
    assert "media_postprocessing_stale_lifecycle_conflict" in stale
    assert "work_state='reconciliation_required'" in retry
    assert 'target_state="validating"' in retry
    assert 'previous_state="reconciliation_required"' in retry


def test_reconciliation_has_evidence_based_resolution_to_safe_failure() -> None:
    intake = inspect.getsource(repository.resolve_intake_reconciliation).lower()
    media = inspect.getsource(repository.resolve_media_reconciliation).lower()

    assert "evidence_fingerprint" in intake
    assert "intake_result='pending'" in intake
    assert 'event_type="reconciliation_resolved"' in intake
    assert "evidence_fingerprint" in media
    assert "attempt_state='failed'" in media
    assert 'target_state="failed"' in media
    assert 'event_type="reconciliation_resolved"' in media


def test_postprocessing_failure_and_ambiguity_close_the_claim_fence() -> None:
    failure = inspect.getsource(repository.record_media_failure).lower()
    reconciliation = inspect.getsource(repository.record_media_reconciliation).lower()
    sql = _sql()

    assert "validation_claim_token" in failure
    assert "media_postprocessing_claim_required" in failure
    assert "work_state='failed'" in failure
    assert "claim_token=null" in failure
    assert "validation_claim_token" in reconciliation
    assert "media_reconciliation_claim_scope_conflict" in reconciliation
    assert "work_state='reconciliation_required'" in reconciliation
    assert "claim_token=null" in reconciliation
    assert (
        "'failed'"
        in sql.split("gathering_recording_media_postprocessing_state_check", 1)[
            1
        ].split("),", 1)[0]
    )


def test_retry_returns_to_the_earliest_proven_safe_executable_state() -> None:
    source = inspect.getsource(repository.schedule_media_retry).lower()

    assert '{"ingesting", "processing"}' in source
    assert "target_state=earliest_proven_safe_state" in source
    assert "resulting_state=earliest_proven_safe_state" in source
    assert "media_asset_id" in source
    assert "attempt_number" in source


def test_deletion_is_a_tombstone_with_restrictive_lineage_and_fenced_cleanup() -> None:
    sql = _sql()
    deletion = inspect.getsource(repository.delete_media_with_cleanup).lower()
    cleanup = inspect.getsource(repository.finish_media_cleanup).lower()
    claim = inspect.getsource(repository.claim_next_media_cleanup).lower()
    reclaim = inspect.getsource(repository.release_stale_media_cleanup).lower()
    retry = inspect.getsource(repository.retry_media_cleanup).lower()

    assert "media_assets_recording_artifact_no_delete" in sql
    assert "on delete restrict" in sql
    assert "recording artifact media identity is a permanent tombstone" in sql
    assert (
        "attempt_state in ('pending','claimed','reconciliation_required')" in deletion
    )
    assert 'target_state="deleted"' in deletion
    assert "retained_until_authorized_deletion" in deletion
    assert "'pending'" in deletion
    assert "for update of cleanup skip locked" in claim
    assert "attempts < cleanup.max_attempts" in claim
    assert "next_attempt_at" in claim
    assert "claim_token=%s::uuid" in cleanup
    assert "claim_token=null" in cleanup
    assert "cleanup_state='reconciliation_required'" in reclaim
    assert "claim_token=null" in reclaim
    assert "cleanup_state='pending'" in retry
    assert "evidence_fingerprint" in retry


def test_ordinary_intake_claim_scan_excludes_reconciliation() -> None:
    source = inspect.getsource(repository.claim_next_promotion_intake).lower()
    request_states = source.split("where request.request_state in (", 1)[1].split(
        ")", 1
    )[0]

    assert "reconciliation_required" not in request_states
    assert "intake.intake_result='reconciliation_required'" in source
