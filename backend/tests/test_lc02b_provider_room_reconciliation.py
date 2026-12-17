from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from psycopg.errors import RaiseException
import pytest

from app import db as app_db
from app.repositories import provider_room_mappings as room_mapping_repo
from app.repositories import provider_tokens as provider_token_repo
from app.services import classroom_provider_room_lifecycle_service as lifecycle_service
from app.services import classroom_provider_room_mapping_service as mapping_service
from app.services import livekit
from app.services import provider_room_reconciliation_service as reconciliation


pytestmark = pytest.mark.anyio("asyncio")


async def _seed_mapping(
    *,
    session_status: str,
    mapping_status: str,
    token_expires_at: datetime | None | object = ...,  # noqa: ANN401
    provider_name: str = "livekit",
) -> dict[str, Any]:
    """Seeds one mapping and its whole tree, under a caller-chosen provider.

    `provider_name` defaults to the real provider every other test in this file
    reconciles against. It exists so a test that must ask discovery a *global*
    question can own the namespace it asks about — see
    `test_lc02b_candidate_discovery_and_operational_summary_are_bounded`.
    """
    teacher_id = str(uuid4())
    course_group_id = str(uuid4())
    classroom_id = str(uuid4())
    gathering_id = str(uuid4())
    session_id = str(uuid4())
    mapping_id = str(uuid4())
    now = datetime.now(UTC)
    room_name = lifecycle_service._provider_room_name(  # noqa: SLF001
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    activity_key = mapping_service.live_activity_key(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    started_at = (
        now - timedelta(minutes=10)
        if session_status in {"live", "ended"}
        else None
    )
    ended_at = now - timedelta(minutes=1) if session_status == "ended" else None
    cancelled_at = now if session_status == "cancelled" else None

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.auth_subjects (
                    user_id, email, role, onboarding_state
                )
                values (%s::uuid, %s, 'teacher', 'completed')
                """,
                (teacher_id, f"lc02b-{teacher_id}@example.com"),
            )
            await cur.execute(
                """
                insert into app.course_families (id, name, teacher_id)
                values (%s::uuid, %s, %s::uuid)
                """,
                (course_group_id, f"LC-02B {course_group_id}", teacher_id),
            )
            await cur.execute(
                """
                insert into app.classrooms (
                    id, course_group_id, owner_subject_id,
                    created_by_subject_id, lifecycle_status
                )
                values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
                """,
                (classroom_id, course_group_id, teacher_id, teacher_id),
            )
            await cur.execute(
                """
                insert into app.classroom_schedules (
                    id, classroom_id, scheduled_start_at,
                    scheduled_end_at, schedule_status
                )
                values (%s::uuid, %s::uuid, %s, %s, 'scheduled')
                """,
                (
                    gathering_id,
                    classroom_id,
                    now - timedelta(hours=1),
                    now + timedelta(hours=1),
                ),
            )
            await cur.execute(
                """
                insert into app.classroom_sessions (
                    id, classroom_id, schedule_id, lifecycle_status,
                    started_at, ended_at, cancelled_at
                )
                values (%s::uuid, %s::uuid, %s::uuid, %s, %s, %s, %s)
                """,
                (
                    session_id,
                    classroom_id,
                    gathering_id,
                    session_status,
                    started_at,
                    ended_at,
                    cancelled_at,
                ),
            )
            await cur.execute(
                """
                insert into app.provider_room_mappings (
                    id, provider_name, classroom_id,
                    backend_live_activity_key, provider_room_id,
                    provider_room_name, mapping_status, idempotency_key,
                    ended_at
                )
                values (
                    %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s,
                    case when %s in ('ending', 'ended') then %s else null end
                )
                """,
                (
                    mapping_id,
                    provider_name,
                    classroom_id,
                    activity_key,
                    f"RM_{uuid4().hex}",
                    room_name,
                    mapping_status,
                    f"lc02b-{uuid4()}",
                    mapping_status,
                    now,
                ),
            )
            if token_expires_at is not ...:
                await cur.execute(
                    """
                    insert into app.provider_token_evidence (
                        room_mapping_id, provider_name, classroom_id, subject_id,
                        token_event_type, token_result, role_claim,
                        token_expires_at, token_fingerprint_hash,
                        authority_sources
                    )
                    values (
                        %s::uuid, %s, %s::uuid, %s::uuid,
                        'issued', 'allowed', 'host', %s,
                        %s, '["provider_token_authority"]'::jsonb
                    )
                    """,
                    (
                        mapping_id,
                        provider_name,
                        classroom_id,
                        teacher_id,
                        token_expires_at,
                        f"sha256-{uuid4().hex}",
                    ),
                )
        await conn.commit()

    rows = await room_mapping_repo.list_room_mappings_for_live_activity(
        provider_name=provider_name,
        classroom_id=classroom_id,
        backend_live_activity_key=activity_key,
        mapping_statuses=(mapping_status,),
    )
    assert len(rows) == 1
    return {
        "provider_name": provider_name,
        "teacher_id": teacher_id,
        "classroom_id": classroom_id,
        "gathering_id": gathering_id,
        "session_id": session_id,
        "mapping_id": mapping_id,
        "room_name": room_name,
        "candidate": rows[0],
    }


async def _snapshot(ids: dict[str, Any]) -> dict[str, Any]:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select mapping_status, evidence_metadata
                from app.provider_room_mappings
                where id = %s::uuid
                """,
                (ids["mapping_id"],),
            )
            mapping_status, evidence_metadata = await cur.fetchone()
            await cur.execute(
                """
                select lifecycle_status
                from app.classroom_sessions
                where id = %s::uuid
                """,
                (ids["session_id"],),
            )
            (session_status,) = await cur.fetchone()
            await cur.execute(
                """
                select
                    (select count(*) from app.provider_runtime_evidence
                     where room_mapping_id = %s::uuid),
                    (select count(*) from app.provider_failure_evidence
                     where room_mapping_id = %s::uuid),
                    (select count(*) from app.provider_cleanup_evidence
                     where room_mapping_id = %s::uuid),
                    (select count(*) from app.provider_evidence_audit_events
                     where room_mapping_id = %s::uuid)
                """,
                (ids["mapping_id"],) * 4,
            )
            runtime_count, failure_count, cleanup_count, audit_count = (
                await cur.fetchone()
            )
    return {
        "mapping_status": mapping_status,
        "mapping_metadata": evidence_metadata,
        "session_status": session_status,
        "runtime_count": runtime_count,
        "failure_count": failure_count,
        "cleanup_count": cleanup_count,
        "audit_count": audit_count,
    }


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (
            livekit.LiveKitRESTError(
                "provider_timeout", failure_class="timeout"
            ),
            "retryable",
        ),
        (
            livekit.LiveKitRESTError(
                "provider_configuration", failure_class="configuration"
            ),
            "permanent",
        ),
        (
            reconciliation.ProviderRoomReconciliationIntegrityError(
                "mapping_identity_invalid"
            ),
            "integrity_invalid",
        ),
        (
            livekit.LiveKitRESTError(
                "provider_response_unknown", failure_class="operator_review"
            ),
            "operator_review",
        ),
    ],
)
async def test_lc02b_failure_classes_are_deterministic(
    exc: BaseException,
    expected: str,
) -> None:
    result = reconciliation.classify_provider_room_reconciliation_failure(
        exc,
        attempt_number=1,
        evaluated_at=datetime.now(UTC),
        policy=reconciliation.ProviderRoomReconciliationPolicy(),
    )
    assert result.failure_class == expected

    exhausted = reconciliation.classify_provider_room_reconciliation_failure(
        livekit.LiveKitRESTError("provider_timeout", failure_class="timeout"),
        attempt_number=2,
        evaluated_at=datetime.now(UTC),
        policy=reconciliation.ProviderRoomReconciliationPolicy(max_attempts=2),
    )
    assert exhausted.failure_class == "exhausted"


