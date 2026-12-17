from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.communication_history import CommunicationHistoryRecordRequest
from app.services import communication_history_service


pytestmark = pytest.mark.anyio("asyncio")

HISTORY_ID = "02020202-0202-0202-0202-020202020202"
EVIDENCE_ID = "01010101-0101-0101-0101-010101010101"
DELIVERY_ID = "10101010-1010-1010-1010-101010101010"
DELIVERY_REQUEST_ID = "12121212-1212-1212-1212-121212121212"
RECIPIENT_ID = "13131313-1313-1313-1313-131313131313"
SUBJECT_ID = "14141414-1414-1414-1414-141414141414"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
CAMPAIGN_ID = "33333333-3333-3333-3333-333333333333"
ACTOR_ID = "ffffffff-ffff-ffff-ffff-ffffffffffff"


class _FakeConn:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _now() -> datetime:
    return datetime(2026, 7, 5, 12, 0, tzinfo=timezone.utc)


def _later() -> datetime:
    return datetime(2026, 7, 5, 12, 1, tzinfo=timezone.utc)


def _evidence_row(
    *,
    evidence_state: str = "provider_accepted",
    evidence_reason: str = "provider_accepted",
    correlation_ref: str | None = "delivery-correlation-1",
    provider_event_at: datetime | None = None,
) -> dict[str, object]:
    return {
        "communication_delivery_evidence_id": EVIDENCE_ID,
        "communication_delivery_id": DELIVERY_ID,
        "communication_delivery_request_id": DELIVERY_REQUEST_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "communication_recipient_id": RECIPIENT_ID,
        "subject_id": SUBJECT_ID,
        "channel_ref": "push",
        "evidence_state": evidence_state,
        "evidence_reason": evidence_reason,
        "correlation_ref": correlation_ref,
        "provider_event_at": provider_event_at,
        "evidence_observed_at": _now(),
        "evidence_recorded_at": _later(),
    }


def _history_row(kwargs: dict[str, object]) -> dict[str, object]:
    now = _now()
    return {
        "communication_history_id": HISTORY_ID,
        "communication_intent_id": kwargs["communication_intent_id"],
        "communication_campaign_id": kwargs.get("communication_campaign_id"),
        "communication_delivery_id": kwargs["communication_delivery_id"],
        "communication_delivery_request_id": kwargs[
            "communication_delivery_request_id"
        ],
        "communication_delivery_evidence_id": kwargs[
            "communication_delivery_evidence_id"
        ],
        "communication_recipient_id": kwargs["communication_recipient_id"],
        "subject_id": kwargs["subject_id"],
        "channel_ref": kwargs["channel_ref"],
        "history_sequence": kwargs.get("history_sequence", 1),
        "intent_history_sequence": kwargs.get("intent_history_sequence", 1),
        "history_lifecycle_state": "recorded",
        "history_event_type": kwargs["history_event_type"],
        "history_event_state": kwargs["history_event_state"],
        "history_event_reason": kwargs["history_event_reason"],
        "correlation_ref": kwargs.get("correlation_ref"),
        "history_occurred_at": kwargs["history_occurred_at"],
        "history_metadata": kwargs["history_metadata"],
        "request_id": kwargs["request_id"],
        "request_fingerprint": kwargs["request_fingerprint"],
        "recorded_by_subject_id": kwargs.get("recorded_by_subject_id"),
        "recorded_at": now,
        "created_at": now,
    }


def _payload() -> CommunicationHistoryRecordRequest:
    return CommunicationHistoryRecordRequest(
        request_id="history-request",
        communication_intent_id=INTENT_ID,
        communication_delivery_evidence_id=EVIDENCE_ID,
        history_metadata={"operator_note_ref": "cp11-history"},
        recorded_by_subject_id=ACTOR_ID,
    )


