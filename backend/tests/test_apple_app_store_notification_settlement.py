from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.config import Settings
from app.repositories.apple_purchase_evidence import (
    ApplePurchaseEvidenceCollisionError,
    AppleVerifiedTransactionRecord,
    AppleVerifiedTransactionStoreResult,
)
from app.repositories.apple_app_store_notifications import (
    AppleAppStoreNotificationRecord,
    AppleAppStoreNotificationStoreResult,
)
from app.repositories.purchase_settlement_events import (
    PurchaseSettlementEventRecord,
    settlement_event_identity,
)
from app.schemas.purchase_event import CanonicalPurchaseEvent
from app.services import apple_app_store_notification_settlement as settlement
from app.services.apple_jws_verifier import AppleVerifiedTransactionJWS
from app.services.app_store_server_notifications import VerifiedAppStoreServerNotification
from app.services.apple_membership_settlement import AppleMembershipSettlementResult
from app.services.product_catalog import CatalogProviderMapping


USER_ID = "11111111-1111-4111-8111-111111111111"
MEMBERSHIP_PRODUCT_ID = "org.example.membership.monthly"
COURSE_ID = "11111111-2222-4333-8444-555555555555"
COURSE_PRODUCT_KEY = f"course:{COURSE_ID}:purchase"
COURSE_PRODUCT_ID = "org.example.course.one"
PROVIDER_MAPPING_ID = "22222222-2222-4222-8222-222222222222"
APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS = 12900
APPLE_MEMBERSHIP_CURRENCY = "sek"


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        database_host="localhost",
        database_port=5432,
        database_name="aveli_test",
        database_user="postgres",
        database_password="postgres",
        **overrides,
    )


def _transaction_payload(
    *,
    transaction_id: str = "apple_tx_1",
    original_transaction_id: str = "apple_original_1",
    product_id: str = MEMBERSHIP_PRODUCT_ID,
    revocation_date: datetime | None = None,
) -> AppleVerifiedTransactionJWS:
    now = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    return AppleVerifiedTransactionJWS(
        provider_environment="sandbox",
        transaction_id=transaction_id,
        original_transaction_id=original_transaction_id,
        web_order_line_item_id="web-order-1",
        product_id=product_id,
        bundle_id="org.example.aveli",
        app_account_token="app-account-token",
        transaction_type="Auto-Renewable Subscription",
        ownership_type="PURCHASED",
        purchase_date=now,
        original_purchase_date=now - timedelta(days=30),
        expires_at=now + timedelta(days=30),
        revocation_date=revocation_date,
        revocation_reason="1" if revocation_date else None,
        signed_transaction_jws_hash="a" * 64,
        decoded_transaction={"transactionId": transaction_id, "productId": product_id},
    )


def _notification(
    notification_type: str = "DID_RENEW",
    *,
    subtype: str | None = None,
    product_id: str = MEMBERSHIP_PRODUCT_ID,
    transaction_id: str = "apple_tx_1",
    original_transaction_id: str = "apple_original_1",
    revocation_date: datetime | None = None,
) -> VerifiedAppStoreServerNotification:
    tx = _transaction_payload(
        transaction_id=transaction_id,
        original_transaction_id=original_transaction_id,
        product_id=product_id,
        revocation_date=revocation_date,
    )
    return VerifiedAppStoreServerNotification(
        provider_environment="sandbox",
        notification_uuid=f"notification-{notification_type.lower()}-{transaction_id}",
        notification_type=notification_type,
        subtype=subtype,
        version="2.0",
        signed_date=datetime(2026, 6, 10, 12, 1, tzinfo=timezone.utc),
        bundle_id="org.example.aveli",
        app_apple_id="1234567890",
        bundle_version="1",
        transaction_id=tx.transaction_id,
        original_transaction_id=tx.original_transaction_id,
        product_id=tx.product_id,
        signed_payload_hash="b" * 64,
        signed_transaction_jws_hash=tx.signed_transaction_jws_hash,
        signed_renewal_info_jws_hash=None,
        decoded_payload={
            "notificationType": notification_type,
            "notificationUUID": f"notification-{notification_type.lower()}",
        },
        transaction=tx,
    )


