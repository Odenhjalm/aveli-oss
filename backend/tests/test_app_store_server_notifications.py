from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app
from app.repositories import apple_app_store_notifications
from app.repositories.apple_app_store_notifications import (
    AppleAppStoreNotificationCollisionError,
    AppleAppStoreNotificationRecord,
    AppleAppStoreNotificationStoreResult,
    store_notification,
)
from app.services.app_store_server_notifications import (
    AppStoreServerNotificationVerificationError,
    AppStoreServerNotificationVerifier,
)
from app.services.apple_jws_verifier import AppleJWSVerifier


ROOT = Path(__file__).resolve().parents[2]
SLOT_PATH = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0098_apple_jws_notification_substrate.sql"
)

TRANSACTION_PAYLOAD = {
    "bundleId": "org.example.aveli",
    "environment": "Sandbox",
    "transactionId": "100000000000001",
    "originalTransactionId": "100000000000000",
    "productId": "org.example.membership.monthly",
    "purchaseDate": 1780920000000,
}

NOTIFICATION_PAYLOAD = {
    "notificationType": "DID_RENEW",
    "subtype": "INITIAL_BUY",
    "notificationUUID": "notification-uuid-1",
    "version": "2.0",
    "signedDate": 1780920000000,
    "data": {
        "bundleId": "org.example.aveli",
        "environment": "Sandbox",
        "appAppleId": 1234567890,
        "bundleVersion": "1",
        "signedTransactionInfo": "transaction.header.signature",
    },
}


@pytest.fixture(autouse=True)
def _test_session_scope():
    yield "app-store-server-notifications-read-only"


@pytest.fixture(autouse=True)
def _temp_media_root():
    yield None


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub():
    yield None


def _decoder(signed_jws: str) -> dict[str, Any]:
    if signed_jws == "notification.header.signature":
        return NOTIFICATION_PAYLOAD
    if signed_jws == "transaction.header.signature":
        return TRANSACTION_PAYLOAD
    raise AssertionError(f"unexpected jws {signed_jws}")


def test_notification_verifier_maps_payload_and_nested_transaction() -> None:
    verifier = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    )

    verified = verifier.verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )

    assert verified.provider_environment == "sandbox"
    assert verified.notification_uuid == "notification-uuid-1"
    assert verified.notification_type == "DID_RENEW"
    assert verified.subtype == "INITIAL_BUY"
    assert verified.transaction_id == "100000000000001"
    assert verified.original_transaction_id == "100000000000000"
    assert verified.product_id == "org.example.membership.monthly"
    assert verified.signed_payload_hash != verified.signed_transaction_jws_hash


def test_notification_wrong_bundle_or_environment_fails_closed() -> None:
    verifier = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    )

    with pytest.raises(
        AppStoreServerNotificationVerificationError,
        match="bundle_id_mismatch",
    ):
        verifier.verify_notification(
            "notification.header.signature",
            expected_bundle_id="com.other",
            expected_environment="sandbox",
        )

    with pytest.raises(
        AppStoreServerNotificationVerificationError,
        match="environment_mismatch",
    ):
        verifier.verify_notification(
            "notification.header.signature",
            expected_bundle_id="org.example.aveli",
            expected_environment="production",
        )


@dataclass
class _Cursor:
    conn: "_Connection"
    row: dict[str, Any] | None = None

    async def __aenter__(self) -> "_Cursor":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, query: str, params: tuple[Any, ...]) -> None:
        if query.lstrip().lower().startswith("insert"):
            environment, notification_uuid = params[0], params[1]
            key = (environment, notification_uuid)
            if key in self.conn.rows:
                self.row = None
                return
            row = {
                "id": f"notification-{len(self.conn.rows) + 1}",
                "provider_environment": environment,
                "notification_uuid": notification_uuid,
                "notification_type": params[2],
                "subtype": params[3],
                "transaction_id": params[9],
                "original_transaction_id": params[10],
                "product_id": params[11],
                "signed_payload_hash": params[15],
                "processing_status": "stored",
                "decoded_payload": dict(getattr(params[18], "obj", params[18])),
            }
            self.conn.rows[key] = row
            self.row = row
            return

        environment, notification_uuid = params
        self.row = self.conn.rows.get((environment, notification_uuid))

    async def fetchone(self) -> dict[str, Any] | None:
        return self.row


