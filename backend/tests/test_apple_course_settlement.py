from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from app.repositories.purchase_settlement_events import (
    PurchaseSettlementEventCollisionError,
    PurchaseSettlementEventRecord,
    settlement_event_identity,
)
from app.schemas.native_payments import AppleIapPurchaseEvidence, NativeProviderEvidenceShape
from app.schemas.purchase_event import PurchaseEventType, PurchasePlatform, PurchaseProvider
from app.services import apple_course_settlement as settlement
from app.services.apple_iap_adapter import AppleIapVerifiedPurchase, AppleReceiptTransaction
from app.services.product_catalog import CatalogProduct, CatalogProviderMapping, ProductCatalogError
from app.services.product_mapping import ProductMapping


COURSE_ID = "11111111-2222-4333-8444-555555555555"
PRODUCT_KEY = f"course:{COURSE_ID}:purchase"
APPLE_COURSE_PRODUCT_ID = "org.example.course.one"
PROVIDER_MAPPING_ID = "22222222-3333-4444-8555-666666666666"
LEDGER_ID = "33333333-4444-4555-8666-777777777777"


class FakeSettlementClaim:
    def __init__(
        self,
        *,
        status: str = "claimed",
        record: PurchaseSettlementEventRecord | None = None,
        calls: list[tuple[str, dict]] | None = None,
    ) -> None:
        self.status = status
        self.record = record
        self._calls = calls

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def processing(self) -> bool:
        return self.status == "processing"

    async def release(self) -> None:
        if self._calls is not None:
            self._calls.append(("release_claim", {}))


def _catalog_mapping(
    *,
    product_key: str = PRODUCT_KEY,
    provider_environment: str = "sandbox",
    provider_product_id: str = APPLE_COURSE_PRODUCT_ID,
    store_product_type: str = "non_consumable",
    amount_cents: int | None = 19900,
    currency: str | None = "sek",
) -> CatalogProviderMapping:
    return CatalogProviderMapping(
        id=PROVIDER_MAPPING_ID,
        product_key=product_key,
        provider="apple_iap",
        provider_environment=provider_environment,
        platform="ios",
        provider_product_id=provider_product_id,
        provider_price_id=None,
        store_product_type=store_product_type,
        amount_cents=amount_cents,
        currency=currency,
        version_hash=None,
        active=True,
        sellable=True,
        metadata={},
    )


def _catalog_product(
    *,
    product_key: str = PRODUCT_KEY,
    product_type: str = "course_purchase",
    target_kind: str = "course",
    target_id: str | None = COURSE_ID,
    sellable: bool = True,
) -> CatalogProduct:
    return CatalogProduct(
        product_key=product_key,
        product_type=product_type,
        target_kind=target_kind,
        target_id=target_id,
        membership_interval=None,
        version_hash=None,
        active=True,
        sellable=sellable,
        metadata={},
    )


def _ledger_record(
    *,
    identity,
    status: str = "settled",
    settlement_result: dict | None = None,
) -> PurchaseSettlementEventRecord:
    return PurchaseSettlementEventRecord(
        id=LEDGER_ID,
        idempotency_key=identity.idempotency_key,
        provider=identity.provider,
        provider_environment=identity.provider_environment,
        provider_event_id=identity.provider_event_id,
        fingerprint_hash=identity.fingerprint_hash,
        status=status,
        canonical_event=identity.canonical_event,
        settlement_result=settlement_result,
        order_id=(settlement_result or {}).get("order_id"),
        payment_id=(settlement_result or {}).get("payment_id"),
    )


def _verified_purchase(
    *,
    now: datetime,
    environment: str = "sandbox",
    transaction_id: str = "apple_course_tx_123",
    event_type: PurchaseEventType = PurchaseEventType.purchase,
) -> AppleIapVerifiedPurchase:
    return AppleIapVerifiedPurchase(
        evidence_shape=NativeProviderEvidenceShape(
            provider=PurchaseProvider.apple_iap,
            platform=PurchasePlatform.ios,
            product_id=APPLE_COURSE_PRODUCT_ID,
            product_key=PRODUCT_KEY,
            provider_event_id=transaction_id,
            provider_transaction_id=transaction_id,
            provider_original_transaction_id=transaction_id,
            event_type=event_type,
            raw_payload_reference=f"apple:transaction:{transaction_id}",
            settleable=True,
        ),
        transaction=AppleReceiptTransaction(
            product_id=APPLE_COURSE_PRODUCT_ID,
            transaction_id=transaction_id,
            original_transaction_id=transaction_id,
            purchase_date=now,
            expires_at=None,
            cancellation_date=None,
        ),
        environment=environment,
        bundle_id="org.example.aveli",
        receipt_status=0,
    )


