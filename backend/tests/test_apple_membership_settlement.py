from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from unittest.mock import AsyncMock

from app.config import settings
from app.schemas.native_payments import AppleIapPurchaseEvidence, NativeProviderEvidenceShape
from app.schemas.purchase_event import PurchaseEventType, PurchasePlatform, PurchaseProvider
from app.repositories.purchase_settlement_events import (
    PurchaseSettlementEventCollisionError,
    PurchaseSettlementEventRecord,
    settlement_event_identity,
)
from app.services import apple_membership_settlement as settlement
from app.services.apple_iap_adapter import AppleIapVerifiedPurchase, AppleReceiptTransaction
from app.services.apple_jws_verifier import (
    xcode_storekit_testing_original_transaction_id,
    xcode_storekit_testing_transaction_id,
)
from app.services.product_catalog import CatalogProviderMapping
from app.services.product_mapping import (
    APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID,
    APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
    APPLE_MEMBERSHIP_PRODUCT_IDS,
    ProductMapping,
    resolve_membership_subscription_mapping,
)


PROVIDER_MAPPING_ID = "11111111-1111-1111-1111-111111111111"
LEDGER_ID = "22222222-2222-2222-2222-222222222222"
APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS = 12900
APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS = 129500
APPLE_MEMBERSHIP_CURRENCY = "sek"


@pytest.fixture(autouse=True)
def isolated_registry_dependency(monkeypatch):
    # Existing settlement tests use FakeConnection without a SQL cursor.
    # The real cross-provider registry is verified in its database suite.
    monkeypatch.setattr(settlement.billing_registry,'observe_verified_subscription',AsyncMock(return_value=True))
    monkeypatch.setattr(settlement.billing_registry,'require_same_open_relation',AsyncMock())
    monkeypatch.setattr(settlement.membership_support_repo,'lock_membership_subject',AsyncMock())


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
    product_key: str = "membership:month",
    provider_environment: str = "sandbox",
    provider_product_id: str = APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
) -> CatalogProviderMapping:
    return CatalogProviderMapping(
        id=PROVIDER_MAPPING_ID,
        product_key=product_key,
        provider="apple_iap",
        provider_environment=provider_environment,
        platform="ios",
        provider_product_id=provider_product_id,
        provider_price_id=None,
        store_product_type="auto_renewable_subscription",
        amount_cents=None,
        currency=None,
        version_hash=None,
        active=True,
        sellable=True,
        metadata={},
    )


def _ledger_record(
    *,
    identity,
    status: str = "settled",
    settlement_result: dict | None = None,
    order_id: str | None = None,
    payment_id: str | None = None,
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
        order_id=order_id if order_id is not None else (settlement_result or {}).get("order_id"),
        payment_id=payment_id
        if payment_id is not None
        else (settlement_result or {}).get("payment_id"),
    )


def _verified_purchase(
    *,
    now: datetime,
    environment: str = "sandbox",
    transaction_id: str = "apple_tx_123",
    original_transaction_id: str = "apple_original_123",
    event_type: PurchaseEventType = PurchaseEventType.purchase,
) -> AppleIapVerifiedPurchase:
    return AppleIapVerifiedPurchase(
        evidence_shape=NativeProviderEvidenceShape(
            provider=PurchaseProvider.apple_iap,
            platform=PurchasePlatform.ios,
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            product_key="membership:month",
            provider_event_id=transaction_id,
            provider_transaction_id=transaction_id,
            provider_original_transaction_id=original_transaction_id,
            event_type=event_type,
            raw_payload_reference=f"apple:transaction:{transaction_id}",
            settleable=True,
        ),
        transaction=AppleReceiptTransaction(
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            transaction_id=transaction_id,
            original_transaction_id=original_transaction_id,
            purchase_date=now,
            expires_at=now + timedelta(days=30),
            cancellation_date=None,
        ),
        environment=environment,
        bundle_id="org.example.aveli",
        receipt_status=0,
    )