class _Connection:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}

    def cursor(self, **kwargs: object) -> _Cursor:
        del kwargs
        return _Cursor(self)


@pytest.mark.anyio("asyncio")
async def test_duplicate_notification_uuid_replay_is_idempotent() -> None:
    verifier = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    )
    notification = verifier.verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )
    conn = _Connection()

    first = await store_notification(notification, conn=conn)
    second = await store_notification(notification, conn=conn)

    assert first.replayed is False
    assert second.replayed is True
    assert first.record.id == second.record.id
    assert len(conn.rows) == 1


@pytest.mark.anyio("asyncio")
async def test_duplicate_notification_payload_mismatch_fails_closed() -> None:
    verifier = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    )
    notification = verifier.verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )
    conn = _Connection()
    await store_notification(notification, conn=conn)

    changed = verifier.verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )
    object.__setattr__(changed, "signed_payload_hash", "b" * 64)

    with pytest.raises(
        AppleAppStoreNotificationCollisionError,
        match="fingerprint_mismatch",
    ):
        await store_notification(changed, conn=conn)


@pytest.mark.anyio("asyncio")
async def test_notification_route_stores_only_without_entitlement_mutation(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_app_store_notifications_enabled", True)
    monkeypatch.setattr(
        settings,
        "apple_app_store_notification_settlement_enabled",
        False,
        raising=True,
    )
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli")
    monkeypatch.setattr(settings, "apple_app_store_server_environment", "sandbox")

    class FakeVerifier:
        def verify_notification(self, signed_payload, **kwargs):
            assert signed_payload == "notification.header.signature"
            assert kwargs == {
                "expected_bundle_id": "org.example.aveli",
                "expected_environment": "sandbox",
            }
            return AppStoreServerNotificationVerifier(
                jws_verifier=AppleJWSVerifier(decoder=_decoder)
            ).verify_notification(
                signed_payload,
                expected_bundle_id="org.example.aveli",
                expected_environment="sandbox",
            )

    async def fake_store(notification, **kwargs):
        assert kwargs == {}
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
                processing_status="stored",
                decoded_payload=notification.decoded_payload,
            ),
            replayed=False,
        )

    monkeypatch.setattr(
        "app.routes.app_store_server_notifications.AppStoreServerNotificationVerifier",
        lambda: FakeVerifier(),
    )
    monkeypatch.setattr(
        apple_app_store_notifications,
        "store_notification",
        fake_store,
    )
    monkeypatch.setattr(
        "app.routes.app_store_server_notifications.process_app_store_server_notification",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("settlement must stay disabled when flag is off")
        ),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/app-store-server/notifications/v2",
            json={"signedPayload": "notification.header.signature"},
        )

    assert response.status_code == 202
    assert response.json() == {
        "status": "stored",
        "notification_uuid": "notification-uuid-1",
        "replayed": False,
    }