async def test_lc02b_active_live_recreates_deterministic_room_without_lifecycle_write(
) -> None:
    ids = await _seed_mapping(session_status="live", mapping_status="active")
    create_names: list[str] = []

    async def create_room(name: str, **kwargs: Any):
        del kwargs
        create_names.append(name)
        return livekit.LiveKitRoomTransportResult(
            provider_room_id=f"RM_{uuid4().hex}",
            provider_room_name=name,
            provider_status="created",
        )

    service = reconciliation.ProviderRoomReconciliationService(
        create_room=create_room
    )
    first = await service.reconcile_candidate(ids["candidate"])
    second = await service.reconcile_candidate(ids["candidate"])

    assert first.candidate_class == "active_live_transport"
    assert second.outcome == "succeeded"
    assert create_names == [ids["room_name"], ids["room_name"]]
    snapshot = await _snapshot(ids)
    assert snapshot["mapping_status"] == "active"
    assert snapshot["session_status"] == "live"
    assert snapshot["runtime_count"] == 2
    assert snapshot["failure_count"] == 0
    assert snapshot["mapping_metadata"]["canonical_lifecycle_mutation"] is False


async def test_lc02b_legacy_terminal_and_provider_absence_converge_via_ending(
) -> None:
    ids = await _seed_mapping(session_status="ended", mapping_status="active")
    delete_names: list[str] = []

    async def delete_room(name: str, **kwargs: Any):
        del kwargs
        delete_names.append(name)
        return livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="not_found",
            already_closed=True,
        )

    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    legacy = await service.reconcile_candidate(ids["candidate"])
    final = await service.reconcile_candidate(ids["candidate"])

    assert legacy.candidate_class == "legacy_terminal_cleanup"
    assert legacy.mapping_status_after == "ending"
    assert final.candidate_class == "ending_final_cleanup"
    assert final.mapping_status_after == "ended"
    assert delete_names == [ids["room_name"], ids["room_name"]]
    snapshot = await _snapshot(ids)
    assert snapshot["mapping_status"] == "ended"
    assert snapshot["session_status"] == "ended"
    assert snapshot["cleanup_count"] == 2


