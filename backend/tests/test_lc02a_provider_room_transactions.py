from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from app import db as app_db
from app import schemas
from app.repositories import classrooms as classrooms_repo
from app.services import classroom_provider_room_lifecycle_service as lifecycle_service
from app.services import classroom_provider_room_mapping_service as mapping_service
from app.services import studio_classroom_service


pytestmark = pytest.mark.anyio("asyncio")


async def _seed_classroom(*, session_status: str) -> dict[str, str]:
    teacher_id = str(uuid4())
    course_group_id = str(uuid4())
    classroom_id = str(uuid4())
    schedule_id = str(uuid4())
    session_id = str(uuid4())
    now = datetime.now(UTC)
    started_at = now - timedelta(minutes=5) if session_status == "live" else None

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    insert into app.auth_subjects (
                        user_id,
                        email,
                        role,
                        onboarding_state
                    )
                    values (%s::uuid, %s, 'teacher', 'completed')
                    """,
                    (teacher_id, f"lc02a-{teacher_id}@example.com"),
                )
                await cur.execute(
                    """
                    insert into app.course_families (id, name, teacher_id)
                    values (%s::uuid, %s, %s::uuid)
                    """,
                    (course_group_id, f"LC-02A {course_group_id}", teacher_id),
                )
                await cur.execute(
                    """
                    insert into app.classrooms (
                        id,
                        course_group_id,
                        owner_subject_id,
                        created_by_subject_id,
                        lifecycle_status
                    )
                    values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
                    """,
                    (classroom_id, course_group_id, teacher_id, teacher_id),
                )
                await cur.execute(
                    """
                    insert into app.classroom_schedules (
                        id,
                        classroom_id,
                        scheduled_start_at,
                        scheduled_end_at,
                        schedule_status
                    )
                    values (%s::uuid, %s::uuid, %s, %s, 'scheduled')
                    """,
                    (
                        schedule_id,
                        classroom_id,
                        now - timedelta(hours=1),
                        now + timedelta(hours=1),
                    ),
                )
                await cur.execute(
                    """
                    insert into app.gatherings (
                        id,
                        teacher_subject_id,
                        title,
                        scheduled_start_at,
                        scheduled_end_at,
                        lifecycle_status,
                        visibility_status,
                        request_id,
                        request_fingerprint,
                        created_by_subject_id
                    )
                    values (%s::uuid, %s::uuid, %s, %s, %s,
                            'scheduled', 'visible', %s, %s, %s::uuid)
                    """,
                    (
                        schedule_id,
                        teacher_id,
                        "Samling",
                        now - timedelta(hours=1),
                        now + timedelta(hours=1),
                        f"lc02a:{schedule_id}",
                        hashlib.sha256(schedule_id.encode("utf-8")).hexdigest(),
                        teacher_id,
                    ),
                )
                await cur.execute(
                    """
                    insert into app.classroom_sessions (
                        id,
                        classroom_id,
                        schedule_id,
                        lifecycle_status,
                        started_at
                    )
                    values (%s::uuid, %s::uuid, %s::uuid, %s, %s)
                    """,
                    (
                        session_id,
                        classroom_id,
                        schedule_id,
                        session_status,
                        started_at,
                    ),
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return {
        "teacher_id": teacher_id,
        "course_group_id": course_group_id,
        "classroom_id": classroom_id,
        "gathering_id": schedule_id,
        "session_id": session_id,
    }


async def _snapshot(ids: dict[str, str], *, request_id: str) -> dict[str, Any]:
    activity_key = mapping_service.live_activity_key(
        classroom_id=ids["classroom_id"],
        gathering_id=ids["gathering_id"],
    )
    async with await psycopg.AsyncConnection.connect(app_db.pool.conninfo) as observer:
        async with observer.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                select lifecycle_status
                  from app.classroom_sessions
                 where id = %s::uuid
                """,
                (ids["session_id"],),
            )
            session = await cur.fetchone()
            await cur.execute(
                """
                select
                    count(*)::int as mapping_count,
                    min(mapping_status) as mapping_status
                  from app.provider_room_mappings
                 where provider_name = 'livekit'
                   and backend_live_activity_key = %s
                """,
                (activity_key,),
            )
            mapping = await cur.fetchone()
            await cur.execute(
                """
                select count(*)::int as evidence_count
                  from app.provider_runtime_evidence as evidence
                  join app.provider_room_mappings as mapping
                    on mapping.id = evidence.room_mapping_id
                 where mapping.backend_live_activity_key = %s
                """,
                (activity_key,),
            )
            runtime = await cur.fetchone()
            await cur.execute(
                """
                select count(*)::int as cleanup_count
                  from app.provider_cleanup_evidence as evidence
                  join app.provider_room_mappings as mapping
                    on mapping.id = evidence.room_mapping_id
                 where mapping.backend_live_activity_key = %s
                """,
                (activity_key,),
            )
            cleanup = await cur.fetchone()
            await cur.execute(
                """
                select count(*)::int as event_count
                  from app.classroom_session_events
                 where session_id = %s::uuid
                   and request_id = %s
                """,
                (ids["session_id"], request_id),
            )
            event = await cur.fetchone()
    return {
        "session_status": session["lifecycle_status"],
        "mapping_count": mapping["mapping_count"],
        "mapping_status": mapping["mapping_status"],
        "runtime_count": runtime["evidence_count"],
        "cleanup_count": cleanup["cleanup_count"],
        "event_count": event["event_count"],
    }


