from __future__ import annotations

from datetime import datetime, timezone
import inspect
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import (
    classroom_notification_intent_service,
    classroom_projection_service,
    notification_service,
)


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
LEARNER_ONE_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
LEARNER_TWO_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "22222222-2222-2222-2222-222222222222"
INTENT_ID = "33333333-3333-3333-3333-333333333333"
CREATED_AT = datetime(2026, 7, 2, 14, 0, tzinfo=timezone.utc)


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeConn":
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _teacher_access() -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": None,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=schemas.ClassroomAccessDecision(
            allowed=True,
            role="teacher",
            reason_code="teacher_course_family_owner",
            authority_source="teacher_rights_course_family_ownership",
        ),
        authorized_courses=[],
    )


def _intent_row(
    *,
    status: str = "pending",
    audience_count: int = 0,
    notification_count: int = 0,
    delivery_count: int = 0,
    reason_code: str | None = None,
) -> dict[str, object]:
    return {
        "intent_id": INTENT_ID,
        "classroom_id": CLASSROOM_ID,
        "teacher_subject_id": TEACHER_ID,
        "intent_type": "manual_message",
        "intent_status": status,
        "title": "Meddelande från klassrummet",
        "message": "Vi samlas i stillhet.",
        "source_entity_type": "manual",
        "source_entity_id": None,
        "request_id": "notify-1",
        "request_fingerprint": "fingerprint",
        "dedup_key": "dedup-key",
        "audience_count": audience_count,
        "notification_count": notification_count,
        "delivery_count": delivery_count,
        "preference_evaluation_status": "evaluated",
        "rate_limit_key": "rate-limit-key",
        "rate_limit_status": "not_limited",
        "reason_code": reason_code,
        "audit_metadata": {},
        "queued_at": CREATED_AT if status == "queued" else None,
        "delivered_at": None,
        "cancelled_at": CREATED_AT if status == "cancelled" else None,
        "unavailable_at": CREATED_AT if status == "unavailable" else None,
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }


def _install_notification_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    audience: list[str] | None = None,
    recent_intent_count: int = 0,
) -> tuple[_FakePool, dict[str, object]]:
    fake_pool = _FakePool()
    state: dict[str, object] = {
        "intent": None,
        "events": [],
        "notifications": [],
        "communications": [],
    }
    audience_ids = audience if audience is not None else [LEARNER_ONE_ID, LEARNER_TWO_ID]

    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        assert args == (CLASSROOM_ID,)
        assert kwargs["user_id"] == TEACHER_ID
        assert kwargs["subject_role"] == "teacher"
        return _teacher_access()

    async def fake_list_intents_for_classroom(**kwargs):  # noqa: ANN003
        assert kwargs["classroom_id"] == CLASSROOM_ID
        intent = state["intent"]
        return [] if intent is None else [intent]

    async def fake_get_intent_by_request_id(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return None

    async def fake_list_audience(**kwargs):  # noqa: ANN003
        assert kwargs["classroom_id"] == CLASSROOM_ID
        assert kwargs["conn"] is fake_pool.conn
        return list(audience_ids)

    async def fake_count_recent(**kwargs):  # noqa: ANN003
        assert kwargs["classroom_id"] == CLASSROOM_ID
        assert kwargs["teacher_subject_id"] == TEACHER_ID
        assert kwargs["window_seconds"] > 0
        assert kwargs["conn"] is fake_pool.conn
        return recent_intent_count

    async def fake_create_intent(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        row = _intent_row(
            status=kwargs["intent_status"],
            audience_count=kwargs["audience_count"],
            notification_count=kwargs["notification_count"],
            delivery_count=kwargs["delivery_count"],
            reason_code=kwargs["reason_code"],
        )
        row["request_fingerprint"] = kwargs["request_fingerprint"]
        row["dedup_key"] = kwargs["dedup_key"]
        row["rate_limit_status"] = kwargs["rate_limit_status"]
        state["intent"] = row
        return row

    async def fake_update_intent_status(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        row = dict(state["intent"])  # type: ignore[arg-type]
        row["intent_status"] = kwargs["intent_status"]
        row["audience_count"] = kwargs["audience_count"]
        row["notification_count"] = kwargs["notification_count"]
        row["delivery_count"] = kwargs["delivery_count"]
        row["reason_code"] = kwargs["reason_code"]
        row["audit_metadata"] = {
            **dict(row.get("audit_metadata") or {}),
            **dict(kwargs.get("audit_metadata") or {}),
        }
        state["intent"] = row
        return row

    async def fake_append_event(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        state["events"].append(kwargs)  # type: ignore[union-attr]
        return {"id": f"event-{len(state['events'])}"}

    async def fake_create_notification(*args, **kwargs):  # noqa: ANN002, ANN003
        assert kwargs["conn"] is fake_pool.conn
        user_id, notification_type, payload, dedup_key = args
        assert user_id in audience_ids
        assert notification_type == "classroom_teacher_intent"
        assert payload["classroom_id"] == CLASSROOM_ID
        assert payload["route_path"] == f"/classrooms/{CLASSROOM_ID}"
        assert "provider" not in str(payload).lower()
        assert "device" not in str(payload).lower()
        state["notifications"].append((user_id, payload, dedup_key))  # type: ignore[union-attr]
        return notification_service.NotificationCreateResult(
            notification={"id": f"notification-{user_id}"},
            created=True,
            delivery_count=1,
        )

    async def fake_create_source_product_communication(
        payload,
        *,
        conn,
    ):  # noqa: ANN001
        assert conn is fake_pool.conn
        assert payload.source_product_type == "teacher_classroom_notification"
        assert payload.source_product_id == INTENT_ID
        assert payload.allowed_channels == ("teacher_classroom",)
        assert payload.projection_surface_ref == "teacher_classroom"
        assert payload.projection_context_ref == f"teacher_classroom.{CLASSROOM_ID}"
        assert payload.source_product_metadata["legacy_notification_compatibility"] is True
        assert len(payload.recipients) == len(audience_ids)
        state["communications"].append(payload)  # type: ignore[union-attr]
        return SimpleNamespace(
            communication=SimpleNamespace(
                communication_intent_id="44444444-4444-4444-4444-444444444444",
                communication_projection_ids=(
                    "55555555-5555-5555-5555-555555555555",
                    "66666666-6666-6666-6666-666666666666",
                ),
            )
        )

    monkeypatch.setattr(classroom_notification_intent_service, "pool", fake_pool)
    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "list_intents_for_classroom",
        fake_list_intents_for_classroom,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "get_intent_by_request_id",
        fake_get_intent_by_request_id,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "list_classroom_notification_audience",
        fake_list_audience,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "count_recent_queueable_intents",
        fake_count_recent,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "create_intent",
        fake_create_intent,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "update_intent_status",
        fake_update_intent_status,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_intent_repo,
        "append_intent_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.notification_service,
        "create_notification",
        fake_create_notification,
    )
    monkeypatch.setattr(
        classroom_notification_intent_service.communication_source_product_service,
        "create_source_product_communication_in_transaction",
        fake_create_source_product_communication,
    )
    return fake_pool, state


async def test_teacher_notification_intent_queues_backend_notifications(
    monkeypatch,
) -> None:
    fake_pool, state = _install_notification_fakes(monkeypatch)

    response = await classroom_notification_intent_service.submit_notification_intent(
        CLASSROOM_ID,
        schemas.StudioClassroomNotificationIntentRequest(
            intent_type="manual_message",
            message="Vi samlas i stillhet.",
            request_id="notify-1",
        ),
        teacher_id=TEACHER_ID,
    )

    assert response.intent is not None
    assert response.intent.status == "queued"
    assert response.intent.audience_count == 2
    assert response.intent.notification_count == 2
    assert response.intent.delivery_count == 2
    assert response.intent.communication_intent_id is not None
    assert response.intent.communication_projection_count == 2
    assert len(response.intent.communication_projection_ids) == 2
    assert len(state["notifications"]) == 2
    assert len(state["communications"]) == 1
    assert [event["event_type"] for event in state["events"]] == [  # type: ignore[index]
        "candidate_created",
        "candidate_queued",
    ]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0
    serialized = response.model_dump_json().lower()
    for forbidden in ("recipient", "channel", "provider", "device", "worker"):
        assert forbidden not in serialized


async def test_teacher_notification_intent_fails_closed_without_audience(
    monkeypatch,
) -> None:
    fake_pool, state = _install_notification_fakes(monkeypatch, audience=[])

    response = await classroom_notification_intent_service.submit_notification_intent(
        CLASSROOM_ID,
        schemas.StudioClassroomNotificationIntentRequest(
            intent_type="manual_message",
            message="Vi samlas i stillhet.",
            request_id="notify-1",
        ),
        teacher_id=TEACHER_ID,
    )

    assert response.intent is not None
    assert response.intent.status == "unavailable"
    assert response.intent.reason_code == "notification_audience_empty"
    assert state["notifications"] == []
    assert state["communications"] == []
    assert state["events"][0]["event_type"] == "candidate_rejected"  # type: ignore[index]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_teacher_notification_intent_rate_limit_suppresses_delivery(
    monkeypatch,
) -> None:
    fake_pool, state = _install_notification_fakes(
        monkeypatch,
        recent_intent_count=(
            classroom_notification_intent_service.RATE_LIMIT_MAX_QUEUEABLE_INTENTS
        ),
    )

    response = await classroom_notification_intent_service.submit_notification_intent(
        CLASSROOM_ID,
        schemas.StudioClassroomNotificationIntentRequest(
            intent_type="manual_message",
            message="Vi samlas i stillhet.",
            request_id="notify-rate-limit",
        ),
        teacher_id=TEACHER_ID,
    )

    assert response.intent is not None
    assert response.intent.status == "unavailable"
    assert response.intent.reason_code == "notification_rate_limited"
    assert state["intent"]["rate_limit_status"] == "limited"  # type: ignore[index]
    assert state["notifications"] == []
    assert state["communications"] == []
    assert state["events"][0]["event_type"] == "candidate_rejected"  # type: ignore[index]
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_teacher_notification_route_is_teacher_intent_only(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str]] = []

    async def fake_submit(classroom_id, payload, *, teacher_id):  # noqa: ANN001, ANN003
        calls.append((classroom_id, payload.intent_type, teacher_id))
        return schemas.StudioClassroomNotificationIntentResponse(
            notifications=schemas.StudioClassroomNotificationIntentProjection(
                state="available",
                reason_code="classroom.notifications.available",
                items=[
                    schemas.StudioClassroomNotificationIntentItem(
                        intent_id=INTENT_ID,
                        classroom_id=CLASSROOM_ID,
                        intent_type="manual_message",
                        status="queued",
                        title="Meddelande från klassrummet",
                        message="Vi samlas i stillhet.",
                        audience_count=2,
                        notification_count=2,
                        delivery_count=2,
                        reason_code=None,
                        created_at=CREATED_AT,
                        updated_at=CREATED_AT,
                    )
                ],
                allowed_intents=["manual_message"],
            ),
            intent=schemas.StudioClassroomNotificationIntentItem(
                intent_id=INTENT_ID,
                classroom_id=CLASSROOM_ID,
                intent_type="manual_message",
                status="queued",
                title="Meddelande från klassrummet",
                message="Vi samlas i stillhet.",
                audience_count=2,
                notification_count=2,
                delivery_count=2,
                reason_code=None,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            ),
        )

    monkeypatch.setattr(
        classroom_routes.classroom_notification_intent_service,
        "submit_notification_intent",
        fake_submit,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/notifications",
        json={
            "intent_type": "manual_message",
            "message": "Vi samlas i stillhet.",
            "request_id": "notify-1",
        },
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, "manual_message", TEACHER_ID)]
    payload_text = str(response.json()).lower()
    for forbidden in (
        "push_token",
        "device",
        "provider",
        "recipient",
        "worker",
        "transport",
    ):
        assert forbidden not in payload_text


def test_notification_intent_schema_forbids_delivery_controls() -> None:
    with pytest.raises(ValidationError):
        schemas.StudioClassroomNotificationIntentRequest.model_validate(
            {
                "intent_type": "manual_message",
                "message": "Vi samlas i stillhet.",
                "request_id": "notify-1",
                "recipients": [LEARNER_ONE_ID],
                "channel": "push",
                "push_provider": "fcm",
            }
        )


def test_tc10_service_does_not_use_provider_or_worker_runtime() -> None:
    source = inspect.getsource(classroom_notification_intent_service)
    for forbidden in (
        "push_token",
        "device_token",
        "provider_room",
        "livekit",
        "apns",
        "fcm",
        "notifications_dispatcher_worker",
        "run_worker",
        "retry",
    ):
        assert forbidden not in source.lower()
