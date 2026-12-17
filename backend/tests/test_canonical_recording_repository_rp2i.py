from __future__ import annotations

import inspect
from pathlib import Path

from app.repositories import gathering_recordings


ROOT = Path(__file__).resolve().parents[2]
SLOT = ROOT / "backend/supabase/baseline_v2_slots/V2_0130_canonical_gathering_recording_runtime.sql"


def _sql() -> str:
    return SLOT.read_text(encoding="utf-8").lower()


def test_rp2_slot_is_disjoint_and_gathering_keyed() -> None:
    source = _sql()

    assert "create table if not exists app.gathering_recordings" in source
    assert "constraint gathering_recordings_gathering_key unique (gathering_id)" in source
    assert "references app.gatherings (id)" in source
    assert "classroom_id" not in source.split(
        "create table if not exists app.gathering_recordings", 1
    )[1].split("create table", 1)[0]
    assert "alter table app.classroom_live_recording_controls" not in source
    assert "app.livekit_webhook_jobs" in source
    assert "insert into app.livekit_webhook_jobs" not in source


def test_rp2_slot_materializes_exact_authority_lineage() -> None:
    source = _sql()
    required_tables = {
        "app.gathering_recordings",
        "app.gathering_recording_attempts",
        "app.gathering_recording_segments",
        "app.gathering_recording_closure_obligations",
        "app.recording_provider_commands",
        "app.recording_provider_command_dispatch_events",
        "app.recording_provider_evidence_receipts",
        "app.recording_provider_evidence_queue",
        "app.gathering_recording_evidence_decisions",
        "app.recording_output_descriptors",
        "app.gathering_recording_artifact_handoffs",
        "app.gathering_recording_lifecycle_events",
    }
    for table in required_tables:
        assert f"create table if not exists {table}" in source

    assert "gathering_recording_attempts_one_unresolved_idx" in source
    assert "gathering_recording_segments_recording_key unique (recording_id)" in source
    assert "gathering_recording_artifact_handoffs_recording_key unique (recording_id)" in source
    assert "terminal canonical recording is write-once" in source
    assert "recording_livekit_egress_evidence_profile_v1" in source


def test_append_only_evidence_and_privacy_constraints_are_database_enforced() -> None:
    source = _sql()

    for trigger in (
        "gathering_recording_segments_append_only",
        "recording_provider_command_dispatch_events_append_only",
        "recording_provider_evidence_receipts_append_only",
        "gathering_recording_evidence_decisions_append_only",
        "recording_output_descriptors_append_only",
        "gathering_recording_artifact_handoff_events_append_only",
        "gathering_recording_lifecycle_events_append_only",
    ):
        assert f"create trigger {trigger}" in source

    assert "provider_egress_reference !~* '^https?://'" in source
    assert "provider_object_identity !~* '^https?://'" in source
    assert "storage_object_key !~* '^https?://'" in source


def test_repository_owns_no_artifact_media_replay_or_classroom_identity() -> None:
    source = inspect.getsource(gathering_recordings).lower()

    assert "classroom_live_recording_controls" not in source
    assert "classroom_recording_artifacts" not in source
    assert "media_assets" not in source
    assert "classroom_replays" not in source
    assert "insert into app.gathering_recording_artifact_handoffs" in source
    assert "insert into app.recording_output_descriptors" in source


def test_provider_command_results_cannot_write_recording_active_or_completed() -> None:
    source = inspect.getsource(gathering_recordings.update_provider_command_state)

    assert "app.gathering_recordings" not in source
    assert "lifecycle_state" not in source
    assert "recording_provider_commands" in source
    assert "gathering_recording_attempts" in source


def test_repository_exposes_all_transaction_scoped_rp2_primitives() -> None:
    required = {
        "get_recording_by_gathering",
        "get_recording_by_gathering_for_update",
        "create_or_reuse_first_start",
        "create_retry_attempt_and_command",
        "create_or_reuse_closure_obligation",
        "claim_provider_command",
        "append_provider_command_dispatch_event",
        "update_provider_command_state",
        "resolve_recording_evidence_correlation",
        "persist_and_enqueue_normalized_evidence",
        "claim_next_recording_evidence",
        "update_evidence_queue_state",
        "append_evidence_decision",
        "reserve_segment_and_activate",
        "accept_terminal_and_finalize",
        "create_or_reuse_output_descriptor",
        "complete_recording_with_handoff",
        "transition_recording",
        "claim_artifact_handoff",
        "append_artifact_handoff_event",
    }
    assert required.issubset(set(dir(gathering_recordings)))