def _purchase_evidence(
    *,
    transaction_id: str = "apple_tx_123",
    original_transaction_id: str = "apple_original_123",
    event_type: PurchaseEventType = PurchaseEventType.purchase,
) -> AppleIapPurchaseEvidence:
    return AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            "transaction_id": transaction_id,
            "original_transaction_id": original_transaction_id,
            "app_account_token": str(uuid4()),
            "receipt_data": "receipt-data",
            "raw_payload_reference": f"apple:transaction:{transaction_id}",
            "event_type": event_type.value,
        }
    )


def _xcode_membership_transaction_identity(
    *,
    purchase_date: int = 1780920000000,
) -> tuple[str, str]:
    payload = {
        "bundleId": "org.example.aveli",
        "environment": "Xcode",
        "transactionId": "0",
        "originalTransactionId": "0",
        "webOrderLineItemId": "0",
        "productId": APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
        "appAccountToken": str(uuid4()),
        "type": "Auto-Renewable Subscription",
        "inAppOwnershipType": "PURCHASED",
        "purchaseDate": purchase_date,
        "originalPurchaseDate": 1780916400000,
        "expiresDate": 1783512000000,
    }
    original_transaction_id = xcode_storekit_testing_original_transaction_id(payload)
    assert original_transaction_id is not None
    return (
        xcode_storekit_testing_transaction_id(payload),
        original_transaction_id,
    )


def _membership_mapping() -> ProductMapping:
    return ProductMapping(
        product_key="membership:month",
        apple_product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
    )