async def test_lc02b_token_horizon_blocks_then_allows_final_cleanup() -> None:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=5)
    ids = await _seed_mapping(
        session_status="ended",
        mapping_status="ending",
        token_expires_at=expires_at,
    )
    delete_names: list[str] = []

    async def delete_room(name: str, **kwargs: Any):
        del kwargs
        delete_names.append(name)
        return livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="ended",
        )

    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    pending = await service.reconcile_candidate(
        ids["candidate"], evaluated_at=now
    )
    deferred = await service.reconcile_candidate(
        ids["candidate"], evaluated_at=now + timedelta(minutes=1)
    )
    completed = await service.reconcile_candidate(
        ids["candidate"], evaluated_at=expires_at + timedelta(seconds=1)
    )

    assert pending.candidate_class == "ending_token_horizon"
    assert pending.mapping_status_after == "ending"
    assert deferred.outcome == "deferred"
    assert completed.candidate_class == "ending_final_cleanup"
    assert completed.mapping_status_after == "ended"
    assert delete_names == [ids["room_name"], ids["room_name"]]


async def test_lc02b_ambiguous_token_horizon_retains_operator_review_obligation(
) -> None:
    ids = await _seed_mapping(
        session_status="ended",
        mapping_status="ending",
        token_expires_at=None,
    )
    delete_calls = 0

    async def delete_room(name: str, **kwargs: Any):
        nonlocal delete_calls
        del name, kwargs
        delete_calls += 1
        raise AssertionError("ambiguous horizon must fail before provider deletion")

    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    result = await service.reconcile_candidate(ids["candidate"])

    assert result.failure_class == "operator_review"
    assert result.mapping_status_after == "ending"
    assert delete_calls == 0
    snapshot = await _snapshot(ids)
    assert snapshot["mapping_status"] == "ending"
    assert snapshot["failure_count"] == 1


async def test_lc02b_retry_scheduling_then_exhaustion_is_append_only() -> None:
    now = datetime.now(UTC)
    ids = await _seed_mapping(session_status="ended", mapping_status="ending")
    delete_calls = 0

    async def delete_room(name: str, **kwargs: Any):
        nonlocal delete_calls
        del name, kwargs
        delete_calls += 1
        raise livekit.LiveKitRESTError(
            "livekit_provider_timeout",
            failure_class="timeout",
        )

    policy = reconciliation.ProviderRoomReconciliationPolicy(
        max_attempts=2,
        retry_base_seconds=30,
        retry_max_seconds=30,
    )
    service = reconciliation.ProviderRoomReconciliationService(
        policy=policy,
        delete_room=delete_room,
    )
    retry = await service.reconcile_candidate(ids["candidate"], evaluated_at=now)
    deferred = await service.reconcile_candidate(
        ids["candidate"], evaluated_at=now + timedelta(seconds=1)
    )
    exhausted = await service.reconcile_candidate(
        ids["candidate"], evaluated_at=now + timedelta(seconds=31)
    )

    assert retry.outcome == "retry_scheduled"
    assert retry.failure_class == "retryable"
    assert deferred.outcome == "deferred"
    assert exhausted.failure_class == "exhausted"
    assert exhausted.mapping_status_after == "failed"
    assert delete_calls == 2
    snapshot = await _snapshot(ids)
    assert snapshot["failure_count"] == 2
    assert snapshot["cleanup_count"] == 2
    assert snapshot["audit_count"] == 2

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            with pytest.raises(RaiseException, match="append-only evidence"):
                await cur.execute(
                    """
                    update app.provider_failure_evidence
                    set failure_code = 'mutation_forbidden'
                    where room_mapping_id = %s::uuid
                    """,
                    (ids["mapping_id"],),
                )
        await conn.rollback()


async def test_lc02b_permanent_cleanup_failure_marks_only_mapping_failed() -> None:
    ids = await _seed_mapping(session_status="cancelled", mapping_status="ending")

    async def delete_room(name: str, **kwargs: Any):
        del name, kwargs
        raise livekit.LiveKitRESTError(
            "livekit_provider_room_shutdown_failed",
            status_code=400,
            failure_class="provider_response",
        )

    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    result = await service.reconcile_candidate(ids["candidate"])

    assert result.failure_class == "permanent"
    assert result.mapping_status_after == "failed"
    snapshot = await _snapshot(ids)
    assert snapshot["mapping_status"] == "failed"
    assert snapshot["session_status"] == "cancelled"


