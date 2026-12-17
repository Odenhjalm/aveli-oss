from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.repositories import purchase_settlement_events as settlement_events_repo
from app.repositories.purchase_settlement_events import (
    PurchaseSettlementEventCollisionError,
    PurchaseSettlementEventRecord,
    claim_settlement_event,
    failed_record_can_be_reclaimed,
    replay_result_for_record,
    settlement_event_identity,
    settlement_event_idempotency_key,
)
from app.schemas.purchase_event import CanonicalPurchaseEvent
from app.services.payment_settlement import (
    build_environment_scoped_settlement_idempotency_key,
)


def _purchase_event(**overrides: object) -> CanonicalPurchaseEvent:
    payload = {
        "provider": "apple_iap",
        "provider_event_id": "100000000000001",
        "provider_transaction_id": "100000000000001",
        "provider_original_transaction_id": "100000000000000",
        "product_key": "membership:month",
        "user_id": str(uuid4()),
        "platform": "ios",
        "event_type": "purchase",
        "event_timestamp": datetime(2026, 6, 8, 12, 0, tzinfo=timezone.utc),
        "raw_payload_reference": "storekit:100000000000001",
    }
    payload.update(overrides)
    return CanonicalPurchaseEvent.model_validate(payload)


def test_settlement_ledger_idempotency_key_includes_provider_and_environment() -> None:
    event = _purchase_event()

    assert (
        settlement_event_idempotency_key(event, provider_environment="sandbox")
        == "apple_iap:sandbox:100000000000001"
    )
    assert (
        build_environment_scoped_settlement_idempotency_key(
            event,
            provider_environment="production",
        )
        == "apple_iap:production:100000000000001"
    )


def test_settlement_ledger_replay_returns_stored_result() -> None:
    event = _purchase_event()
    identity = settlement_event_identity(event, provider_environment="sandbox")
    record = PurchaseSettlementEventRecord(
        id=str(uuid4()),
        idempotency_key=identity.idempotency_key,
        provider=identity.provider,
        provider_environment=identity.provider_environment,
        provider_event_id=identity.provider_event_id,
        fingerprint_hash=identity.fingerprint_hash,
        status="settled",
        canonical_event=identity.canonical_event,
        settlement_result={
            "order_id": "11111111-1111-1111-1111-111111111111",
            "payment_id": "22222222-2222-2222-2222-222222222222",
        },
        order_id="11111111-1111-1111-1111-111111111111",
        payment_id="22222222-2222-2222-2222-222222222222",
    )

    assert replay_result_for_record(record, identity) == {
        "order_id": "11111111-1111-1111-1111-111111111111",
        "payment_id": "22222222-2222-2222-2222-222222222222",
    }


def test_settlement_ledger_fingerprint_mismatch_fails_closed() -> None:
    event = _purchase_event()
    identity = settlement_event_identity(event, provider_environment="sandbox")
    collision_identity = settlement_event_identity(
        _purchase_event(product_key="membership:year"),
        provider_environment="sandbox",
    )
    record = PurchaseSettlementEventRecord(
        id=str(uuid4()),
        idempotency_key=identity.idempotency_key,
        provider=identity.provider,
        provider_environment=identity.provider_environment,
        provider_event_id=identity.provider_event_id,
        fingerprint_hash=identity.fingerprint_hash,
        status="settled",
        canonical_event=identity.canonical_event,
        settlement_result={"status": "settled"},
        order_id=None,
        payment_id=None,
    )

    with pytest.raises(PurchaseSettlementEventCollisionError):
        replay_result_for_record(record, collision_identity)


def test_failed_apple_settlement_event_without_links_is_reclaimable() -> None:
    original = _purchase_event(event_type="purchase")
    retry = _purchase_event(event_type="restore")
    original_identity = settlement_event_identity(original, provider_environment="sandbox")
    retry_identity = settlement_event_identity(retry, provider_environment="sandbox")
    record = PurchaseSettlementEventRecord(
        id=str(uuid4()),
        idempotency_key=retry_identity.idempotency_key,
        provider=retry_identity.provider,
        provider_environment=retry_identity.provider_environment,
        provider_event_id=retry_identity.provider_event_id,
        fingerprint_hash=original_identity.fingerprint_hash,
        status="failed",
        canonical_event=original_identity.canonical_event,
        settlement_result=None,
        order_id=None,
        payment_id=None,
    )

    assert original_identity.fingerprint_hash != retry_identity.fingerprint_hash
    assert failed_record_can_be_reclaimed(record, retry_identity) is True
    with pytest.raises(PurchaseSettlementEventCollisionError):
        replay_result_for_record(record, retry_identity)


def test_failed_apple_settlement_event_with_links_is_not_reclaimable() -> None:
    original = _purchase_event(event_type="purchase")
    retry = _purchase_event(event_type="restore")
    retry_identity = settlement_event_identity(retry, provider_environment="sandbox")
    original_identity = settlement_event_identity(original, provider_environment="sandbox")
    record = PurchaseSettlementEventRecord(
        id=str(uuid4()),
        idempotency_key=retry_identity.idempotency_key,
        provider=retry_identity.provider,
        provider_environment=retry_identity.provider_environment,
        provider_event_id=retry_identity.provider_event_id,
        fingerprint_hash=original_identity.fingerprint_hash,
        status="failed",
        canonical_event=original_identity.canonical_event,
        settlement_result=None,
        order_id=str(uuid4()),
        payment_id=None,
    )

    assert failed_record_can_be_reclaimed(record, retry_identity) is False


@pytest.mark.anyio("asyncio")
async def test_claim_settlement_event_reads_dict_row_advisory_lock(monkeypatch) -> None:
    event = _purchase_event()
    identity = settlement_event_identity(event, provider_environment="sandbox")
    calls: list[tuple[str, object]] = []

    class FakePool:
        def connection(self):
            return FakeConnectionContext()

    class FakeConnectionContext:
        async def __aenter__(self):
            calls.append(("connection_enter", None))
            return FakeConnection()

        async def __aexit__(self, *args):
            calls.append(("connection_exit", None))
            return None

    class FakeConnection:
        def cursor(self, row_factory=None):
            calls.append(("cursor_row_factory", row_factory))
            return FakeCursor()

        async def commit(self):
            calls.append(("commit", None))

        async def rollback(self):
            calls.append(("rollback", None))

    class FakeCursor:
        def __init__(self) -> None:
            self._row = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def execute(self, query, params=None):
            calls.append(("execute", str(query), params))
            if "pg_try_advisory_lock" in str(query):
                self._row = {"lock_acquired": True}
            elif "pg_advisory_unlock" in str(query):
                self._row = {"pg_advisory_unlock": True}
            else:
                self._row = None

        async def fetchone(self):
            calls.append(("fetchone", self._row))
            return self._row

    monkeypatch.setattr(settlement_events_repo, "pool", FakePool(), raising=True)

    claim = await claim_settlement_event(identity)

    assert claim.status == "claimed"
    assert claim.record is None
    assert any(
        call[0] == "execute" and "AS lock_acquired" in call[1]
        for call in calls
    )

    await claim.release()

    assert ("commit", None) in calls
    assert ("connection_exit", None) in calls
    assert not any(name == "rollback" for name, *_rest in calls)
