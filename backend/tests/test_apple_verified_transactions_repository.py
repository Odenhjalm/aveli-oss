from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.repositories.apple_purchase_evidence import (
    ApplePurchaseEvidenceCollisionError,
    store_verified_transaction,
)
from app.services.apple_jws_verifier import (
    APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    AppleVerifiedTransactionJWS,
    xcode_storekit_testing_original_transaction_id,
    xcode_storekit_testing_transaction_id,
)


def _verified_transaction(**overrides: object) -> AppleVerifiedTransactionJWS:
    payload = {
        "provider_environment": "sandbox",
        "transaction_id": "100000000000001",
        "original_transaction_id": "100000000000000",
        "web_order_line_item_id": "200000000000001",
        "product_id": "org.example.membership.monthly",
        "bundle_id": "org.example.aveli",
        "app_account_token": "11111111-1111-5111-8111-111111111111",
        "transaction_type": "Auto-Renewable Subscription",
        "ownership_type": "PURCHASED",
        "purchase_date": datetime(2026, 6, 8, 7, 20, tzinfo=timezone.utc),
        "original_purchase_date": datetime(2026, 6, 8, 6, 20, tzinfo=timezone.utc),
        "expires_at": datetime(2026, 7, 8, 7, 20, tzinfo=timezone.utc),
        "revocation_date": None,
        "revocation_reason": None,
        "signed_transaction_jws_hash": "a" * 64,
        "decoded_transaction": {
            "transactionId": "100000000000001",
            "environment": "Sandbox",
            "productId": "org.example.membership.monthly",
            "bundleId": "org.example.aveli",
        },
    }
    payload.update(overrides)
    return AppleVerifiedTransactionJWS(**payload)


def _xcode_decoded_transaction(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "bundleId": "org.example.aveli",
        "environment": "Xcode",
        "transactionId": "0",
        "originalTransactionId": "0",
        "webOrderLineItemId": "0",
        "productId": "org.example.membership.monthly",
        "appAccountToken": "11111111-1111-5111-8111-111111111111",
        "type": "Auto-Renewable Subscription",
        "inAppOwnershipType": "PURCHASED",
        "purchaseDate": 1780920000000,
        "originalPurchaseDate": 1780916400000,
        "expiresDate": 1783512000000,
    }
    payload.update(overrides)
    return payload


def _xcode_verified_transaction(**overrides: object) -> AppleVerifiedTransactionJWS:
    decoded_transaction = _xcode_decoded_transaction(
        **dict(overrides.pop("decoded_transaction_overrides", {}))
    )
    return _verified_transaction(
        provider_environment="sandbox",
        transaction_id=xcode_storekit_testing_transaction_id(decoded_transaction),
        original_transaction_id=xcode_storekit_testing_original_transaction_id(
            decoded_transaction
        ),
        web_order_line_item_id=str(decoded_transaction["webOrderLineItemId"]),
        product_id=str(decoded_transaction["productId"]),
        bundle_id=str(decoded_transaction["bundleId"]),
        app_account_token=str(decoded_transaction["appAccountToken"]),
        purchase_date=datetime.fromtimestamp(
            int(decoded_transaction["purchaseDate"]) / 1000,
            tz=timezone.utc,
        ),
        original_purchase_date=datetime.fromtimestamp(
            int(decoded_transaction["originalPurchaseDate"]) / 1000,
            tz=timezone.utc,
        ),
        decoded_transaction=decoded_transaction,
        trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
        raw_transaction_id=str(decoded_transaction["transactionId"]),
        raw_original_transaction_id=str(decoded_transaction["originalTransactionId"]),
        **overrides,
    )


class _Cursor:
    def __init__(self, conn: "_Connection") -> None:
        self.conn = conn
        self._row: dict[str, Any] | None = None

    async def __aenter__(self) -> "_Cursor":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, query: str, params: tuple[Any, ...]) -> None:
        if query.lstrip().lower().startswith("insert"):
            environment, transaction_id = params[0], params[1]
            key = (environment, transaction_id)
            if key in self.conn.rows:
                self._row = None
                return
            row = {
                "id": f"row-{len(self.conn.rows) + 1}",
                "provider_environment": environment,
                "transaction_id": transaction_id,
                "original_transaction_id": params[2],
                "product_id": params[4],
                "bundle_id": params[9],
                "signed_transaction_jws_hash": params[17],
                "decoded_transaction": dict(getattr(params[18], "obj", params[18])),
                "verification_source": params[19],
                "verification_status": "verified",
            }
            self.conn.rows[key] = row
            self._row = row
            return

        environment, transaction_id = params
        self._row = self.conn.rows.get((environment, transaction_id))

    async def fetchone(self) -> dict[str, Any] | None:
        return self._row


class _Connection:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}

    def cursor(self, **kwargs: object) -> _Cursor:
        del kwargs
        return _Cursor(self)


@pytest.mark.anyio("asyncio")
async def test_duplicate_verified_transaction_insert_is_idempotent() -> None:
    conn = _Connection()
    verified = _verified_transaction()

    first = await store_verified_transaction(verified, conn=conn)
    second = await store_verified_transaction(verified, conn=conn)

    assert first.replayed is False
    assert second.replayed is True
    assert first.record.id == second.record.id
    assert len(conn.rows) == 1


@pytest.mark.anyio("asyncio")
async def test_sandbox_and_production_transaction_ids_do_not_collide() -> None:
    conn = _Connection()

    sandbox = await store_verified_transaction(_verified_transaction(), conn=conn)
    production = await store_verified_transaction(
        _verified_transaction(provider_environment="production"),
        conn=conn,
    )

    assert sandbox.replayed is False
    assert production.replayed is False
    assert len(conn.rows) == 2


@pytest.mark.anyio("asyncio")
async def test_duplicate_verified_transaction_fingerprint_mismatch_fails_closed() -> (
    None
):
    conn = _Connection()

    await store_verified_transaction(_verified_transaction(), conn=conn)

    with pytest.raises(
        ApplePurchaseEvidenceCollisionError,
        match="fingerprint_mismatch",
    ):
        await store_verified_transaction(
            _verified_transaction(signed_transaction_jws_hash="b" * 64),
            conn=conn,
        )


@pytest.mark.anyio("asyncio")
async def test_xcode_storekit_testing_reused_low_transaction_id_is_separated() -> None:
    conn = _Connection()

    first = await store_verified_transaction(
        _xcode_verified_transaction(signed_transaction_jws_hash="a" * 64),
        conn=conn,
    )
    second = await store_verified_transaction(
        _xcode_verified_transaction(
            decoded_transaction_overrides={"purchaseDate": 1780920300000},
            signed_transaction_jws_hash="b" * 64,
        ),
        conn=conn,
    )

    assert first.replayed is False
    assert second.replayed is False
    assert first.record.transaction_id != second.record.transaction_id
    assert len(conn.rows) == 2


@pytest.mark.anyio("asyncio")
async def test_xcode_storekit_testing_resigned_same_identity_replays() -> None:
    conn = _Connection()

    await store_verified_transaction(
        _xcode_verified_transaction(signed_transaction_jws_hash="a" * 64),
        conn=conn,
    )
    replay = await store_verified_transaction(
        _xcode_verified_transaction(signed_transaction_jws_hash="b" * 64),
        conn=conn,
    )

    assert replay.replayed is True
    assert len(conn.rows) == 1