async def test_lc02b_returned_identity_mismatch_fails_integrity_closed() -> None:
    ids = await _seed_mapping(session_status="live", mapping_status="active")

    async def create_room(name: str, **kwargs: Any):
        del name, kwargs
        return livekit.LiveKitRoomTransportResult(
            provider_room_id=f"RM_{uuid4().hex}",
            provider_room_name="wrong-room",
            provider_status="created",
        )

    service = reconciliation.ProviderRoomReconciliationService(
        create_room=create_room
    )
    result = await service.reconcile_candidate(ids["candidate"])

    assert result.failure_class == "integrity_invalid"
    assert result.mapping_status_after == "active"
    snapshot = await _snapshot(ids)
    assert snapshot["mapping_status"] == "active"
    assert snapshot["session_status"] == "live"


async def test_lc02b_concurrent_final_cleanup_has_one_cas_winner() -> None:
    ids = await _seed_mapping(session_status="ended", mapping_status="ending")
    delete_calls = 0

    async def delete_room(name: str, **kwargs: Any):
        nonlocal delete_calls
        del kwargs
        delete_calls += 1
        await asyncio.sleep(0.01)
        return livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="ended",
        )

    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    first, second = await asyncio.gather(
        service.reconcile_candidate(ids["candidate"]),
        service.reconcile_candidate(ids["candidate"]),
    )

    assert {first.outcome, second.outcome} == {"completed", "stale"}
    assert delete_calls == 1
    assert (await _snapshot(ids))["mapping_status"] == "ended"


async def test_lc02b_cas_loss_after_provider_effect_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _seed_mapping(session_status="ended", mapping_status="ending")

    async def delete_room(name: str, **kwargs: Any):
        del kwargs
        return livekit.LiveKitRoomShutdownResult(
            provider_room_name=name,
            provider_status="ended",
        )

    async def lose_cas(**kwargs: Any):
        del kwargs
        return None

    monkeypatch.setattr(
        room_mapping_repo,
        "compare_and_set_room_mapping_status",
        lose_cas,
    )
    service = reconciliation.ProviderRoomReconciliationService(
        delete_room=delete_room
    )
    result = await service.reconcile_candidate(ids["candidate"])

    assert result.failure_class == "integrity_invalid"
    assert result.reason_code == "provider_room_mapping_cas_lost"
    assert result.provider_effect_observed is True
    assert (await _snapshot(ids))["mapping_status"] == "ending"


async def test_lc02b_candidate_discovery_and_operational_summary_are_bounded() -> None:
    owned_provider = f"lc02b-{uuid4()}"
    first = await _seed_mapping(
        session_status="live",
        mapping_status="active",
        provider_name=owned_provider,
    )
    second = await _seed_mapping(
        session_status="live",
        mapping_status="active",
        provider_name=owned_provider,
    )

    candidates = await room_mapping_repo.list_room_mapping_reconciliation_candidates(
        provider_name=owned_provider,
        limit=100,
        eligible_at=datetime.now(UTC),
    )
    assert {str(candidate["id"]) for candidate in candidates} == {
        first["mapping_id"],
        second["mapping_id"],
    }

    bounded = await room_mapping_repo.list_room_mapping_reconciliation_candidates(
        provider_name=owned_provider,
        limit=1,
        eligible_at=datetime.now(UTC),
    )
    assert len(bounded) == 1
    assert str(bounded[0]["id"]) in {first["mapping_id"], second["mapping_id"]}

    await _seed_mapping(session_status="live", mapping_status="active")
    summary = (
        await reconciliation.read_provider_room_reconciliation_operational_summary()
    )
    assert summary.active_count >= 1
    assert summary.runtime_enabled is False
    assert summary.worker_present is False
    assert summary.health == "available"


async def test_read_room_mapping_token_horizon_uses_exact_existing_evidence() -> None:
    now = datetime.now(UTC)
    ids = await _seed_mapping(
        session_status="ended",
        mapping_status="ending",
        token_expires_at=now + timedelta(minutes=2),
    )
    pending = await provider_token_repo.read_room_mapping_token_horizon(
        room_mapping_id=ids["mapping_id"],
        provider_name="livekit",
        maximum_token_ttl_seconds=600,
        evaluated_at=now,
    )
    satisfied = await provider_token_repo.read_room_mapping_token_horizon(
        room_mapping_id=ids["mapping_id"],
        provider_name="livekit",
        maximum_token_ttl_seconds=600,
        evaluated_at=now + timedelta(minutes=3),
    )

    assert pending["status"] == "pending"
    assert pending["accepted_token_count"] == 1
    assert satisfied["status"] == "satisfied"