def _purchase_evidence(
    *,
    transaction_id: str = "apple_course_tx_123",
    event_type: PurchaseEventType = PurchaseEventType.purchase,
) -> AppleIapPurchaseEvidence:
    return AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": APPLE_COURSE_PRODUCT_ID,
            "transaction_id": transaction_id,
            "original_transaction_id": transaction_id,
            "app_account_token": str(uuid4()),
            "receipt_data": "receipt-data",
            "raw_payload_reference": f"apple:transaction:{transaction_id}",
            "event_type": event_type.value,
        }
    )


def _course_mapping() -> ProductMapping:
    return ProductMapping(
        product_key=PRODUCT_KEY,
        apple_product_id=APPLE_COURSE_PRODUCT_ID,
        amount_cents=19900,
        currency="sek",
    )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("event_type", (PurchaseEventType.purchase, PurchaseEventType.restore))
async def test_successful_apple_course_settlement_records_order_payment_enrollment(
    monkeypatch,
    event_type,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []

    class FakePool:
        def connection(self):
            return FakeConnectionContext()

    class FakeConnectionContext:
        async def __aenter__(self):
            return FakeConnection()

        async def __aexit__(self, *args):
            return None

    class FakeConnection:
        async def commit(self):
            calls.append(("commit", {}))

        async def rollback(self):
            calls.append(("rollback", {}))

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_get_product_by_key(product_key, **kwargs):
        calls.append(("get_product_by_key", {"product_key": product_key, **kwargs}))
        return _catalog_product(product_key=product_key)

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        return FakeSettlementClaim(calls=calls)

    async def fake_create_received_settlement_event(
        event,
        *,
        provider_environment: str,
        provider_mapping_id: str | None = None,
    ):
        calls.append(
            (
                "create_received_settlement_event",
                {
                    "provider_environment": provider_environment,
                    "provider_mapping_id": provider_mapping_id,
                    "event": event,
                },
            )
        )
        identity = settlement_event_identity(
            event,
            provider_environment=provider_environment,
        )
        return _ledger_record(identity=identity, status="received")

    async def fake_mark_settlement_event_completed(idempotency_key, **kwargs):
        calls.append(
            (
                "mark_settlement_event_completed",
                {"idempotency_key": idempotency_key, **kwargs},
            )
        )
        identity = settlement_event_identity(
            _call(calls, "create_received_settlement_event")["event"],
            provider_environment="sandbox",
        )
        return _ledger_record(
            identity=identity,
            status=kwargs["status"],
            settlement_result=kwargs["settlement_result"],
        )

    async def fail_mark_settlement_event_failed(*args, **kwargs):
        raise AssertionError("successful Apple course settlement must not fail ledger")

    async def fake_create_order(**kwargs):
        calls.append(("create_order", kwargs))
        return {
            "id": "order_apple_course",
            "user_id": kwargs["user_id"],
            "course_id": kwargs["course_id"],
            "status": "pending",
        }

    async def fake_mark_order_paid(order_id, **kwargs):
        calls.append(("mark_order_paid", {"order_id": order_id, **kwargs}))
        return {
            "id": order_id,
            "user_id": user_id,
            "course_id": COURSE_ID,
            "status": "paid",
        }

    async def fake_record_payment(**kwargs):
        calls.append(("record_payment", kwargs))
        return {"id": "payment_apple_course", **kwargs}

    async def fake_handle_paid_checkout_order(**kwargs):
        calls.append(("handle_paid_checkout_order", kwargs))
        return {
            "id": "enrollment_apple_course",
            "user_id": user_id,
            "course_id": COURSE_ID,
            "source": "purchase",
        }

    monkeypatch.setattr(settlement, "pool", FakePool(), raising=True)
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "get_product_by_key",
        fake_get_product_by_key,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "create_received_settlement_event",
        fake_create_received_settlement_event,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "mark_settlement_event_completed",
        fake_mark_settlement_event_completed,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "mark_settlement_event_failed",
        fail_mark_settlement_event_failed,
    )
    monkeypatch.setattr(settlement.orders_repo, "create_order", fake_create_order)
    monkeypatch.setattr(settlement.payments_repo, "mark_order_paid", fake_mark_order_paid)
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fake_record_payment)
    monkeypatch.setattr(
        settlement.stripe_webhook_course_service,
        "handle_paid_checkout_order",
        fake_handle_paid_checkout_order,
    )

    result = await settlement.settle_verified_apple_course_purchase(
        verified=_verified_purchase(now=now, event_type=event_type),
        evidence=_purchase_evidence(event_type=event_type),
        user_id=user_id,
        mapping=_course_mapping(),
    )

    assert result.status == "settled"
    assert result.replayed is False
    assert result.course_id == COURSE_ID
    assert result.order_id == "order_apple_course"
    assert result.payment_id == "payment_apple_course"
    assert result.enrollment_id == "enrollment_apple_course"

    ledger_create = _call(calls, "create_received_settlement_event")
    assert ledger_create["provider_environment"] == "sandbox"
    assert ledger_create["provider_mapping_id"] == PROVIDER_MAPPING_ID
    assert _call(calls, "claim_settlement_event")["idempotency_key"] == (
        "apple_iap:sandbox:apple_course_tx_123"
    )

    order = _call(calls, "create_order")
    assert UUID(order["user_id"]) == UUID(user_id)
    assert order["course_id"] == COURSE_ID
    assert order["order_type"] == "one_off"
    assert order["provider"] == "apple_iap"
    assert order["provider_payment_reference"] == "apple_course_tx_123"
    assert order["provider_environment"] == "sandbox"
    assert order["product_key"] == PRODUCT_KEY
    assert order["provider_mapping_id"] == PROVIDER_MAPPING_ID
    assert order["metadata"]["apple_product_id"] == APPLE_COURSE_PRODUCT_ID

    paid = _call(calls, "mark_order_paid")
    assert paid["provider"] == "apple_iap"
    assert paid["provider_payment_reference"] == "apple_course_tx_123"
    assert paid["provider_environment"] == "sandbox"
    assert paid["product_key"] == PRODUCT_KEY
    assert paid["provider_mapping_id"] == PROVIDER_MAPPING_ID

    payment = _call(calls, "record_payment")
    assert payment["provider"] == "apple_iap"
    assert payment["provider_reference"] == "apple_course_tx_123"
    assert payment["status"] == "paid"
    assert payment["provider_environment"] == "sandbox"
    assert payment["provider_event_id"] == "apple_course_tx_123"
    assert payment["product_key"] == PRODUCT_KEY
    assert payment["provider_mapping_id"] == PROVIDER_MAPPING_ID
    assert payment["purchase_settlement_event_id"] == LEDGER_ID

    enrollment = _call(calls, "handle_paid_checkout_order")
    assert enrollment["event_type"] == "apple_iap_course_purchase"
    assert enrollment["order"]["status"] == "paid"
    assert enrollment["order"]["course_id"] == COURSE_ID
    assert enrollment["send_welcome"] is (event_type == PurchaseEventType.purchase)

    completed = _call(calls, "mark_settlement_event_completed")
    assert completed["status"] == "settled"
    assert completed["idempotency_key"] == "apple_iap:sandbox:apple_course_tx_123"
    assert completed["settlement_result"]["course_id"] == COURSE_ID
    assert completed["settlement_result"]["enrollment_id"] == "enrollment_apple_course"

    call_names = [name for name, _payload in calls]
    assert call_names.index("create_received_settlement_event") < call_names.index(
        "create_order"
    )
    assert call_names.index("create_order") < call_names.index("mark_order_paid")
    assert call_names.index("mark_order_paid") < call_names.index("record_payment")
    assert call_names.index("record_payment") < call_names.index(
        "handle_paid_checkout_order"
    )
    assert call_names.index("handle_paid_checkout_order") < call_names.index(
        "mark_settlement_event_completed"
    )