def _stored(
    notification: VerifiedAppStoreServerNotification,
    *,
    replayed: bool = False,
    processing_status: str = "stored",
) -> AppleAppStoreNotificationStoreResult:
    return AppleAppStoreNotificationStoreResult(
        record=AppleAppStoreNotificationRecord(
            id="stored-notification-id",
            provider_environment=notification.provider_environment,
            notification_uuid=notification.notification_uuid,
            notification_type=notification.notification_type,
            subtype=notification.subtype,
            transaction_id=notification.transaction_id,
            original_transaction_id=notification.original_transaction_id,
            product_id=notification.product_id,
            signed_payload_hash=notification.signed_payload_hash,
            processing_status=processing_status,
            decoded_payload=notification.decoded_payload,
        ),
        replayed=replayed,
    )


def _context(
    *,
    product_key: str = "membership:month",
    order_id: str | None = None,
    course_id: str | None = None,
) -> settlement.AppleNotificationSettlementContext:
    return settlement.AppleNotificationSettlementContext(
        user_id=USER_ID,
        product_key=product_key,
        provider_mapping_id=PROVIDER_MAPPING_ID,
        order_id=order_id,
        course_id=course_id,
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
        store_product_type=(
            "non_consumable"
            if product_key.startswith("course:")
            else "auto_renewable_subscription"
        ),
    )


def _catalog_mapping(
    *,
    product_key: str = "membership:month",
    product_id: str = MEMBERSHIP_PRODUCT_ID,
) -> CatalogProviderMapping:
    return CatalogProviderMapping(
        id=PROVIDER_MAPPING_ID,
        product_key=product_key,
        provider="apple_iap",
        provider_environment="sandbox",
        platform="ios",
        provider_product_id=product_id,
        provider_price_id=None,
        store_product_type=(
            "non_consumable"
            if product_key.startswith("course:")
            else "auto_renewable_subscription"
        ),
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
        version_hash=None,
        active=True,
        sellable=True,
        metadata={},
    )


def _store_result() -> AppleVerifiedTransactionStoreResult:
    return AppleVerifiedTransactionStoreResult(
        record=AppleVerifiedTransactionRecord(
            id="verified-transaction-id",
            provider_environment="sandbox",
            transaction_id="apple_tx_1",
            original_transaction_id="apple_original_1",
            product_id=MEMBERSHIP_PRODUCT_ID,
            bundle_id="org.example.aveli",
            signed_transaction_jws_hash="a" * 64,
            decoded_transaction={},
            verification_source="app_store_server_notification",
            verification_status="verified",
        ),
        replayed=True,
    )


class FakeClaim:
    def __init__(
        self,
        *,
        status: str = "claimed",
        record: PurchaseSettlementEventRecord | None = None,
    ) -> None:
        self.status = status
        self.record = record
        self.released = False

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def processing(self) -> bool:
        return self.status == "processing"

    async def release(self) -> None:
        self.released = True


class FakeConnection:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class FakeConnectionContext:
    async def __aenter__(self) -> FakeConnection:
        return FakeConnection()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


def _ledger(event: CanonicalPurchaseEvent) -> PurchaseSettlementEventRecord:
    identity = settlement_event_identity(event, provider_environment="sandbox")
    return PurchaseSettlementEventRecord(
        id="ledger-id",
        idempotency_key=identity.idempotency_key,
        provider=identity.provider,
        provider_environment=identity.provider_environment,
        provider_event_id=identity.provider_event_id,
        fingerprint_hash=identity.fingerprint_hash,
        status="received",
        canonical_event=identity.canonical_event,
        settlement_result=None,
        order_id=None,
        payment_id=None,
    )


def _completed_record(event: CanonicalPurchaseEvent) -> PurchaseSettlementEventRecord:
    identity = settlement_event_identity(event, provider_environment="sandbox")
    return PurchaseSettlementEventRecord(
        id="ledger-id",
        idempotency_key=identity.idempotency_key,
        provider=identity.provider,
        provider_environment=identity.provider_environment,
        provider_event_id=identity.provider_event_id,
        fingerprint_hash=identity.fingerprint_hash,
        status="settled",
        canonical_event=identity.canonical_event,
        settlement_result={"detail": "already_done", "membership_id": "membership-id"},
        order_id=None,
        payment_id=None,
    )