def test_membership_mapping_is_restricted_to_approved_apple_products(monkeypatch) -> None:
    monkeypatch.setattr(
        settlement,
        "sync_onboarding_state",
        lambda user_id: user_id,
        raising=True,
    )
    assert APPLE_MEMBERSHIP_PRODUCT_IDS == {
        "org.example.membership.monthly",
        "org.example.membership.annual",
    }
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_monthly_amount_cents",
        APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_annual_amount_cents",
        APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS,
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_currency",
        APPLE_MEMBERSHIP_CURRENCY,
        raising=True,
    )
    monthly = resolve_membership_subscription_mapping("month", require_stripe=False)
    annual = resolve_membership_subscription_mapping("year", require_stripe=False)

    assert monthly.product_key == "membership:month"
    assert monthly.apple_product_id == APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID
    assert monthly.stripe_price_id is None
    assert monthly.amount_cents == APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS
    assert monthly.currency == APPLE_MEMBERSHIP_CURRENCY
    assert annual.product_key == "membership:year"
    assert annual.apple_product_id == APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID
    assert annual.stripe_price_id is None
    assert annual.amount_cents == APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS
    assert annual.currency == APPLE_MEMBERSHIP_CURRENCY


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("event_type", (PurchaseEventType.purchase, PurchaseEventType.restore, PurchaseEventType.renewal))
async def test_successful_apple_settlement_records_payment_membership_and_first_intro(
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
        return _ledger_record(
            identity=settlement_event_identity(
                kwargs["conn"].event,
                provider_environment="sandbox",
            )
            if hasattr(kwargs.get("conn"), "event")
            else settlement_event_identity(
                _call(calls, "create_received_settlement_event")["event"],
                provider_environment="sandbox",
            ),
            status=kwargs["status"],
            settlement_result=kwargs["settlement_result"],
        )

    async def fail_mark_settlement_event_failed(*args, **kwargs):
        raise AssertionError("successful Apple settlement must not mark ledger failed")

    async def fake_create_order(**kwargs):
        calls.append(("create_order", kwargs))
        return {
            "id": "order_apple",
            "user_id": kwargs["user_id"],
            "status": "pending",
        }

    async def fake_mark_order_paid(order_id, **kwargs):
        calls.append(("mark_order_paid", {"order_id": order_id, **kwargs}))
        return {"id": order_id, "status": "paid"}

    async def fake_record_payment(**kwargs):
        calls.append(("record_payment", kwargs))
        return {"id": "payment_apple", **kwargs}

    async def fake_upsert_membership_record(user_id_arg, **kwargs):
        calls.append(
            (
                "upsert_membership_record",
                {"user_id": user_id_arg, **kwargs},
            )
        )
        return {"membership_id": "membership_apple", "status": kwargs["status"]}

    async def fake_insert_billing_log(**kwargs):
        calls.append(("insert_billing_log", kwargs))

    async def fake_queue_welcome(**kwargs):
        assert "commit" not in [name for name, _ in calls]
        calls.append(("queue_welcome", kwargs))

    async def fake_sync_onboarding_state(user_id_arg):
        calls.append(("sync_onboarding_state", {"user_id": user_id_arg}))
        return "completed"

    monkeypatch.setattr(settlement, "pool", FakePool(), raising=True)
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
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
        settlement.memberships_repo,
        "upsert_membership_record",
        fake_upsert_membership_record,
    )
    monkeypatch.setattr(
        settlement.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(settlement, "sync_onboarding_state", fake_sync_onboarding_state)
    monkeypatch.setattr(settlement.welcome_email_service, "queue_welcome_email", fake_queue_welcome)

    verified = AppleIapVerifiedPurchase(
        evidence_shape=NativeProviderEvidenceShape(
            provider=PurchaseProvider.apple_iap,
            platform=PurchasePlatform.ios,
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            product_key="membership:month",
            provider_event_id="apple_tx_123",
            provider_transaction_id="apple_tx_123",
            provider_original_transaction_id="apple_original_123",
            event_type=event_type,
            raw_payload_reference="apple:transaction:apple_tx_123",
            settleable=True,
        ),
        transaction=AppleReceiptTransaction(
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            transaction_id="apple_tx_123",
            original_transaction_id="apple_original_123",
            purchase_date=now,
            expires_at=now + timedelta(days=30),
            cancellation_date=None,
        ),
        environment="sandbox",
        bundle_id="org.example.aveli",
        receipt_status=0,
    )
    evidence = AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            "transaction_id": "apple_tx_123",
            "original_transaction_id": "apple_original_123",
            "app_account_token": str(uuid4()),
            "receipt_data": "receipt-data",
            "raw_payload_reference": "apple:transaction:apple_tx_123",
            "event_type": event_type.value,
        }
    )
    mapping = ProductMapping(
        product_key="membership:month",
        apple_product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
    )

    result = await settlement.settle_verified_apple_membership_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "settled"
    assert result.membership_active is True
    assert result.intro_enrollment_count == 0
    queued = [kwargs for name, kwargs in calls if name == "queue_welcome"]
    if event_type == PurchaseEventType.purchase:
        assert len(queued) == 1
        assert queued[0]["user_id"] == user_id
        assert queued[0]["variant"] == "member"
        assert queued[0]["conn"] is _call(calls, "record_payment")["conn"]
    else:
        assert queued == []

    create_order = _call(calls, "create_order")
    assert create_order["order_type"] == "subscription"
    assert create_order["stripe_subscription_id"] == "apple_original_123"
    assert create_order["provider"] == "apple_iap"
    assert create_order["provider_payment_reference"] == "apple_tx_123"
    assert create_order["provider_subscription_id"] == "apple_original_123"
    assert create_order["provider_environment"] == "sandbox"
    assert create_order["product_key"] == "membership:month"
    assert create_order["provider_mapping_id"] == PROVIDER_MAPPING_ID
    assert create_order["amount_cents"] == APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS
    assert create_order["metadata"]["provider"] == "apple_iap"

    mark_order_paid = _call(calls, "mark_order_paid")
    assert mark_order_paid["provider"] == "apple_iap"
    assert mark_order_paid["provider_payment_reference"] == "apple_tx_123"
    assert mark_order_paid["provider_subscription_id"] == "apple_original_123"
    assert mark_order_paid["provider_environment"] == "sandbox"
    assert mark_order_paid["product_key"] == "membership:month"
    assert mark_order_paid["provider_mapping_id"] == PROVIDER_MAPPING_ID

    payment = _call(calls, "record_payment")
    assert payment["provider"] == "apple_iap"
    assert payment["provider_reference"] == "apple_tx_123"
    assert payment["status"] == "paid"
    assert payment["provider_environment"] == "sandbox"
    assert payment["provider_event_id"] == "apple_tx_123"
    assert payment["product_key"] == "membership:month"
    assert payment["provider_mapping_id"] == PROVIDER_MAPPING_ID
    assert payment["purchase_settlement_event_id"] == LEDGER_ID

    membership = _call(calls, "upsert_membership_record")
    assert UUID(membership["user_id"]) == UUID(user_id)
    assert membership["provider"] == "apple_iap"
    assert membership["provider_subscription_id"] == "apple_original_123"
    assert membership["source"] == "purchase"
    assert membership["status"] == "active"

    assert all(
        call_name
        not in {
            "ensure_first_intro_enrollment",
            "provision_intro_curriculum_enrollments",
        }
        for call_name, _ in calls
    )
    ledger_create = _call(calls, "create_received_settlement_event")
    assert ledger_create["provider_environment"] == "sandbox"
    assert ledger_create["provider_mapping_id"] == PROVIDER_MAPPING_ID
    ledger_create_index = next(
        index for index, call in enumerate(calls) if call[0] == "create_received_settlement_event"
    )
    assert ledger_create_index < next(
        index for index, call in enumerate(calls) if call[0] == "create_order"
    )
    ledger_completed = _call(calls, "mark_settlement_event_completed")
    assert ledger_completed["idempotency_key"] == "apple_iap:sandbox:apple_tx_123"
    assert ledger_completed["status"] == "settled"
    assert ledger_completed["settlement_result"][
        "intro_enrollment_count"
    ] == 0
    assert ("sync_onboarding_state", {"user_id": user_id}) in calls