@pytest.mark.anyio("asyncio")
async def test_apple_course_replay_returns_stored_result_without_duplicate_writes(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    verified = _verified_purchase(now=now)
    evidence = _purchase_evidence()
    mapping = _course_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_get_product_by_key(product_key, **kwargs):
        calls.append(("get_product_by_key", {"product_key": product_key, **kwargs}))
        return _catalog_product(product_key=product_key)

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        return FakeSettlementClaim(
            status="completed",
            record=_ledger_record(
                identity=identity,
                settlement_result={
                    "status": "settled",
                    "order_id": "order_apple_course",
                    "payment_id": "payment_apple_course",
                    "course_id": COURSE_ID,
                    "enrollment_id": "enrollment_apple_course",
                },
            ),
            calls=calls,
        )

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("ledger replay must not duplicate course writes")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "get_product_by_key",
        fake_get_product_by_key,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )
    monkeypatch.setattr(settlement.orders_repo, "create_order", fail_mutation)
    monkeypatch.setattr(settlement.payments_repo, "mark_order_paid", fail_mutation)
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fail_mutation)
    monkeypatch.setattr(
        settlement.stripe_webhook_course_service,
        "handle_paid_checkout_order",
        fail_mutation,
    )

    result = await settlement.settle_verified_apple_course_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "replayed"
    assert result.replayed is True
    assert result.order_id == "order_apple_course"
    assert result.payment_id == "payment_apple_course"
    assert result.course_id == COURSE_ID
    assert result.enrollment_id == "enrollment_apple_course"
    assert _call(calls, "claim_settlement_event")["idempotency_key"] == (
        "apple_iap:sandbox:apple_course_tx_123"
    )