def _install_common_fakes(
    monkeypatch,
    *,
    payload: CommunicationHistoryRecordRequest,
    evidence: dict[str, object] | None = None,
    existing_event: dict[str, object] | None = None,
    existing_history: dict[str, object] | None = None,
) -> dict[str, object]:
    captured: dict[str, object] = {
        "history_insert": None,
        "event_insert": None,
    }
    evidence_row = evidence or _evidence_row()

    async def fake_get_evidence_for_history(**kwargs):  # noqa: ANN001
        captured["evidence_lookup"] = kwargs
        return evidence_row

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return existing_event

    async def fake_get_existing_history(**kwargs):  # noqa: ANN001
        captured["existing_history_lookup"] = kwargs
        return existing_history

    async def fake_insert_history(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["history_insert"] = kwargs
        return _history_row(kwargs)

    async def fake_append_event(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["event_insert"] = kwargs
        return {"event_id": str(uuid4()), **kwargs}

    async def fake_get_history_by_id(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["idempotent_history_lookup"] = kwargs
        return _history_row(
            {
                "communication_intent_id": payload.communication_intent_id,
                "communication_campaign_id": CAMPAIGN_ID,
                "communication_delivery_id": DELIVERY_ID,
                "communication_delivery_request_id": DELIVERY_REQUEST_ID,
                "communication_delivery_evidence_id": EVIDENCE_ID,
                "communication_recipient_id": RECIPIENT_ID,
                "subject_id": SUBJECT_ID,
                "channel_ref": "push",
                "history_event_type": "delivery_evidence_recorded",
                "history_event_state": "provider_accepted",
                "history_event_reason": "provider_accepted",
                "correlation_ref": "delivery-correlation-1",
                "history_occurred_at": _now(),
                "history_metadata": {"authority_phase": "CP.11"},
                "request_id": payload.request_id,
                "request_fingerprint": (
                    communication_history_service._request_fingerprint(  # noqa: SLF001
                        payload
                    )
                ),
                "recorded_by_subject_id": payload.recorded_by_subject_id,
            }
        )

    monkeypatch.setattr(
        communication_history_service.history_repo,
        "get_delivery_evidence_for_history_for_update",
        fake_get_evidence_for_history,
    )
    monkeypatch.setattr(
        communication_history_service.history_repo,
        "get_history_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_history_service.history_repo,
        "get_history_by_delivery_evidence_id",
        fake_get_existing_history,
    )
    monkeypatch.setattr(
        communication_history_service.history_repo,
        "insert_history_entry",
        fake_insert_history,
    )
    monkeypatch.setattr(
        communication_history_service.history_repo,
        "append_history_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        communication_history_service.history_repo,
        "get_history_by_id",
        fake_get_history_by_id,
    )
    return captured


def test_history_dto_rejects_retry_recovery_and_evidence_truth() -> None:
    with pytest.raises(ValueError, match="retry truth"):
        CommunicationHistoryRecordRequest(
            request_id="history-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_evidence_id=EVIDENCE_ID,
            history_metadata={"retry": {"attempt": 1}},
        )

    with pytest.raises(ValueError, match="recovery truth"):
        CommunicationHistoryRecordRequest(
            request_id="history-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_evidence_id=EVIDENCE_ID,
            history_metadata={"recovery": {"action": "recover"}},
        )

    with pytest.raises(ValueError, match="delivery_evidence truth"):
        CommunicationHistoryRecordRequest(
            request_id="history-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_evidence_id=EVIDENCE_ID,
            history_metadata={"delivery_evidence": {"state": "delivered"}},
        )


async def test_history_records_delivery_evidence_without_interpretation(
    monkeypatch,
) -> None:
    payload = _payload()
    evidence = _evidence_row(provider_event_at=_later())
    captured = _install_common_fakes(monkeypatch, payload=payload, evidence=evidence)

    response = await communication_history_service.record_communication_history_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.history.history_event_type == "delivery_evidence_recorded"
    assert response.history.history_event_state == "provider_accepted"
    assert response.history.history_event_reason == "provider_accepted"
    assert response.history.correlation_ref == "delivery-correlation-1"
    assert response.history.history_occurred_at == _later()

    history_insert = captured["history_insert"]
    assert history_insert["communication_delivery_evidence_id"] == EVIDENCE_ID
    assert history_insert["communication_recipient_id"] == RECIPIENT_ID
    assert history_insert["subject_id"] == SUBJECT_ID
    assert history_insert["history_metadata"]["communication_history_authority"] is True
    assert history_insert["history_metadata"]["canonical_chronology"] is True
    assert history_insert["history_metadata"]["delivery_evidence_authority"] is False
    assert history_insert["history_metadata"]["evidence_interpretation"] is False
    assert history_insert["history_metadata"]["failure_classification"] is False
    assert history_insert["history_metadata"]["retry_authority"] is False
    assert history_insert["history_metadata"]["recovery_authority"] is False
    assert captured["event_insert"]["event_type"] == "history_recorded"
    assert captured["event_insert"]["audit_metadata"]["projection_authority"] is False


async def test_history_requires_matching_evidence_intent(monkeypatch) -> None:
    payload = _payload()
    mismatched = _evidence_row() | {
        "communication_intent_id": "99999999-9999-9999-9999-999999999999"
    }
    _install_common_fakes(monkeypatch, payload=payload, evidence=mismatched)

    with pytest.raises(
        communication_history_service.CommunicationHistoryValidationError,
        match="intent_mismatch",
    ):
        await communication_history_service.record_communication_history_in_transaction(
            payload,
            conn=_FakeConn(),
        )


async def test_history_request_is_idempotent(monkeypatch) -> None:
    payload = _payload()
    fingerprint = communication_history_service._request_fingerprint(payload)  # noqa: SLF001
    existing_event = {
        "communication_history_id": HISTORY_ID,
        "request_fingerprint": fingerprint,
    }
    captured = _install_common_fakes(
        monkeypatch,
        payload=payload,
        existing_event=existing_event,
    )

    response = await communication_history_service.record_communication_history_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.history.communication_history_id == HISTORY_ID
    assert captured["history_insert"] is None
    assert captured["event_insert"] is None


async def test_duplicate_delivery_evidence_history_is_rejected(monkeypatch) -> None:
    payload = _payload()
    existing_history = _history_row(
        {
            "communication_intent_id": INTENT_ID,
            "communication_campaign_id": CAMPAIGN_ID,
            "communication_delivery_id": DELIVERY_ID,
            "communication_delivery_request_id": DELIVERY_REQUEST_ID,
            "communication_delivery_evidence_id": EVIDENCE_ID,
            "communication_recipient_id": RECIPIENT_ID,
            "subject_id": SUBJECT_ID,
            "channel_ref": "push",
            "history_event_type": "delivery_evidence_recorded",
            "history_event_state": "provider_accepted",
            "history_event_reason": "provider_accepted",
            "correlation_ref": "delivery-correlation-1",
            "history_occurred_at": _now(),
            "history_metadata": {"authority_phase": "CP.11"},
            "request_id": "other-history-request",
            "request_fingerprint": "c" * 64,
            "recorded_by_subject_id": ACTOR_ID,
        }
    )
    _install_common_fakes(
        monkeypatch,
        payload=payload,
        existing_history=existing_history,
    )

    with pytest.raises(
        communication_history_service.CommunicationHistoryConflictError,
        match="duplicate_delivery_evidence",
    ):
        await communication_history_service.record_communication_history_in_transaction(
            payload,
            conn=_FakeConn(),
        )


async def test_history_listing_is_chronological(monkeypatch) -> None:
    later_row = _history_row(
        {
            "communication_intent_id": INTENT_ID,
            "communication_campaign_id": CAMPAIGN_ID,
            "communication_delivery_id": DELIVERY_ID,
            "communication_delivery_request_id": DELIVERY_REQUEST_ID,
            "communication_delivery_evidence_id": str(uuid4()),
            "communication_recipient_id": RECIPIENT_ID,
            "subject_id": SUBJECT_ID,
            "channel_ref": "push",
            "history_sequence": 1,
            "intent_history_sequence": 1,
            "history_event_type": "delivery_evidence_recorded",
            "history_event_state": "provider_accepted",
            "history_event_reason": "provider_accepted",
            "correlation_ref": "later",
            "history_occurred_at": _later(),
            "history_metadata": {"authority_phase": "CP.11"},
            "request_id": "later-request",
            "request_fingerprint": "d" * 64,
            "recorded_by_subject_id": ACTOR_ID,
        }
    )
    earlier_row = later_row | {
        "communication_history_id": str(uuid4()),
        "communication_delivery_evidence_id": str(uuid4()),
        "history_sequence": 2,
        "intent_history_sequence": 2,
        "correlation_ref": "earlier",
        "history_occurred_at": _now(),
        "request_id": "earlier-request",
        "request_fingerprint": "e" * 64,
    }

    async def fake_list_history_for_intent(**kwargs):  # noqa: ANN001
        assert kwargs["communication_intent_id"] == INTENT_ID
        return [later_row, earlier_row]

    monkeypatch.setattr(
        communication_history_service.history_repo,
        "list_history_for_intent",
        fake_list_history_for_intent,
    )

    response = await communication_history_service.list_communication_history_for_intent(
        communication_intent_id=INTENT_ID,
    )

    assert [item.correlation_ref for item in response.history] == ["earlier", "later"]


def test_communication_history_capability_classification() -> None:
    capabilities = communication_history_service.read_communication_history_capabilities()

    assert capabilities.authority_phase == "CP.11"
    assert capabilities.canonical_communication_history_engine is True
    assert capabilities.communication_history_authority is True
    assert capabilities.immutable_history is True
    assert capabilities.canonical_chronology is True
    assert capabilities.historical_sequence is True
    assert capabilities.historical_correlation is True
    assert capabilities.delivery_evidence_input is True
    assert capabilities.delivery_evidence_authority is False
    assert capabilities.evidence_interpretation is False
    assert capabilities.failure_classification is False
    assert capabilities.retry is False
    assert capabilities.recovery is False
    assert capabilities.projection is False
    assert capabilities.frontend_authority is False
