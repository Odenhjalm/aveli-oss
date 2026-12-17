from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.communication_recipients import (
    RecipientResolutionInputRecipient,
    RecipientResolutionRequest,
)
from app.services import recipient_resolution_service


pytestmark = pytest.mark.anyio("asyncio")

RESOLUTION_ID = "11111111-1111-1111-1111-111111111111"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
CAMPAIGN_ID = "33333333-3333-3333-3333-333333333333"
ACTOR_ID = "44444444-4444-4444-4444-444444444444"
USER_A = "55555555-5555-5555-5555-555555555555"
USER_B = "66666666-6666-6666-6666-666666666666"
SOURCE_ID = "77777777-7777-7777-7777-777777777777"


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


def _now() -> datetime:
    return datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)


def _intent_row() -> dict[str, object]:
    return {
        "communication_intent_id": INTENT_ID,
        "lifecycle_status": "created",
    }


def _campaign_row() -> dict[str, object]:
    return {
        "communication_campaign_id": CAMPAIGN_ID,
        "lifecycle_status": "draft",
    }


def _resolution_row(
    *,
    request_fingerprint: str = "a" * 64,
    source_fingerprint: str = "b" * 64,
    source_kind: str = "explicit_users",
    recipient_count: int = 1,
    excluded_recipient_count: int = 0,
    metadata: dict[str, object] | None = None,
) -> dict[str, object]:
    now = _now()
    return {
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "source_kind": source_kind,
        "source_refs": {"source_id": SOURCE_ID},
        "source_fingerprint": source_fingerprint,
        "resolution_status": "current",
        "recipient_count": recipient_count,
        "excluded_recipient_count": excluded_recipient_count,
        "request_id": "resolve-request",
        "request_fingerprint": request_fingerprint,
        "resolution_metadata": metadata
        or {
            "authority_phase": "CP.5",
            "channel_routing": False,
            "delivery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        "failure_code": None,
        "failure_detail": None,
        "resolved_by_subject_id": ACTOR_ID,
        "resolved_at": now,
        "stale_at": None,
        "failed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _recipient_row(
    *,
    subject_id: str = USER_A,
    recipient_state: str = "active",
    resolution_reason: str = "explicit_user",
    source_authority: str = "user_identity_authority",
) -> dict[str, object]:
    now = _now()
    return {
        "communication_recipient_id": str(uuid4()),
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_intent_id": INTENT_ID,
        "subject_id": subject_id,
        "recipient_role": "learner",
        "recipient_state": recipient_state,
        "resolution_reason": resolution_reason,
        "exclusion_reason": None,
        "source_authority": source_authority,
        "evidence_refs": {"source_kind": "explicit_users"},
        "source_snapshot": {},
        "created_at": now,
        "updated_at": now,
    }


def _explicit_payload() -> RecipientResolutionRequest:
    return RecipientResolutionRequest(
        request_id="resolve-request",
        communication_intent_id=INTENT_ID,
        communication_campaign_id=CAMPAIGN_ID,
        source_kind="explicit_users",
        source_refs={"source_id": SOURCE_ID},
        explicit_recipients=(
            RecipientResolutionInputRecipient(
                subject_id=USER_A,
                resolution_reason="explicit_user",
                source_authority="user_identity_authority",
            ),
            RecipientResolutionInputRecipient(
                subject_id=USER_A,
                resolution_reason="explicit_user_duplicate",
                source_authority="user_identity_authority",
            ),
            RecipientResolutionInputRecipient(
                subject_id=USER_B,
                recipient_state="excluded",
                resolution_reason="explicit_user",
                exclusion_reason="source_excluded",
                source_authority="user_identity_authority",
            ),
        ),
        resolved_by_subject_id=ACTOR_ID,
    )


def test_resolution_dto_rejects_downstream_authority_payload() -> None:
    with pytest.raises(ValueError, match="downstream channel truth"):
        RecipientResolutionRequest(
            request_id="resolve-request",
            communication_intent_id=INTENT_ID,
            source_kind="explicit_users",
            source_refs={"channel": "push"},
        )


async def test_resolve_explicit_recipients_persists_one_resolution_and_dedupes(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    payload = _explicit_payload()
    captured: dict[str, object] = {"events": []}

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["intent_lookup"] = kwargs
        return _intent_row()

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["campaign_lookup"] = kwargs
        return _campaign_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["resolution_lookup"] = kwargs
        return None

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return None

    async def fake_upsert_resolution(**kwargs):  # noqa: ANN001
        captured["upsert"] = kwargs
        return _resolution_row(
            request_fingerprint=kwargs["request_fingerprint"],
            source_fingerprint=kwargs["source_fingerprint"],
            recipient_count=kwargs["recipient_count"],
            excluded_recipient_count=kwargs["excluded_recipient_count"],
            metadata=kwargs["resolution_metadata"],
        )

    async def fake_replace_recipients(**kwargs):  # noqa: ANN001
        captured["replace"] = kwargs
        return tuple(
            _recipient_row(
                subject_id=recipient["subject_id"],
                recipient_state=recipient["recipient_state"],
                resolution_reason=recipient["resolution_reason"],
                source_authority=recipient["source_authority"],
            )
            for recipient in kwargs["recipients"]
        )

    async def fake_append_resolution_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(recipient_resolution_service, "pool", fake_pool)
    monkeypatch.setattr(
        recipient_resolution_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "upsert_resolution",
        fake_upsert_resolution,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "replace_recipients",
        fake_replace_recipients,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "append_resolution_event",
        fake_append_resolution_event,
    )

    response = await recipient_resolution_service.resolve_recipients(payload)

    assert fake_pool.conn.commits == 1
    assert response.recipient_resolution.recipient_resolution_id == RESOLUTION_ID
    assert response.recipient_resolution.recipient_count == 1
    assert response.recipient_resolution.excluded_recipient_count == 1
    assert len(response.recipient_resolution.recipients) == 2
    assert captured["upsert"]["source_kind"] == "explicit_users"
    assert captured["upsert"]["resolution_status"] == "current"
    assert captured["upsert"]["resolution_metadata"]["authority_phase"] == "CP.5"
    assert captured["upsert"]["resolution_metadata"]["channel_routing"] is False
    assert captured["upsert"]["resolution_metadata"]["delivery"] is False
    assert captured["upsert"]["resolution_metadata"]["provider_authority"] is False
    assert captured["replace"]["recipients"][0]["subject_id"] == USER_A
    assert captured["replace"]["recipients"][1]["subject_id"] == USER_B
    assert captured["events"][0]["event_type"] == "resolution_completed"
    assert captured["events"][0]["audit_metadata"]["delivery"] is False


@pytest.mark.parametrize(
    ("source_kind", "source_refs", "repo_method"),
    [
        ("gathering_audience", {"gathering_id": SOURCE_ID}, "list_gathering_audience_recipients"),
        (
            "audience_resolution_output",
            {"audience_resolution_id": SOURCE_ID},
            "list_audience_resolution_recipients",
        ),
        (
            "membership_cohort",
            {"membership_statuses": ["active"]},
            "list_membership_cohort_recipients",
        ),
        (
            "course_enrollment",
            {"course_ids": [SOURCE_ID]},
            "list_course_enrollment_recipients",
        ),
        (
            "course_family",
            {"course_family_ids": [SOURCE_ID]},
            "list_course_family_recipients",
        ),
        ("classroom", {"classroom_ids": [SOURCE_ID]}, "list_classroom_recipients"),
    ],
)
async def test_resolution_consumes_source_authorities_only(
    monkeypatch,
    source_kind: str,
    source_refs: dict[str, object],
    repo_method: str,
) -> None:
    captured: dict[str, object] = {}

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_source_resolver(**kwargs):  # noqa: ANN001
        captured["source_kwargs"] = kwargs
        return [
            {
                "subject_id": USER_A,
                "resolution_reason": source_kind,
                "source_authority": f"{source_kind}_authority",
                "source_snapshot": {"source_id": SOURCE_ID},
            },
            {
                "subject_id": USER_A,
                "resolution_reason": "duplicate",
                "source_authority": "duplicate_authority",
                "source_snapshot": {"source_id": SOURCE_ID},
            },
        ]

    async def fake_upsert_resolution(**kwargs):  # noqa: ANN001
        captured["upsert"] = kwargs
        return _resolution_row(
            request_fingerprint=kwargs["request_fingerprint"],
            source_fingerprint=kwargs["source_fingerprint"],
            source_kind=source_kind,
            recipient_count=kwargs["recipient_count"],
            metadata=kwargs["resolution_metadata"],
        )

    async def fake_replace_recipients(**kwargs):  # noqa: ANN001
        captured["replace"] = kwargs
        return tuple(
            _recipient_row(
                subject_id=recipient["subject_id"],
                resolution_reason=recipient["resolution_reason"],
                source_authority=recipient["source_authority"],
            )
            for recipient in kwargs["recipients"]
        )

    async def fake_append_resolution_event(**kwargs):  # noqa: ANN001
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(
        recipient_resolution_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        repo_method,
        fake_source_resolver,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "upsert_resolution",
        fake_upsert_resolution,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "replace_recipients",
        fake_replace_recipients,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "append_resolution_event",
        fake_append_resolution_event,
    )

    payload = RecipientResolutionRequest(
        request_id="resolve-request",
        communication_intent_id=INTENT_ID,
        source_kind=source_kind,
        source_refs=source_refs,
        resolved_by_subject_id=ACTOR_ID,
    )
    response = await recipient_resolution_service.resolve_recipients_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.recipient_resolution.source_kind == source_kind
    assert response.recipient_resolution.recipient_count == 1
    assert len(response.recipient_resolution.recipients) == 1
    assert captured["upsert"]["resolution_metadata"]["delivery"] is False
    assert captured["replace"]["recipients"][0]["evidence_refs"]["source_kind"] == source_kind
    assert "channel" not in captured["replace"]["recipients"][0]["evidence_refs"]


async def test_resolution_request_is_idempotent(monkeypatch) -> None:
    payload = _explicit_payload()
    request_fingerprint = recipient_resolution_service._request_fingerprint(payload)
    captured: dict[str, object] = {}

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row()

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        return _campaign_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _resolution_row(request_fingerprint=request_fingerprint)

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return {"request_fingerprint": request_fingerprint}

    async def fake_list_recipients_for_resolution(**kwargs):  # noqa: ANN001
        captured["list"] = kwargs
        return [_recipient_row()]

    async def fail_if_called(**kwargs):  # noqa: ANN001
        raise AssertionError("idempotent replay must not re-resolve recipients")

    monkeypatch.setattr(
        recipient_resolution_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "list_recipients_for_resolution",
        fake_list_recipients_for_resolution,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "upsert_resolution",
        fail_if_called,
    )

    response = await recipient_resolution_service.resolve_recipients_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.recipient_resolution.recipient_resolution_id == RESOLUTION_ID
    assert len(response.recipient_resolution.recipients) == 1
    assert captured["list"]["recipient_resolution_id"] == RESOLUTION_ID


async def test_future_sources_are_extension_points_not_fake_runtime(monkeypatch) -> None:
    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    monkeypatch.setattr(
        recipient_resolution_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        recipient_resolution_service.recipient_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )

    payload = RecipientResolutionRequest(
        request_id="resolve-request",
        communication_intent_id=INTENT_ID,
        source_kind="future_marketplace_audience",
        source_refs={"marketplace_audience_ref": "future"},
    )

    with pytest.raises(
        recipient_resolution_service.RecipientResolutionValidationError,
        match="recipient_resolution_source_not_implemented",
    ):
        await recipient_resolution_service.resolve_recipients_in_transaction(
            payload,
            conn=_FakeConn(),
        )


def test_recipient_resolution_capability_classification() -> None:
    capability = recipient_resolution_service.read_recipient_resolution_capabilities()

    assert capability.authority_phase == "CP.5"
    assert capability.canonical_recipient_resolution_engine is True
    assert capability.resolved_recipients_output is True
    assert capability.communication_intent_truth is False
    assert capability.channel_routing is False
    assert capability.delivery is False
    assert capability.delivery_evidence is False
    assert capability.history is False
    assert capability.recovery is False
    assert capability.provider_authority is False
    assert capability.frontend_authority is False