@pytest.fixture
def settlement_harness(monkeypatch):
    calls: dict[str, list[Any]] = {
        "notification_status": [],
        "membership_upserts": [],
        "ledger_completed": [],
        "course_revocations": [],
        "payments": [],
    }

    async def fake_resolve(notification):
        del notification
        return _context()

    async def fake_store_verified(*args, **kwargs):
        del args, kwargs
        return _store_result()

    async def fake_mapping(**kwargs):
        return _catalog_mapping(product_id=kwargs["provider_product_id"])

    async def fake_mark_notification(**kwargs):
        calls["notification_status"].append(kwargs)
        return _stored(
            _notification(),
            processing_status=kwargs["processing_status"],
        ).record

    async def fake_claim(identity):
        del identity
        return FakeClaim()

    async def fake_create_event(event, **kwargs):
        del kwargs
        return _ledger(event)

    async def fake_mark_completed(idempotency_key, **kwargs):
        calls["ledger_completed"].append(
            {"idempotency_key": idempotency_key, **kwargs}
        )
        return PurchaseSettlementEventRecord(
            id="ledger-id",
            idempotency_key=idempotency_key,
            provider="apple_iap",
            provider_environment="sandbox",
            provider_event_id="provider-event-id",
            fingerprint_hash="c" * 64,
            status=kwargs.get("status", "settled"),
            canonical_event={},
            settlement_result=kwargs.get("settlement_result"),
            order_id=kwargs.get("order_id"),
            payment_id=kwargs.get("payment_id"),
        )

    monkeypatch.setattr(settlement, "resolve_trusted_notification_context", fake_resolve)
    monkeypatch.setattr(
        settlement.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store_verified,
    )
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_mapping,
    )
    monkeypatch.setattr(
        settlement.apple_app_store_notifications,
        "mark_notification_processing_status",
        fake_mark_notification,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "create_received_settlement_event",
        fake_create_event,
    )
    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "mark_settlement_event_completed",
        fake_mark_completed,
    )
    monkeypatch.setattr(
        settlement.pool,
        "connection",
        lambda *args, **kwargs: FakeConnectionContext(),
    )
    return calls


def test_notification_settlement_flag_defaults_off() -> None:
    parsed = _settings()

    assert parsed.apple_app_store_notification_settlement_enabled is False


@pytest.mark.anyio("asyncio")
async def test_did_renew_resolved_membership_settles_once(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("DID_RENEW")
    membership_calls: list[dict[str, Any]] = []

    async def fake_membership_settlement(**kwargs):
        membership_calls.append(kwargs)
        return AppleMembershipSettlementResult(
            status="settled",
            replayed=False,
            order_id="order-id",
            payment_id="payment-id",
            membership_id="membership-id",
            intro_enrollment_count=0,
            membership_active=True,
        )

    monkeypatch.setattr(
        settlement,
        "settle_verified_apple_membership_purchase",
        fake_membership_settlement,
    )

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "settled"
    assert len(membership_calls) == 1
    verified = membership_calls[0]["verified"]
    assert verified.evidence_shape.provider_event_id == (
        f"app_store_notification:{notification.notification_uuid}"
    )
    assert settlement_harness["notification_status"][0]["processing_status"] == "stored"


@pytest.mark.anyio("asyncio")
async def test_duplicate_notification_uuid_replays_without_duplicate_mutation(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("EXPIRED")
    event = settlement._canonical_notification_event(  # noqa: SLF001
        notification,
        context=_context(),
        event_type=settlement.PurchaseEventType.cancellation,
    )

    async def fake_claim(identity):
        del identity
        return FakeClaim(status="completed", record=_completed_record(event))

    async def fail_upsert(*args, **kwargs):
        del args, kwargs
        raise AssertionError("duplicate notification must not mutate membership")

    monkeypatch.setattr(
        settlement.settlement_events_repo,
        "claim_settlement_event",
        fake_claim,
    )
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fail_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification, replayed=True),
    )

    assert result.status == "replayed"
    assert result.replayed is True


