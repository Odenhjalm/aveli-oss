from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
PHASE8_SLOT = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0108_classroom_course_material.sql"
)


def _lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def _slot_source() -> str:
    return PHASE8_SLOT.read_text(encoding="utf-8").lower()


def test_phase8_baseline_slot_is_append_only_course_material_substrate() -> None:
    lock = _lock()
    phase8_slot = lock["slots"][107]

    assert phase8_slot["slot"] == 108
    assert phase8_slot["filename"] == "V2_0108_classroom_course_material.sql"
    assert PHASE8_SLOT.exists()

    source = _slot_source()
    for required in (
        "alter type app.media_purpose add value if not exists 'classroom_course_material'",
        "create table if not exists app.classroom_course_materials",
        "create table if not exists app.classroom_course_material_versions",
        "create table if not exists app.classroom_course_material_read_states",
        "material_version",
        "media_asset_id",
        "opened_at",
        "download initiation is the canonical opened event",
    ):
        assert required in source


def test_phase8_baseline_slot_does_not_duplicate_lesson_or_future_authority() -> None:
    source = _slot_source()

    forbidden = (
        "lesson_progression",
        "lesson_completion",
        "lesson_exercise",
        "create table if not exists app.classroom_conversation",
        "create table if not exists app.classroom_teacher_board",
        "create table if not exists app.classroom_next_gathering",
        "create table if not exists app.classroom_live",
        "create table if not exists app.classroom_replay",
        "create table if not exists app.home",
        "create table if not exists app.notifications",
        "livekit_room",
        "provider_room",
    )
    assert [token for token in forbidden if token in source] == []