async def test_lc02a_start_writes_are_invisible_then_absent_after_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _seed_classroom(session_status="draft")
    request_id = f"lc02a-start-rollback-{uuid4()}"

    async def fake_create_room(name: str, **kwargs):
        del kwargs
        return lifecycle_service.livekit.LiveKitRoomTransportResult(
            provider_room_id=f"RM_{uuid4().hex}",
            provider_room_name=name,
            provider_status="created",
        )

    monkeypatch.setattr(lifecycle_service.livekit, "create_room", fake_create_room)

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        decision = await lifecycle_service.create_provider_room_for_live(
            classroom_id=ids["classroom_id"],
            gathering_id=ids["gathering_id"],
            authorized_live_state="opening",
            conn=conn,
        )
        await classrooms_repo.update_session_lifecycle_state(
            session_id=ids["session_id"],
            lifecycle_status="live",
            conn=conn,
        )
        await classrooms_repo.append_session_lifecycle_event(
            session_id=ids["session_id"],
            classroom_id=ids["classroom_id"],
            event_type="correction_recorded",
            previous_lifecycle_status="draft",
            next_lifecycle_status="live",
            actor_subject_id=ids["teacher_id"],
            reason_code="teacher_live_start",
            request_id=request_id,
            conn=conn,
        )

        assert decision.provider_effect_observed is True
        assert await _snapshot(ids, request_id=request_id) == {
            "session_status": "draft",
            "mapping_count": 0,
            "mapping_status": None,
            "runtime_count": 0,
            "cleanup_count": 0,
            "event_count": 0,
        }
        await conn.rollback()

    assert await _snapshot(ids, request_id=request_id) == {
        "session_status": "draft",
        "mapping_count": 0,
        "mapping_status": None,
        "runtime_count": 0,
        "cleanup_count": 0,
        "event_count": 0,
    }