@pytest.mark.anyio("asyncio")
async def test_apple_course_same_transaction_id_is_environment_scoped(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    evidence = _purchase_evidence(transaction_id="shared_course_tx")
    mapping = _course_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_get_product_by_key(product_key, **kwargs):
        return _catalog_product(product_key=product_key)

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        return FakeSettlementClaim(
            status="completed",
            record=_ledger_record(
                identity=identity,
                settlement_result={
                    "status": "settled",
                    "order_id": None,
                    "payment_id": None,
                    "course_id": COURSE_ID,
                    "enrollment_id": "enrollment_apple_course",
                },
            ),
        )

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "get_product_by_key",
        fake_get_product_by_key,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )

    await settlement.settle_verified_apple_course_purchase(
        verified=_verified_purchase(
            now=now,
            environment="sandbox",
            transaction_id="shared_course_tx",
        ),
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )
    await settlement.settle_verified_apple_course_purchase(
        verified=_verified_purchase(
            now=now,
            environment="production",
            transaction_id="shared_course_tx",
        ),
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    claim_keys = [
        payload["idempotency_key"]
        for name, payload in calls
        if name == "claim_settlement_event"
    ]
    assert claim_keys == [
        "apple_iap:sandbox:shared_course_tx",
        "apple_iap:production:shared_course_tx",
    ]


@pytest.mark.anyio("asyncio")
async def test_apple_course_fingerprint_mismatch_fails_closed(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())

    async def fake_resolve_provider_product_mapping(**kwargs):
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_get_product_by_key(product_key, **kwargs):
        return _catalog_product(product_key=product_key)

    async def fake_claim_settlement_event(identity):
        raise PurchaseSettlementEventCollisionError(
            "purchase_settlement_event_fingerprint_collision"
        )

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "get_product_by_key",
        fake_get_product_by_key,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )

    with pytest.raises(settlement.AppleCourseSettlementError) as excinfo:
        await settlement.settle_verified_apple_course_purchase(
            verified=_verified_purchase(now=now),
            evidence=_purchase_evidence(),
            user_id=user_id,
            mapping=_course_mapping(),
        )

    assert excinfo.value.detail == "apple_transaction_fingerprint_mismatch"


@pytest.mark.anyio("asyncio")
async def test_apple_course_missing_storekit_mapping_fails_closed(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())

    async def fake_resolve_provider_product_mapping(**kwargs):
        raise ProductCatalogError("provider_product_mapping_missing")

    async def fail_claim(*args, **kwargs):
        raise AssertionError("missing course mapping must not claim settlement ledger")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fail_claim,
    )

    with pytest.raises(settlement.AppleCourseSettlementError) as excinfo:
        await settlement.settle_verified_apple_course_purchase(
            verified=_verified_purchase(now=now),
            evidence=_purchase_evidence(),
            user_id=user_id,
            mapping=_course_mapping(),
        )

    assert excinfo.value.detail == "native_product_mapping_missing"


@pytest.mark.anyio("asyncio")
async def test_apple_course_catalog_requires_course_purchase_product(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())

    async def fake_resolve_provider_product_mapping(**kwargs):
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_get_product_by_key(product_key, **kwargs):
        return _catalog_product(product_key=product_key, product_type="bundle_purchase")

    async def fail_claim(*args, **kwargs):
        raise AssertionError("non-course catalog product must not claim ledger")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "get_product_by_key",
        fake_get_product_by_key,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fail_claim,
    )

    with pytest.raises(settlement.AppleCourseSettlementError) as excinfo:
        await settlement.settle_verified_apple_course_purchase(
            verified=_verified_purchase(now=now),
            evidence=_purchase_evidence(),
            user_id=user_id,
            mapping=_course_mapping(),
        )

    assert excinfo.value.detail == "native_product_mapping_mismatch"


def _call(calls: list[tuple[str, dict]], name: str) -> dict:
    return next(payload for call_name, payload in calls if call_name == name)
