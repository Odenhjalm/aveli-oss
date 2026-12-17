"""Opt-in service baseline using disposable local fixtures and no HTTP calls.

Enable with AVELI_HOME_LOCAL_PERF=1; AVELI_HOME_PERF_OUTPUT is an explicit JSONL
destination. This is not a production latency claim or a web-boot benchmark.
The normal backend test runner supplies process-owned isolated configuration.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from app import db
from app.config import settings
from app.repositories import memberships
from app.services import home_entry_view_service as home
from app.services import intro_selection_state
from tests.home_perf_capture import HomePerfCapture, instrument_home_phases, require_loopback_database
from tests.test_llp006_home_statement_budget import seed_home_form
from tests.test_home_entry_view import _insert_course, _insert_lessons


pytestmark = [
    pytest.mark.anyio("asyncio"),
    pytest.mark.skipif(os.environ.get("AVELI_HOME_LOCAL_PERF") != "1", reason="explicit local measurement opt-in"),
]


class _FrozenDatetimeMeta(type):
    def __instancecheck__(cls, value):
        return isinstance(value, datetime)


class _FrozenHomeDatetime(datetime, metaclass=_FrozenDatetimeMeta):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 10, 8, 12, 0, tzinfo=timezone.utc)
        return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)


async def _seed_form(rooms, courses, role, with_pointer, intro):
    form = await seed_home_form(classroom_count=rooms, course_count=courses)
    user_id = form["teacher_id"] if role == "teacher" else form["learner_id"]
    if intro != "none":
        await memberships.upsert_membership_record(
            user_id,
            status="active",
            source="invitation",
            effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            expires_at=datetime(2027, 12, 31, tzinfo=timezone.utc),
        )
        course = await _insert_course(
            teacher_id=form["teacher_id"],
            title="Home performance intro fixture",
            course_group_id=form["rooms"][0]["course_group_id"],
            group_position=courses,
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=7,
        )
        await _insert_lessons(course["id"], count=3)
        if intro == "locked":
            async with db.pool.connection() as conn:
                await conn.execute(
                    "SELECT id FROM app.canonical_create_course_enrollment(%s::uuid, %s::uuid, %s::uuid, 'intro', %s)",
                    (str(uuid4()), user_id, course["id"], _FrozenHomeDatetime.now(timezone.utc)),
                )
        lock = await intro_selection_state.read_intro_selection_lock(user_id=user_id)
        assert bool(lock["selection_locked"]) == (intro == "locked")
    if with_pointer:
        course_id = form["rooms"][0]["course_ids"][0]
        async with db.pool.connection() as conn:
            row = await (await conn.execute(
                "SELECT id::text FROM app.lessons WHERE course_id = %s::uuid ORDER BY position LIMIT 1",
                (course_id,),
            )).fetchone()
        await home.continue_learning_service.record_successful_lesson_view_open(
            user_id=user_id, course_id=course_id, lesson_id=row[0]
        )
    return form


@pytest.mark.parametrize("rooms,courses,role,with_pointer,intro", [
    (1, 4, "learner", False, "none"),
    (4, 4, "learner", False, "none"),
    (5, 2, "teacher", False, "none"),
    (1, 4, "learner", True, "none"),
    (1, 4, "learner", False, "open"),
    (1, 4, "learner", False, "locked"),
])
async def test_capture_seeded_home_service(monkeypatch, rooms, courses, role, with_pointer, intro):
    database_url = settings.database_url.unicode_string()
    require_loopback_database(database_url)
    key = f"{rooms}x{courses}:{role}:pointer={with_pointer}:intro={intro}"
    fixture_path = os.environ.get("AVELI_HOME_PERF_FIXTURES")
    fixtures = {}
    if fixture_path and Path(fixture_path).exists():
        fixtures = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
    if key not in fixtures:
        if fixture_path and os.environ.get("AVELI_HOME_PERF_SEED_ONLY") != "1":
            raise ValueError("Frozen Home fixture missing: run the explicit seed-only pass first")
        fixtures[key] = await _seed_form(rooms, courses, role, with_pointer, intro)
        if fixture_path:
            Path(fixture_path).write_text(json.dumps(fixtures, indent=2) + "\n", encoding="utf-8")
    form = fixtures[key]
    user_id = form["teacher_id"] if role == "teacher" else form["learner_id"]
    if os.environ.get("AVELI_HOME_PERF_SEED_ONLY") == "1":
        return
    if intro != "none":
        lock = await intro_selection_state.read_intro_selection_lock(user_id=user_id)
        assert bool(lock["selection_locked"]) == (intro == "locked")
    # The fixture's checkout hook issues a set_config + COMMIT. Exclude that
    # test-only work from measurement, not by disguising it as application SQL.
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    monkeypatch.setattr(home, "datetime", _FrozenHomeDatetime)
    monkeypatch.setattr(settings, "home_entry_view_observability_enabled", False)
    samples = int(os.environ.get("AVELI_HOME_PERF_SAMPLES", "5"))
    if not 1 <= samples <= 200:
        raise ValueError("Home local samples must be between 1 and 200")
    output = os.environ.get("AVELI_HOME_PERF_OUTPUT")
    label = os.environ.get("AVELI_HOME_PERF_LABEL", "unlabelled")
    # Warm imports and the pooled connection outside the measured window.
    await home.read_home_entry_view(user_id, subject_role=role)
    payload_hash = None
    for index in range(samples):
        capture = HomePerfCapture()
        with monkeypatch.context() as scoped:
            instrument_home_phases(capture, scoped, home)
            with capture.install(scoped, db.pool, database_url=database_url):
                payload = await home.read_home_entry_view(user_id, subject_role=role)
        encoded = payload.model_dump_json()
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        if payload_hash is None:
            payload_hash = digest
        assert digest == payload_hash, "unchanged seeded snapshot changed within measurement"
        assert len(payload.classrooms) == rooms
        if with_pointer:
            assert payload.continue_learning.status == "available"
        report = capture.report()
        assert report["counts"].get("failed_operations", 0) == 0
        assert report["counts"]["sql"] > 0
        row = {
            "format": "aveli_home_local_perf_v1",
            "label": label,
            "scenario": key,
            "environment": "disposable_loopback_fixture",
            "role": role,
            "rooms": rooms,
            "courses_per_room": courses,
            "continue_learning_pointer": with_pointer,
            "intro_catalogue": intro,
            "sample": index,
            "measurement": "full_service_excluding_auth_and_http",
            "clock": "2026-10-08T12:00:00Z (Home projection)",
            "test_session_checkout_sql": "disabled_after_seed",
            "payload_sha256_within_fixture": digest,
            "payload_counts": {
                "classrooms": len(payload.classrooms),
                "ongoing_courses": len(payload.ongoing_courses),
                "celestial_events": len(payload.celestial_timeline.events),
            },
            "effective_pool_max": settings.database_pool_max_size,
            **report,
        }
        if output:
            with Path(output).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
        print(f"[Home perf] {label} {role} {rooms}x{courses} n={index}: "
              f"{report['elapsed_ms']} ms {report['counts']} "
              f"driver={report['driver_commands']}")