@pytest.mark.parametrize("commit", [False, True])
async def test_lc02a_end_obligation_rolls_back_or_commits_as_one_boundary(
    commit: bool,
) -> None:
    ids = await _seed_classroom(session_status="live")
    request_id = f"lc02a-end-{'commit' if commit else 'rollback'}-{uuid4()}"
    room_name = lifecycle_service._provider_room_name(
        classroom_id=ids["classroom_id"],
        gathering_id=ids["gathering_id"],
    )
    activity_key = mapping_service.live_activity_key(
        classroom_id=ids["classroom_id"],
        gathering_id=ids["gathering_id"],
    )

    async with app_db.pool.connection() as setup_conn:  # type: ignore[attr-defined]
        async with setup_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.provider_room_mappings (
                    provider_name,
                    classroom_id,
                    backend_live_activity_key,
                    provider_room_id,
                    provider_room_name,
                    mapping_status,
                    idempotency_key
                )
                values ('livekit', %s::uuid, %s, %s, %s, 'active', %s)
                """,
                (
                    ids["classroom_id"],
                    activity_key,
                    f"RM_{uuid4().hex}",
                    room_name,
                    f"lc02a-end-{uuid4()}",
                ),
            )
        await setup_conn.commit()

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        await lifecycle_service.prepare_provider_room_shutdown_for_live(
            classroom_id=ids["classroom_id"],
            gathering_id=ids["gathering_id"],
            reason_code="teacher_live_end",
            authorized_live_state="live",
            conn=conn,
        )
        await classrooms_repo.update_session_lifecycle_state(
            session_id=ids["session_id"],
            lifecycle_status="ended",
            conn=conn,
        )
        await classrooms_repo.append_session_lifecycle_event(
            session_id=ids["session_id"],
            classroom_id=ids["classroom_id"],
            event_type="ended",
            previous_lifecycle_status="live",
            next_lifecycle_status="ended",
            actor_subject_id=ids["teacher_id"],
            reason_code="teacher_live_end",
            request_id=request_id,
            conn=conn,
        )

        before = await _snapshot(ids, request_id=request_id)
        assert before["session_status"] == "live"
        assert before["mapping_status"] == "active"
        assert before["cleanup_count"] == 0
        assert before["event_count"] == 0
        if commit:
            await conn.commit()
        else:
            await conn.rollback()

    after = await _snapshot(ids, request_id=request_id)
    if commit:
        assert after["session_status"] == "ended"
        assert after["mapping_status"] == "ending"
        assert after["cleanup_count"] == 1
        assert after["event_count"] == 1
    else:
        assert after["session_status"] == "live"
        assert after["mapping_status"] == "active"
        assert after["cleanup_count"] == 0
        assert after["event_count"] == 0


async def test_lc02a_concurrent_duplicate_start_serializes_to_one_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _seed_classroom(session_status="draft")
    request_id = f"lc02a-concurrent-start-{uuid4()}"
    create_calls: list[str] = []

    async def fake_teacher_guard(**kwargs):  # noqa: ANN003
        return {
            "id": kwargs["course_group_id"],
            "teacher_id": kwargs["teacher_id"],
        }

    async def fake_create_room(name: str, **kwargs):
        del kwargs
        create_calls.append(name)
        return lifecycle_service.livekit.LiveKitRoomTransportResult(
            provider_room_id=f"RM_{uuid4().hex}",
            provider_room_name=name,
            provider_status="created",
        )

    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_guard,
    )
    monkeypatch.setattr(lifecycle_service.livekit, "create_room", fake_create_room)

    payload = schemas.StudioClassroomLiveLifecycleActionRequest(
        request_id=request_id,
        reason_code="teacher_live_start",
    )
    first, second = await asyncio.gather(
        studio_classroom_service.start_live(
            ids["classroom_id"],
            ids["gathering_id"],
            payload,
            teacher_id=ids["teacher_id"],
        ),
        studio_classroom_service.start_live(
            ids["classroom_id"],
            ids["gathering_id"],
            payload,
            teacher_id=ids["teacher_id"],
        ),
    )

    assert first.live_state.state == "live"
    assert second.live_state.state == "live"
    assert len(create_calls) == 1
    snapshot = await _snapshot(ids, request_id=request_id)
    assert snapshot["session_status"] == "live"
    assert snapshot["mapping_count"] == 1
    assert snapshot["mapping_status"] == "active"
    assert snapshot["runtime_count"] == 1
    assert snapshot["event_count"] == 1
