from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SLOT_DIR = ROOT / "supabase" / "baseline_v2_slots"
LOCK_PATH = ROOT / "supabase" / "baseline_v2_slots.lock.json"
TC6_SLOT = SLOT_DIR / "V2_0112_teacher_classroom_recording_control.sql"


def _sha256_lf(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _slot_source() -> str:
    return TC6_SLOT.read_text(encoding="utf-8").lower()


def _lock() -> dict[str, object]:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def test_tc6_slot_remains_append_only_recording_control_substrate() -> None:
    lock = _lock()
    tc6_slot = next(
        slot for slot in lock["slots"] if slot["slot"] == 112
    )
    final_slot = lock["slots"][-1]

    assert tc6_slot["filename"] == "V2_0112_teacher_classroom_recording_control.sql"
    assert tc6_slot["sha256"] == _sha256_lf(TC6_SLOT)
    # "Append-only" is a claim about TC6's own slot, asserted above by checksum.
    # The terminal-slot pin that stood here made this test fail whenever any
    # unrelated slot was accepted, which says nothing about TC6.
    assert final_slot["post_counts"] == lock["schema_verification"]["expected_counts"]
    assert final_slot["slot"] >= tc6_slot["slot"]

    source = _slot_source()
    for required in (
        "create table if not exists app.classroom_live_recording_controls",
        "create table if not exists app.classroom_live_recording_control_events",
        "classroom live recording control events are append-only evidence",
        "provider outcomes are subordinate evidence only",
        "never publish replay",
    ):
        assert required in source


def test_tc6_slot_does_not_create_provider_or_replay_authority() -> None:
    source = _slot_source()

    for forbidden in (
        "provider_recording_url",
        "provider_recording_id",
        "raw_storage_url",
        "storage_path",
        "signed_url",
        "create table if not exists app.classroom_replays",
        "create table if not exists app.classroom_recording_artifacts",
        "create table if not exists app.attendance",
        "create table if not exists app.presence",
        "create table if not exists app.notifications",
    ):
        assert forbidden not in source