@pytest.mark.anyio("asyncio")
async def test_expired_apple_settlement_deactivates_matching_membership(
    monkeypatch,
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
        raise AssertionError("expired Apple settlement must not mark ledger failed")

    async def fake_get_membership(user_id_arg, **kwargs):
        calls.append(("get_membership", {"user_id": user_id_arg, **kwargs}))
        return {
            "membership_id": "membership_apple",
            "user_id": user_id_arg,
            "status": "active",
            "source": "purchase",
            "provider": "apple_iap",
            "provider_subscription_id": "apple_original_123",
            "canceled_at": None,
        }

    async def fake_upsert_membership_record(user_id_arg, **kwargs):
        calls.append(
            (
                "upsert_membership_record",
                {"user_id": user_id_arg, **kwargs},
            )
        )
        return {"membership_id": "membership_apple", "status": kwargs["status"]}

    async def fake_insert_billing_log(**kwargs):
        calls.append(("insert_billing_log", kwargs))

    async def fake_sync_onboarding_state(user_id_arg):
        calls.append(("sync_onboarding_state", {"user_id": user_id_arg}))
        return "needs_payment"

    monkeypatch.setattr(settlement, "pool", FakePool(), raising=True)
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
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
    monkeypatch.setattr(
        settlement.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        settlement.memberships_repo,
        "upsert_membership_record",
        fake_upsert_membership_record,
    )
    monkeypatch.setattr(
        settlement.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(settlement, "sync_onboarding_state", fake_sync_onboarding_state)

    verified = AppleIapVerifiedPurchase(
        evidence_shape=NativeProviderEvidenceShape(
            provider=PurchaseProvider.apple_iap,
            platform=PurchasePlatform.ios,
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            product_key="membership:month",
            provider_event_id="apple_tx_123",
            provider_transaction_id="apple_tx_123",
            provider_original_transaction_id="apple_original_123",
            event_type=PurchaseEventType.restore,
            raw_payload_reference="apple:transaction:apple_tx_123",
            settleable=False,
        ),
        transaction=AppleReceiptTransaction(
            product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            transaction_id="apple_tx_123",
            original_transaction_id="apple_original_123",
            purchase_date=now - timedelta(days=35),
            expires_at=now - timedelta(days=1),
            cancellation_date=None,
        ),
        environment="sandbox",
        bundle_id="org.example.aveli",
        receipt_status=21006,
        active=False,
        terminal_status="expired",
    )
    evidence = AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
            "transaction_id": "apple_tx_123",
            "original_transaction_id": "apple_original_123",
            "app_account_token": str(uuid4()),
            "receipt_data": "receipt-data",
            "raw_payload_reference": "apple:transaction:apple_tx_123",
            "event_type": "restore",
        }
    )
    mapping = ProductMapping(
        product_key="membership:month",
        apple_product_id=APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
    )

    result = await settlement.settle_verified_apple_membership_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "expired"
    assert result.membership_active is False
    assert result.order_id is None
    assert result.payment_id is None
    assert result.intro_enrollment_count == 0
    assert (
        _call(calls, "claim_settlement_event")["idempotency_key"]
        == "apple_iap:sandbox:apple_tx_123:expired"
    )

    membership = _call(calls, "upsert_membership_record")
    assert UUID(membership["user_id"]) == UUID(user_id)
    assert membership["status"] == "expired"
    assert membership["provider"] == "apple_iap"
    assert membership["provider_subscription_id"] == "apple_original_123"

    billing = _call(calls, "insert_billing_log")
    assert billing["step"] == "apple_iap_membership_expired"
    assert billing["info"]["matched_membership"] is True
    ledger_completed = _call(calls, "mark_settlement_event_completed")
    assert ledger_completed["status"] == "expired"
    assert ledger_completed["settlement_result"][
        "intro_enrollment_count"
    ] == 0


