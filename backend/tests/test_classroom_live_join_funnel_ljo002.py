
from __future__ import annotations

import logging

import pytest

from app import auth
from app.main import app
from app.services import classroom_join_funnel_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "33333333-3333-3333-3333-333333333333"
USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_USER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

FUNNEL_ROUTE = f"/classrooms/{CLASSROOM_ID}/live/join-funnel"


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_app_entry(user_id: str = USER_ID, role: str = "teacher") -> None:
    async def fake_require_app_entry() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": role,
        }

    app.dependency_overrides[auth.require_app_entry] = fake_require_app_entry


def _join_requested(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "funnel_event": "join_requested",
        "audience": "teacher",
        "attempt_id": "attempt-1",
        "gathering_id": GATHERING_ID,
        "live_state": "live",
        "can_join_live": True,
    }
    payload.update(overrides)
    return payload


async def test_join_blocked_edge_is_accepted(async_client, caplog):
    _override_app_entry()

    with caplog.at_level(logging.INFO):
        response = await async_client.post(
            FUNNEL_ROUTE,
            json=_join_requested(
                funnel_event="join_blocked",
                failure_reason_code=(
                    "live_classroom_join.live_state_not_eligible:scheduled"
                ),
            ),
        )

    assert response.status_code == 200, response.text
    assert response.json() == {"recorded": True}

    record = _funnel_record(caplog)
    assert record["event_type"] == "join_blocked"
    # Client-reported, operator-only, non-canonical — unchanged by the new edge.
    assert record["durable_evidence_written"] is False
    assert record["provider_authority"] is False


async def test_join_requested_edge_is_recorded(async_client, caplog):
    _override_app_entry()

    with caplog.at_level(logging.INFO):
        response = await async_client.post(FUNNEL_ROUTE, json=_join_requested())

    assert response.status_code == 200
    assert response.json() == {"recorded": True}

    record = _funnel_record(caplog)
    assert record["event_type"] == "join_requested"
    assert record["result"] == "started"
    assert record["audience"] == "teacher"
    assert record["attempt_id"] == "attempt-1"
    assert record["gathering_id"] == GATHERING_ID
    assert record["durable_evidence_written"] is False
    assert record["provider_authority"] is False
    assert record["client_reported"] is True


async def test_terminal_failure_edge_carries_the_recovery_kind(async_client, caplog):
    _override_app_entry()

    with caplog.at_level(logging.INFO):
        response = await async_client.post(
            FUNNEL_ROUTE,
            json=_join_requested(
                funnel_event="runtime_failed",
                failure_reason_code="live_classroom_join.runtime_failed",
                failure_kind="runtimeException",
                failure_class="StateError",
                duration_ms=1240,
            ),
        )

    assert response.status_code == 200
    record = _funnel_record(caplog)
    assert record["event_type"] == "runtime_failed"
    assert record["result"] == "failure"
    assert record["failure_kind"] == "runtimeException"
    assert record["failure_reason_code"] == "live_classroom_join.runtime_failed"
    assert record["duration_ms"] == 1240


async def test_identity_comes_from_the_request_not_the_body(async_client, caplog):
    """The whole funnel is worthless if a client can report someone else's."""
    _override_app_entry(user_id=USER_ID)

    with caplog.at_level(logging.INFO):
        response = await async_client.post(
            FUNNEL_ROUTE,
            json=_join_requested(subject_id=OTHER_USER_ID),
        )

    # subject_id is not part of the closed field set at all.
    assert response.status_code == 422

    _override_app_entry(user_id=USER_ID)
    with caplog.at_level(logging.INFO):
        await async_client.post(FUNNEL_ROUTE, json=_join_requested())

    record = _funnel_record(caplog)
    assert record["subject_id"] == USER_ID
    assert record["classroom_id"] == CLASSROOM_ID


@pytest.mark.parametrize(
    "forbidden",
    [
        {"token": "eyJhbGciOi.secret.value"},
        {"email": "teacher@example.com"},
        {"provider_secret": "livekit-secret"},
    ],
)
async def test_unknown_fields_are_refused(async_client, forbidden):
    _override_app_entry()

    response = await async_client.post(FUNNEL_ROUTE, json=_join_requested(**forbidden))

    assert response.status_code == 422


async def test_malformed_values_are_refused(async_client):
    _override_app_entry()

    for payload in (
        _join_requested(funnel_event="something_else"),
        _join_requested(audience="operator"),
        _join_requested(attempt_id="attempt with spaces"),
        _join_requested(failure_reason_code="reason;drop table"),
        _join_requested(duration_ms=-1),
        _join_requested(gathering_id="not-a-uuid"),
    ):
        response = await async_client.post(FUNNEL_ROUTE, json=payload)
        assert response.status_code == 422, payload


async def test_terminal_edges_require_their_descriptor(async_client):
    _override_app_entry()

    denied_without_status = _join_requested(funnel_event="token_denied")
    assert (
        await async_client.post(FUNNEL_ROUTE, json=denied_without_status)
    ).status_code == 422

    failed_without_descriptor = _join_requested(funnel_event="runtime_failed")
    assert (
        await async_client.post(FUNNEL_ROUTE, json=failed_without_descriptor)
    ).status_code == 422

    denied_with_status = _join_requested(
        funnel_event="token_denied", http_status_class="4xx"
    )
    assert (
        await async_client.post(FUNNEL_ROUTE, json=denied_with_status)
    ).status_code == 200


async def test_ingest_failure_never_reaches_the_teacher(async_client, monkeypatch):
    _override_app_entry()

    def explode(**_: object) -> None:
        raise RuntimeError("sink unavailable")

    monkeypatch.setattr(
        classroom_join_funnel_service, "record_join_funnel_event", explode
    )

    response = await async_client.post(FUNNEL_ROUTE, json=_join_requested())

    assert response.status_code == 200
    assert response.json() == {"recorded": True}


async def test_unauthenticated_access_is_refused(async_client):
    response = await async_client.post(FUNNEL_ROUTE, json=_join_requested())

    assert response.status_code in (401, 403)


async def test_stage_one_writes_no_durable_evidence():
    """Stage 2 is unauthorized; the service must not touch the database."""
    source = classroom_join_funnel_service.record_join_funnel_event.__module__
    module = __import__(source, fromlist=["*"])

    assert not hasattr(module, "pool")
    assert "provider_token_evidence" not in open(module.__file__).read()


def _funnel_record(caplog) -> dict[str, object]:
    records = [
        record
        for record in caplog.records
        if hasattr(record, "classroom_live_join_funnel")
    ]
    assert records, "no funnel log record emitted"
    payload = records[-1].classroom_live_join_funnel
    assert isinstance(payload, dict)
    return payload