@pytest.mark.anyio("asyncio")
async def test_notification_route_processes_settlement_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_app_store_notifications_enabled", True)
    monkeypatch.setattr(
        settings,
        "apple_app_store_notification_settlement_enabled",
        True,
        raising=True,
    )
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli")
    monkeypatch.setattr(settings, "apple_app_store_server_environment", "sandbox")

    notification = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    ).verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )
    settlement_calls: list[tuple[str, str]] = []

    class FakeVerifier:
        def verify_notification(self, *_args, **_kwargs):
            return notification

    async def fake_store(stored_notification):
        return AppleAppStoreNotificationStoreResult(
            record=AppleAppStoreNotificationRecord(
                id="stored-notification-id",
                provider_environment=stored_notification.provider_environment,
                notification_uuid=stored_notification.notification_uuid,
                notification_type=stored_notification.notification_type,
                subtype=stored_notification.subtype,
                transaction_id=stored_notification.transaction_id,
                original_transaction_id=stored_notification.original_transaction_id,
                product_id=stored_notification.product_id,
                signed_payload_hash=stored_notification.signed_payload_hash,
                processing_status="stored",
                decoded_payload=stored_notification.decoded_payload,
            ),
            replayed=False,
        )

    async def fake_settle(settled_notification, *, stored):
        settlement_calls.append((settled_notification.notification_uuid, stored.record.id))

    monkeypatch.setattr(
        "app.routes.app_store_server_notifications.AppStoreServerNotificationVerifier",
        lambda: FakeVerifier(),
    )
    monkeypatch.setattr(
        apple_app_store_notifications,
        "store_notification",
        fake_store,
    )
    monkeypatch.setattr(
        "app.routes.app_store_server_notifications.process_app_store_server_notification",
        fake_settle,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/app-store-server/notifications/v2",
            json={"signedPayload": "notification.header.signature"},
        )

    assert response.status_code == 202
    assert response.json()["status"] == "stored"
    assert settlement_calls == [("notification-uuid-1", "stored-notification-id")]


@pytest.mark.anyio("asyncio")
async def test_notification_route_replay_ack_is_safe(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_app_store_notifications_enabled", True)
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli")
    monkeypatch.setattr(settings, "apple_app_store_server_environment", "sandbox")

    notification = AppStoreServerNotificationVerifier(
        jws_verifier=AppleJWSVerifier(decoder=_decoder)
    ).verify_notification(
        "notification.header.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )

    class FakeVerifier:
        def verify_notification(self, *_args, **_kwargs):
            return notification

    async def fake_store(_notification):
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
                processing_status="stored",
                decoded_payload=notification.decoded_payload,
            ),
            replayed=True,
        )

    monkeypatch.setattr(
        "app.routes.app_store_server_notifications.AppStoreServerNotificationVerifier",
        lambda: FakeVerifier(),
    )
    monkeypatch.setattr(
        apple_app_store_notifications,
        "store_notification",
        fake_store,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/app-store-server/notifications/v2",
            json={"signedPayload": "notification.header.signature"},
        )

    assert response.status_code == 202
    assert response.json()["status"] == "replayed"
    assert response.json()["replayed"] is True


@pytest.mark.anyio("asyncio")
async def test_notification_route_malformed_payload_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_app_store_notifications_enabled", True)
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli")
    monkeypatch.setattr(settings, "apple_app_store_server_environment", "sandbox")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/app-store-server/notifications/v2",
            json={"signedPayload": "not-a-signed-payload"},
        )

    assert response.status_code == 400
    assert "compact_signature_required" in response.json()["detail"]


def test_apple_jws_notification_slot_is_inert_additive_substrate() -> None:
    source = SLOT_PATH.read_text(encoding="utf-8").lower()

    assert "create table if not exists app.apple_verified_transactions" in source
    assert "create table if not exists app.apple_app_store_notifications" in source
    assert "unique (provider_environment, transaction_id)" in source
    assert "unique (provider_environment, notification_uuid)" in source
    assert "decoded_transaction jsonb" in source
    assert "decoded_payload jsonb" in source
    assert "signed_transaction_jws_hash text not null" in source
    assert "signed_payload_hash text not null" in source
    assert "create table if not exists app.orders" not in source
    assert "insert into app.orders" not in source
    assert "insert into app.payments" not in source
    assert "insert into app.memberships" not in source
    assert "insert into app.course_enrollments" not in source
    assert "insert into app.purchase_settlement_events" not in source
    assert "update app.purchase_settlement_events" not in source