@pytest.mark.anyio("asyncio")
async def test_apple_membership_replay_returns_stored_ledger_result_without_writes(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    verified = _verified_purchase(now=now)
    evidence = _purchase_evidence()
    mapping = _membership_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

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
                    "order_id": "order_apple",
                    "payment_id": "payment_apple",
                    "membership_id": "membership_apple",
                    "intro_enrollment_count": 12,
                    "membership_active": True,
                },
            ),
            calls=calls,
        )

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("ledger replay must not duplicate settlement writes")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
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
        settlement.memberships_repo,
        "upsert_membership_record",
        fail_mutation,
    )

    result = await settlement.settle_verified_apple_membership_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "replayed"
    assert result.replayed is True
    assert result.order_id == "order_apple"
    assert result.payment_id == "payment_apple"
    assert result.membership_id == "membership_apple"
    assert result.intro_enrollment_count == 12
    assert result.membership_active is True
    assert _call(calls, "claim_settlement_event")["idempotency_key"] == (
        "apple_iap:sandbox:apple_tx_123"
    )


@pytest.mark.anyio("asyncio")
async def test_xcode_membership_replay_does_not_double_grant(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    transaction_id, original_transaction_id = _xcode_membership_transaction_identity()
    calls: list[tuple[str, dict]] = []
    verified = _verified_purchase(
        now=now,
        transaction_id=transaction_id,
        original_transaction_id=original_transaction_id,
    )
    evidence = _purchase_evidence(
        transaction_id=transaction_id,
        original_transaction_id=original_transaction_id,
    )
    mapping = _membership_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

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
                    "order_id": "order_xcode",
                    "payment_id": "payment_xcode",
                    "membership_id": "membership_xcode",
                    "intro_enrollment_count": 0,
                    "membership_active": True,
                },
            ),
            calls=calls,
        )

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("xcode replay must not duplicate membership writes")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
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
        settlement.memberships_repo,
        "upsert_membership_record",
        fail_mutation,
    )

    result = await settlement.settle_verified_apple_membership_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "replayed"
    assert result.replayed is True
    assert result.membership_id == "membership_xcode"
    assert transaction_id.startswith("xcode:")
    assert _call(calls, "claim_settlement_event")["idempotency_key"] == (
        f"apple_iap:sandbox:{transaction_id}"
    )