@pytest.mark.anyio("asyncio")
async def test_did_change_renewal_status_disables_without_ending_current_access(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification(
        "DID_CHANGE_RENEWAL_STATUS",
        subtype="AUTO_RENEW_DISABLED",
    )

    async def fake_get_membership(user_id, **kwargs):
        del kwargs
        return {
            "membership_id": "membership-id",
            "user_id": user_id,
            "status": "active",
            "provider": "apple_iap",
            "provider_subscription_id": "apple_original_1",
            "effective_at": notification.transaction.purchase_date,
            "expires_at": notification.transaction.expires_at,
            "canceled_at": None,
        }

    async def fake_upsert(user_id, **kwargs):
        settlement_harness["membership_upserts"].append({"user_id": user_id, **kwargs})
        return {"membership_id": "membership-id", **kwargs}

    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fake_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "settled"
    update = settlement_harness["membership_upserts"][0]
    assert update["status"] == "canceled"
    assert update["ended_at"] is None
    assert update["expires_at"] == notification.transaction.expires_at


@pytest.mark.anyio("asyncio")
async def test_did_fail_to_renew_does_not_grant_access(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("DID_FAIL_TO_RENEW")

    async def fake_get_membership(*args, **kwargs):
        del args, kwargs
        return None

    async def fail_upsert(*args, **kwargs):
        del args, kwargs
        raise AssertionError("DID_FAIL_TO_RENEW must not grant membership")

    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fail_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "ignored"
    assert settlement_harness["notification_status"][-1]["processing_status"] == "ignored"


@pytest.mark.anyio("asyncio")
async def test_expired_marks_only_matching_apple_membership_expired(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("EXPIRED")

    async def fake_get_membership(user_id, **kwargs):
        del kwargs
        return {
            "membership_id": "membership-id",
            "user_id": user_id,
            "status": "active",
            "provider": "apple_iap",
            "provider_subscription_id": "apple_original_1",
            "effective_at": notification.transaction.purchase_date,
            "expires_at": notification.transaction.expires_at,
            "canceled_at": None,
        }

    async def fake_upsert(user_id, **kwargs):
        settlement_harness["membership_upserts"].append({"user_id": user_id, **kwargs})
        return {"membership_id": "membership-id", **kwargs}

    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fake_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "expired"
    update = settlement_harness["membership_upserts"][0]
    assert update["status"] == "expired"
    assert update["ended_at"] == notification.transaction.expires_at


@pytest.mark.anyio("asyncio")
async def test_expired_unmatched_membership_is_ignored_without_mutation(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("EXPIRED")

    async def fake_get_membership(user_id, **kwargs):
        del kwargs
        return {
            "membership_id": "membership-id",
            "user_id": user_id,
            "status": "active",
            "provider": "apple_iap",
            "provider_subscription_id": "different_original",
            "effective_at": notification.transaction.purchase_date,
            "expires_at": notification.transaction.expires_at,
            "canceled_at": None,
        }

    async def fail_upsert(*args, **kwargs):
        del args, kwargs
        raise AssertionError("unmatched Apple membership must not be mutated")

    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fail_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "ignored"
    assert settlement_harness["notification_status"][-1]["processing_status"] == "ignored"


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("notification_type", ["REFUND", "REVOKE"])
async def test_membership_refund_and_revoke_inactivate_access(
    monkeypatch,
    settlement_harness,
    notification_type: str,
) -> None:
    notification = _notification(notification_type)

    async def fake_get_membership(user_id, **kwargs):
        del kwargs
        return {
            "membership_id": "membership-id",
            "user_id": user_id,
            "status": "active",
            "provider": "apple_iap",
            "provider_subscription_id": "apple_original_1",
            "effective_at": notification.transaction.purchase_date,
            "expires_at": notification.transaction.expires_at,
            "canceled_at": None,
        }

    async def fake_upsert(user_id, **kwargs):
        settlement_harness["membership_upserts"].append({"user_id": user_id, **kwargs})
        return {"membership_id": "membership-id", **kwargs}

    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fake_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "revoked"
    assert settlement_harness["membership_upserts"][0]["status"] == "inactive"


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("notification_type", ["REFUND", "REVOKE"])
async def test_course_refund_and_revoke_revokes_enrollment_and_records_refund(
    monkeypatch,
    settlement_harness,
    notification_type: str,
) -> None:
    notification = _notification(
        notification_type,
        product_id=COURSE_PRODUCT_ID,
        transaction_id="course_tx_1",
        original_transaction_id="course_tx_1",
    )

    async def fake_resolve(_notification):
        return _context(
            product_key=COURSE_PRODUCT_KEY,
            order_id="order-id",
            course_id=COURSE_ID,
        )

    async def fake_mapping(**kwargs):
        return _catalog_mapping(
            product_key=COURSE_PRODUCT_KEY,
            product_id=kwargs["provider_product_id"],
        )

    async def fake_mark_refunded(order_id, **kwargs):
        del kwargs
        return {
            "id": order_id,
            "user_id": USER_ID,
            "course_id": COURSE_ID,
            "amount_cents": 19900,
            "currency": "sek",
            "status": "refunded",
            "previous_status": "paid",
            "metadata": {},
        }

    async def fake_revoke(order, **kwargs):
        del kwargs
        settlement_harness["course_revocations"].append(order)
        return [COURSE_ID]

    async def fake_record_payment(**kwargs):
        settlement_harness["payments"].append(kwargs)
        return {"id": "refund-payment-id"}

    monkeypatch.setattr(settlement, "resolve_trusted_notification_context", fake_resolve)
    monkeypatch.setattr(
        settlement.product_catalog,
        "resolve_provider_product_mapping",
        fake_mapping,
    )
    monkeypatch.setattr(settlement.orders_repo, "mark_order_refunded", fake_mark_refunded)
    monkeypatch.setattr(
        settlement.stripe_webhook_course_service,
        "revoke_paid_order_access",
        fake_revoke,
    )
    monkeypatch.setattr(settlement.payments_repo, "record_payment", fake_record_payment)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "revoked"
    assert settlement_harness["course_revocations"]
    assert settlement_harness["payments"][0]["status"] == "refunded"


@pytest.mark.anyio("asyncio")
async def test_unresolved_notification_stores_and_marks_ignored(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("DID_RENEW")

    async def fake_resolve(_notification):
        return None

    async def fail_membership_settlement(**kwargs):
        del kwargs
        raise AssertionError("unresolved notification cannot settle")

    monkeypatch.setattr(settlement, "resolve_trusted_notification_context", fake_resolve)
    monkeypatch.setattr(
        settlement,
        "settle_verified_apple_membership_purchase",
        fail_membership_settlement,
    )

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "ignored"
    assert settlement_harness["notification_status"][-1]["last_error"] == (
        "apple_notification_unresolved"
    )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("product_id", "product_key"),
    [
        (MEMBERSHIP_PRODUCT_ID, "membership:month"),
        (COURSE_PRODUCT_ID, COURSE_PRODUCT_KEY),
    ],
)
async def test_notification_cannot_create_first_time_access(
    monkeypatch,
    settlement_harness,
    product_id: str,
    product_key: str,
) -> None:
    notification = _notification("SUBSCRIBED", product_id=product_id)

    async def fake_resolve(_notification):
        return None

    async def fail_store_transaction(*args, **kwargs):
        del args, kwargs
        raise AssertionError(f"unresolved {product_key} notification cannot settle")

    monkeypatch.setattr(settlement, "resolve_trusted_notification_context", fake_resolve)
    monkeypatch.setattr(settlement, "_store_notification_transaction", fail_store_transaction)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "ignored"


@pytest.mark.anyio("asyncio")
async def test_revocation_date_overrides_active_notification_type(
    monkeypatch,
    settlement_harness,
) -> None:
    revocation_date = datetime(2026, 6, 10, 12, 2, tzinfo=timezone.utc)
    notification = _notification("DID_RENEW", revocation_date=revocation_date)

    async def fail_membership_payment(**kwargs):
        del kwargs
        raise AssertionError("revoked transaction must not use active payment path")

    async def fake_get_membership(user_id, **kwargs):
        del kwargs
        return {
            "membership_id": "membership-id",
            "user_id": user_id,
            "status": "active",
            "provider": "apple_iap",
            "provider_subscription_id": "apple_original_1",
            "effective_at": notification.transaction.purchase_date,
            "expires_at": notification.transaction.expires_at,
            "canceled_at": None,
        }

    async def fake_upsert(user_id, **kwargs):
        settlement_harness["membership_upserts"].append({"user_id": user_id, **kwargs})
        return {"membership_id": "membership-id", **kwargs}

    monkeypatch.setattr(
        settlement,
        "settle_verified_apple_membership_purchase",
        fail_membership_payment,
    )
    monkeypatch.setattr(settlement.memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(settlement.memberships_repo, "upsert_membership_record", fake_upsert)

    result = await settlement.process_app_store_server_notification(
        notification,
        stored=_stored(notification),
    )

    assert result.status == "revoked"
    assert settlement_harness["membership_upserts"][0]["status"] == "inactive"


@pytest.mark.anyio("asyncio")
async def test_signed_transaction_collision_fails_before_entitlement_mutation(
    monkeypatch,
    settlement_harness,
) -> None:
    notification = _notification("DID_RENEW")

    async def fake_store_verified(*args, **kwargs):
        del args, kwargs
        raise ApplePurchaseEvidenceCollisionError(
            "apple_verified_transaction_fingerprint_mismatch"
        )

    async def fail_membership_payment(**kwargs):
        del kwargs
        raise AssertionError("collision must fail before entitlement mutation")

    monkeypatch.setattr(
        settlement.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store_verified,
    )
    monkeypatch.setattr(
        settlement,
        "settle_verified_apple_membership_purchase",
        fail_membership_payment,
    )

    with pytest.raises(settlement.AppleAppStoreNotificationSettlementError) as caught:
        await settlement.process_app_store_server_notification(
            notification,
            stored=_stored(notification),
        )

    assert caught.value.detail == "apple_verified_transaction_fingerprint_mismatch"
    assert settlement_harness["notification_status"][-1]["processing_status"] == "failed"