@pytest.mark.anyio("asyncio")
async def test_failed_apple_settlement_without_side_effects_reclaims_and_settles(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    verified = _verified_purchase(
        now=now,
        event_type=PurchaseEventType.restore,
    )
    evidence = _purchase_evidence(event_type=PurchaseEventType.restore)
    mapping = _membership_mapping()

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

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        stale_identity = settlement_event_identity(
            settlement._canonical_event(
                verified=_verified_purchase(now=now),
                evidence=_purchase_evidence(),
                user_id=user_id,
                mapping=mapping,
            ),
            provider_environment="sandbox",
        )
        return FakeSettlementClaim(
            record=_ledger_record(
                identity=stale_identity,
                status="failed",
                settlement_result=None,
            ),
            calls=calls,
        )

    async def fake_get_membership(user_id_arg, **kwargs):
        calls.append(("get_membership", {"user_id": user_id_arg, **kwargs}))
        return None

    async def fake_get_latest_paid_membership_payment(user_id_arg, **kwargs):
        calls.append(
            (
                "get_latest_paid_membership_payment",
                {"user_id": user_id_arg, **kwargs},
            )
        )
        return None

    async def fake_reclaim_failed_settlement_event(
        event,
        *,
        provider_environment: str,
        provider_mapping_id: str | None = None,
    ):
        calls.append(
            (
                "reclaim_failed_settlement_event",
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
            _call(calls, "reclaim_failed_settlement_event")["event"],
            provider_environment="sandbox",
        )
        return _ledger_record(
            identity=identity,
            status=kwargs["status"],
            settlement_result=kwargs["settlement_result"],
        )

    async def fail_mark_settlement_event_failed(*args, **kwargs):
        raise AssertionError("reclaimed Apple settlement must not fail")

    async def fake_create_order(**kwargs):
        calls.append(("create_order", kwargs))
        return {"id": "order_apple", "user_id": kwargs["user_id"]}

    async def fake_mark_order_paid(order_id, **kwargs):
        calls.append(("mark_order_paid", {"order_id": order_id, **kwargs}))
        return {"id": order_id, "status": "paid"}

    async def fake_record_payment(**kwargs):
        calls.append(("record_payment", kwargs))
        return {"id": "payment_apple", **kwargs}

    async def fake_upsert_membership_record(user_id_arg, **kwargs):
        calls.append(
            (
                "upsert_membership_record",
                {"user_id": user_id_arg, **kwargs},
            )
        )
        return {"membership_id": "membership_apple", "status": kwargs["status"]}

    async def fake_insert_billing_log(**kwargs):
        calls.append(("insert_billing_log", kwargs))

    async def fake_sync_onboarding_state(user_id_arg):
        calls.append(("sync_onboarding_state", {"user_id": user_id_arg}))
        return "completed"

    monkeypatch.setattr(settlement, "pool", FakePool(), raising=True)
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "reclaim_failed_settlement_event",
        fake_reclaim_failed_settlement_event,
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
    monkeypatch.setattr(
        settlement.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        settlement.payments_repo,
        "get_latest_paid_membership_payment",
        fake_get_latest_paid_membership_payment,
    )
    monkeypatch.setattr(settlement.orders_repo, "create_order", fake_create_order)
    monkeypatch.setattr(settlement.payments_repo, "mark_order_paid", fake_mark_order_paid)
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fake_record_payment)
    monkeypatch.setattr(
        settlement.memberships_repo,
        "upsert_membership_record",
        fake_upsert_membership_record,
    )
    monkeypatch.setattr(
        settlement.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(settlement, "sync_onboarding_state", fake_sync_onboarding_state)

    result = await settlement.settle_verified_apple_membership_purchase(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )

    assert result.status == "settled"
    assert result.replayed is False
    assert result.membership_active is True
    assert result.intro_enrollment_count == 0
    assert _call(calls, "reclaim_failed_settlement_event")[
        "provider_mapping_id"
    ] == PROVIDER_MAPPING_ID
    assert _call(calls, "create_order")["provider"] == "apple_iap"
    assert _call(calls, "record_payment")[
        "purchase_settlement_event_id"
    ] == LEDGER_ID
    assert _call(calls, "upsert_membership_record")["status"] == "active"
    assert all(
        call_name != "ensure_first_intro_enrollment" for call_name, _ in calls
    )
    assert _call(calls, "mark_settlement_event_completed")["status"] == "settled"


@pytest.mark.anyio("asyncio")
async def test_failed_apple_settlement_with_durable_side_effects_does_not_duplicate(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    verified = _verified_purchase(now=now)
    evidence = _purchase_evidence()
    mapping = _membership_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        return FakeSettlementClaim(
            record=_ledger_record(
                identity=identity,
                status="failed",
                order_id=str(uuid4()),
            ),
            calls=calls,
        )

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("durable failed settlement must not duplicate writes")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "reclaim_failed_settlement_event",
        fail_mutation,
    )
    monkeypatch.setattr(settlement.orders_repo, "create_order", fail_mutation)
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fail_mutation)
    monkeypatch.setattr(
        settlement.memberships_repo,
        "upsert_membership_record",
        fail_mutation,
    )

    with pytest.raises(settlement.AppleMembershipSettlementError) as excinfo:
        await settlement.settle_verified_apple_membership_purchase(
            verified=verified,
            evidence=evidence,
            user_id=user_id,
            mapping=mapping,
        )

    assert excinfo.value.detail == "apple_transaction_processing"
    assert _call(calls, "claim_settlement_event")["idempotency_key"] == (
        "apple_iap:sandbox:apple_tx_123"
    )


@pytest.mark.anyio("asyncio")
async def test_apple_membership_claimed_processing_still_blocks_writes(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

    async def fake_claim_settlement_event(identity):
        calls.append(
            (
                "claim_settlement_event",
                {"idempotency_key": identity.idempotency_key},
            )
        )
        return FakeSettlementClaim(status="processing", calls=calls)

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("processing settlement must not duplicate writes")

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )
    monkeypatch.setattr(settlement.orders_repo, "create_order", fail_mutation)
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fail_mutation)

    with pytest.raises(settlement.AppleMembershipSettlementError) as excinfo:
        await settlement.settle_verified_apple_membership_purchase(
            verified=_verified_purchase(now=now),
            evidence=_purchase_evidence(),
            user_id=user_id,
            mapping=_membership_mapping(),
        )

    assert excinfo.value.detail == "apple_transaction_processing"


@pytest.mark.anyio("asyncio")
async def test_apple_membership_same_transaction_id_is_environment_scoped(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    calls: list[tuple[str, dict]] = []
    evidence = _purchase_evidence(transaction_id="shared_tx")
    mapping = _membership_mapping()

    async def fake_resolve_provider_product_mapping(**kwargs):
        calls.append(("resolve_provider_product_mapping", kwargs))
        return _catalog_mapping(
            provider_environment=kwargs["provider_environment"],
            provider_product_id=kwargs["provider_product_id"],
        )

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
                    "membership_id": "membership_apple",
                    "intro_enrollment_count": 0,
                    "membership_active": True,
                },
            ),
        )

    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_resolve_provider_product_mapping,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )

    await settlement.settle_verified_apple_membership_purchase(
        verified=_verified_purchase(
            now=now,
            environment="sandbox",
            transaction_id="shared_tx",
        ),
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )
    await settlement.settle_verified_apple_membership_purchase(
        verified=_verified_purchase(
            now=now,
            environment="production",
            transaction_id="shared_tx",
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
        "apple_iap:sandbox:shared_tx",
        "apple_iap:production:shared_tx",
    ]


@pytest.mark.anyio("asyncio")
async def test_apple_membership_fingerprint_mismatch_fails_closed(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    user_id = str(uuid4())

    async def fake_resolve_provider_product_mapping(**kwargs):
        return _catalog_mapping(provider_environment=kwargs["provider_environment"])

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
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim_settlement_event,
    )

    with pytest.raises(settlement.AppleMembershipSettlementError) as excinfo:
        await settlement.settle_verified_apple_membership_purchase(
            verified=_verified_purchase(now=now),
            evidence=_purchase_evidence(),
            user_id=user_id,
            mapping=_membership_mapping(),
        )

    assert excinfo.value.detail == "apple_transaction_fingerprint_mismatch"


def _call(calls: list[tuple[str, dict]], name: str) -> dict:
    return next(payload for call_name, payload in calls if call_name == name)
