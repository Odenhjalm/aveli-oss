from __future__ import annotations

from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest

from app.config import settings
from app.services.app_review_audit_store import get_default_audit_event_store
from app.repositories.apple_purchase_evidence import (
    AppleVerifiedTransactionRecord,
    AppleVerifiedTransactionStoreResult,
)
from app.schemas.native_payments import AppleIapPurchaseEvidence
from app.services import apple_membership_jws_verification as membership_jws
from app.services import apple_storekit2_verification as storekit2
from app.services.apple_app_store_server_api import (
    AppleAppStoreServerTransactionInfo,
)
from app.services.apple_iap_adapter import (
    AppleIapVerifiedPurchase,
    NativePaymentAdapterError,
)
from app.services.apple_jws_verifier import (
    APPLE_JWS_TRUST_SOURCE_APPLE_ROOT,
    APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    AppleJWSVerifier,
)
from app.services.product_mapping import ProductMapping


USER_ID = "11111111-1111-4111-8111-111111111111"
SIGNED_JWS = "header.payload.signature"
API_SIGNED_JWS = "api.payload.signature"
APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS = 12900
APPLE_MEMBERSHIP_CURRENCY = "sek"


def _binding_token(user_id: str = USER_ID) -> str:
    return str(uuid5(NAMESPACE_URL, f"aveli:native-purchase-binding:{user_id}"))


def _mapping() -> ProductMapping:
    return ProductMapping(
        product_key="membership:month",
        apple_product_id="org.example.membership.monthly",
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
    )


def _course_mapping() -> ProductMapping:
    return ProductMapping(
        product_key="course:11111111-2222-4333-8444-555555555555:purchase",
        apple_product_id="org.example.course.one",
        amount_cents=19900,
        currency="sek",
    )


def _transaction_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "bundleId": "org.example.aveli",
        "environment": "Sandbox",
        "transactionId": "100000000000001",
        "originalTransactionId": "100000000000000",
        "webOrderLineItemId": "200000000000001",
        "productId": "org.example.membership.monthly",
        "appAccountToken": _binding_token(),
        "type": "Auto-Renewable Subscription",
        "inAppOwnershipType": "PURCHASED",
        "purchaseDate": 1893499200000,
        "originalPurchaseDate": 1893412800000,
        "expiresDate": 1896177600000,
    }
    payload.update(overrides)
    return payload


def _verified_transaction_jws(
    *,
    payload: dict[str, object] | None = None,
    trust_source: str = APPLE_JWS_TRUST_SOURCE_APPLE_ROOT,
):
    verifier = AppleJWSVerifier(decoder=lambda _jws: payload or _transaction_payload())
    return verifier.normalize_verified_transaction(
        payload or _transaction_payload(),
        signed_transaction_jws=SIGNED_JWS,
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
        trust_source=trust_source,
    )


def _course_transaction_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "bundleId": "org.example.aveli",
        "environment": "Sandbox",
        "transactionId": "300000000000001",
        "originalTransactionId": "300000000000001",
        "productId": "org.example.course.one",
        "appAccountToken": _binding_token(),
        "type": "Non-Consumable",
        "inAppOwnershipType": "PURCHASED",
        "purchaseDate": 1780920000000,
        "originalPurchaseDate": 1780920000000,
    }
    payload.update(overrides)
    return payload


def _evidence(**overrides: object) -> AppleIapPurchaseEvidence:
    payload = {
        "product_id": "org.example.membership.monthly",
        "transaction_id": "100000000000001",
        "original_transaction_id": "100000000000000",
        "app_account_token": _binding_token(),
        "signed_transaction_jws": SIGNED_JWS,
        "raw_payload_reference": "storekit:100000000000001",
    }
    payload.update(overrides)
    return AppleIapPurchaseEvidence.model_validate(payload)


def _course_evidence(**overrides: object) -> AppleIapPurchaseEvidence:
    payload = {
        "product_id": "org.example.course.one",
        "transaction_id": "300000000000001",
        "original_transaction_id": "300000000000001",
        "app_account_token": _binding_token(),
        "signed_transaction_jws": SIGNED_JWS,
        "raw_payload_reference": "storekit:300000000000001",
    }
    payload.update(overrides)
    return AppleIapPurchaseEvidence.model_validate(payload)


def _store_result(*, replayed: bool = False) -> AppleVerifiedTransactionStoreResult:
    return AppleVerifiedTransactionStoreResult(
        record=AppleVerifiedTransactionRecord(
            id="apple-evidence-row",
            provider_environment="sandbox",
            transaction_id="100000000000001",
            original_transaction_id="100000000000000",
            product_id="org.example.membership.monthly",
            bundle_id="org.example.aveli",
            signed_transaction_jws_hash="a" * 64,
            decoded_transaction=_transaction_payload(),
            verification_source="storekit2_signed_transaction_jws",
            verification_status="verified",
        ),
        replayed=replayed,
    )


class FakeAppStoreServerAPIClient:
    def __init__(self, signed_transaction_info: str = API_SIGNED_JWS) -> None:
        self.signed_transaction_info = signed_transaction_info
        self.calls: list[str] = []

    async def get_transaction_info(
        self,
        transaction_id: str,
    ) -> AppleAppStoreServerTransactionInfo:
        self.calls.append(transaction_id)
        return AppleAppStoreServerTransactionInfo(
            signed_transaction_info=self.signed_transaction_info
        )


def _enable_app_store_server_api(monkeypatch) -> None:
    monkeypatch.setattr(
        settings, "apple_app_store_server_api_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_issuer_id",
        "issuer-id",
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_key_id",
        "KEY123",
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_private_key_pem",
        "unused-by-fake-client",
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_environment",
        "sandbox",
        raising=True,
    )


@pytest.mark.anyio("asyncio")
async def test_membership_jws_path_returns_apple_iap_verified_purchase_and_stores(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "product_key": kwargs["product_key"],
                "user_id": kwargs["user_id"],
                "verification_source": kwargs["verification_source"],
            }
        )
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await membership_jws.verify_apple_membership_purchase_with_jws(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
    )

    assert isinstance(verified, AppleIapVerifiedPurchase)
    assert verified.environment == "sandbox"
    assert verified.bundle_id == "org.example.aveli"
    assert verified.provider_transaction_id == "100000000000001"
    assert verified.provider_original_transaction_id == "100000000000000"
    assert verified.transaction.purchase_date == datetime(
        2030,
        1,
        1,
        12,
        0,
        tzinfo=timezone.utc,
    )
    assert verified.transaction.expires_at == datetime(
        2030,
        2,
        1,
        12,
        0,
        tzinfo=timezone.utc,
    )
    assert verified.evidence_shape.settleable is True
    assert calls == [
        {
            "transaction_id": "100000000000001",
            "product_key": "membership:month",
            "user_id": USER_ID,
            "verification_source": "storekit2_signed_transaction_jws",
        }
    ]


@pytest.mark.anyio("asyncio")
async def test_membership_jws_only_evidence_derives_transaction_identity(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "original_transaction_id": verified.original_transaction_id,
                "product_id": verified.product_id,
                "product_key": kwargs["product_key"],
                "user_id": kwargs["user_id"],
            }
        )
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await membership_jws.verify_apple_membership_purchase_with_jws(
        _evidence(
            product_id=None,
            transaction_id=None,
            original_transaction_id=None,
            app_account_token=None,
            raw_payload_reference=None,
        ),
        user_id=USER_ID,
        mapping=_mapping(),
        verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
    )

    assert verified.provider_transaction_id == "100000000000001"
    assert verified.provider_original_transaction_id == "100000000000000"
    assert verified.evidence_shape.provider_event_id == "100000000000001"
    assert verified.evidence_shape.raw_payload_reference == "storekit:100000000000001"
    assert verified.evidence_shape.product_id == "org.example.membership.monthly"
    assert calls == [
        {
            "transaction_id": "100000000000001",
            "original_transaction_id": "100000000000000",
            "product_id": "org.example.membership.monthly",
            "product_key": "membership:month",
            "user_id": USER_ID,
        }
    ]


@pytest.mark.anyio("asyncio")
async def test_membership_jws_client_raw_payload_reference_mismatch_fails_closed(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("mismatched raw payload reference must not be stored")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await membership_jws.verify_apple_membership_purchase_with_jws(
            _evidence(raw_payload_reference="storekit:different-transaction"),
            user_id=USER_ID,
            mapping=_mapping(),
            verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
        )

    assert caught.value.detail == "apple_raw_payload_reference_mismatch"


@pytest.mark.anyio("asyncio")
async def test_membership_jws_replay_store_result_is_idempotent(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)

    async def fake_store(*args, **kwargs):
        del args, kwargs
        return _store_result(replayed=True)

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await membership_jws.verify_apple_membership_purchase_with_jws(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
    )

    assert verified.active is True
    assert verified.provider_transaction_id == "100000000000001"


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("payload_override", "expected_detail"),
    [
        ({"transactionId": "different_transaction"}, "apple_transaction_id_mismatch"),
        ({"productId": "org.example.membership.annual"}, "apple_product_mismatch"),
        ({"environment": "Production"}, "apple_jws_environment_mismatch"),
        ({"bundleId": "com.other"}, "apple_jws_bundle_id_mismatch"),
        (
            {"appAccountToken": "22222222-2222-4222-8222-222222222222"},
            "apple_app_account_token_mismatch",
        ),
    ],
)
async def test_membership_jws_mismatches_fail_closed(
    monkeypatch,
    payload_override: dict[str, object],
    expected_detail: str,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("mismatched JWS evidence must not be stored")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await membership_jws.verify_apple_membership_purchase_with_jws(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            verifier=AppleJWSVerifier(
                decoder=lambda _jws: _transaction_payload(**payload_override)
            ),
        )

    assert caught.value.detail == expected_detail


@pytest.mark.anyio("asyncio")
async def test_membership_jws_missing_signed_transaction_fails_closed() -> None:
    with pytest.raises(NativePaymentAdapterError) as caught:
        await membership_jws.verify_apple_membership_purchase_with_jws(
            _evidence(signed_transaction_jws=None, receipt_data="legacy-receipt"),
            user_id=USER_ID,
            mapping=_mapping(),
            verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
        )

    assert caught.value.status_code == 422
    assert caught.value.detail == "apple_signed_transaction_jws_required"


@pytest.mark.anyio("asyncio")
async def test_storekit2_course_purchase_returns_verified_purchase_and_stores(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "product_key": kwargs["product_key"],
                "user_id": kwargs["user_id"],
                "verification_source": kwargs["verification_source"],
            }
        )
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )
    flow_id = str(uuid4())

    verified = await storekit2.verify_apple_storekit2_purchase(
        _course_evidence(),
        user_id=USER_ID,
        mapping=_course_mapping(),
        product_type="course_purchase",
        verifier=AppleJWSVerifier(decoder=lambda _jws: _course_transaction_payload()),
        flow_id=flow_id,
        request_id="req-storekit2-course-success",
    )

    assert isinstance(verified, AppleIapVerifiedPurchase)
    assert verified.active is True
    assert verified.transaction.expires_at is None
    assert verified.evidence_shape.product_key == (
        "course:11111111-2222-4333-8444-555555555555:purchase"
    )
    assert verified.evidence_shape.settleable is True
    assert calls == [
        {
            "transaction_id": "300000000000001",
            "product_key": "course:11111111-2222-4333-8444-555555555555:purchase",
            "user_id": USER_ID,
            "verification_source": "storekit2_signed_transaction_jws",
        }
    ]
    stored = get_default_audit_event_store().list_by_flow_id(flow_id)
    stages = [event["stage"] for event in stored]
    assert stages == [
        "APPLE_VERIFY_START",
        "APPLE_RESPONSE_RECEIVED",
        "VALIDATION_RESULT",
    ]
    assert {event["flow_id"] for event in stored} == {flow_id}
    assert stored[-1]["success"] is True
    assert stored[-1]["settleable"] is True
    assert stored[-1]["transaction_id"] == "300000000000001"


@pytest.mark.anyio("asyncio")
async def test_storekit2_revoked_transaction_fails_before_settlement(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)

    async def fake_store(*args, **kwargs):
        del args, kwargs
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await storekit2.verify_apple_storekit2_purchase(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            product_type="membership_subscription",
            verifier=AppleJWSVerifier(
                decoder=lambda _jws: _transaction_payload(revocationDate=1780923600000)
            ),
        )

    assert caught.value.status_code == 409
    assert caught.value.detail == "apple_transaction_revoked"


@pytest.mark.anyio("asyncio")
async def test_storekit2_app_store_server_api_corroborates_membership_and_stores_api_source(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    _enable_app_store_server_api(monkeypatch)
    api_client = FakeAppStoreServerAPIClient()
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "product_key": kwargs["product_key"],
                "user_id": kwargs["user_id"],
                "verification_source": kwargs["verification_source"],
            }
        )
        return _store_result()

    def decoder(signed_jws: str):
        if signed_jws == SIGNED_JWS:
            return _transaction_payload()
        if signed_jws == API_SIGNED_JWS:
            return _transaction_payload()
        raise AssertionError(f"unexpected JWS: {signed_jws}")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await storekit2.verify_apple_storekit2_purchase(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        product_type="membership_subscription",
        verifier=AppleJWSVerifier(decoder=decoder),
        app_store_server_api_client=api_client,
    )

    assert verified.evidence_shape.settleable is True
    assert verified.provider_transaction_id == "100000000000001"
    assert api_client.calls == ["100000000000001"]
    assert calls == [
        {
            "transaction_id": "100000000000001",
            "product_key": "membership:month",
            "user_id": USER_ID,
            "verification_source": "app_store_server_api",
        }
    ]


@pytest.mark.anyio("asyncio")
async def test_storekit2_apple_root_still_requires_app_store_server_api_when_enabled(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    _enable_app_store_server_api(monkeypatch)
    api_client = FakeAppStoreServerAPIClient()
    calls: list[str] = []

    async def fake_store(verified, **kwargs):
        del verified
        calls.append(kwargs["verification_source"])
        return _store_result()

    def decoder(signed_jws: str):
        if signed_jws == API_SIGNED_JWS:
            return _transaction_payload()
        raise AssertionError(f"unexpected JWS: {signed_jws}")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await storekit2.verify_apple_storekit2_purchase(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        product_type="membership_subscription",
        verifier=AppleJWSVerifier(decoder=decoder),
        app_store_server_api_client=api_client,
        verified_jws=_verified_transaction_jws(
            trust_source=APPLE_JWS_TRUST_SOURCE_APPLE_ROOT
        ),
    )

    assert verified.provider_transaction_id == "100000000000001"
    assert api_client.calls == ["100000000000001"]
    assert calls == ["app_store_server_api"]


@pytest.mark.anyio("asyncio")
async def test_storekit2_xcode_storekit_test_jws_settles_without_app_store_server_api(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    monkeypatch.setattr(
        settings, "apple_app_store_server_api_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings, "apple_xcode_storekit_testing_trust_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings,
        "apple_xcode_storekit_testing_root_certificates_pem",
        "-----BEGIN CERTIFICATE-----\nvalidation-only\n-----END CERTIFICATE-----",
        raising=True,
    )
    api_client = FakeAppStoreServerAPIClient()
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "product_id": verified.product_id,
                "app_account_token": verified.app_account_token,
                "provider_environment": verified.provider_environment,
                "raw_environment": verified.decoded_transaction["environment"],
                "trust_source": verified.trust_source,
                "verification_source": kwargs["verification_source"],
            }
        )
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await storekit2.verify_apple_storekit2_purchase(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        product_type="membership_subscription",
        verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
        app_store_server_api_client=api_client,
        verified_jws=_verified_transaction_jws(
            payload=_transaction_payload(environment="Xcode"),
            trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
        ),
    )

    assert verified.evidence_shape.settleable is True
    assert verified.provider_transaction_id.startswith("xcode:")
    assert verified.provider_original_transaction_id is not None
    assert verified.provider_original_transaction_id.startswith("xcode-original:")
    assert api_client.calls == []
    xcode_transaction_id = verified.provider_transaction_id
    assert calls == [
        {
            "transaction_id": xcode_transaction_id,
            "product_id": "org.example.membership.monthly",
            "app_account_token": _binding_token(),
            "provider_environment": "sandbox",
            "raw_environment": "Xcode",
            "trust_source": APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
            "verification_source": "storekit2_signed_transaction_jws",
        }
    ]


@pytest.mark.anyio("asyncio")
async def test_storekit2_xcode_storekit_test_settlement_is_rejected_in_production(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    monkeypatch.setattr(
        settings, "apple_app_store_server_api_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings, "apple_xcode_storekit_testing_trust_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings,
        "apple_xcode_storekit_testing_root_certificates_pem",
        "-----BEGIN CERTIFICATE-----\nvalidation-only\n-----END CERTIFICATE-----",
        raising=True,
    )
    api_client = FakeAppStoreServerAPIClient()

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("production Xcode StoreKit JWS must not be stored")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await storekit2.verify_apple_storekit2_purchase(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            product_type="membership_subscription",
            verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
            app_store_server_api_client=api_client,
            verified_jws=_verified_transaction_jws(
                payload=_transaction_payload(environment="Xcode"),
                trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
            ),
        )

    assert caught.value.status_code == 503
    assert caught.value.detail == (
        "apple_xcode_storekit_test_settlement_not_allowed_in_production"
    )
    assert api_client.calls == []


@pytest.mark.anyio("asyncio")
async def test_storekit2_xcode_storekit_test_trust_source_requires_xcode_payload_environment(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    monkeypatch.setattr(
        settings, "apple_app_store_server_api_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings, "apple_xcode_storekit_testing_trust_enabled", True, raising=True
    )
    monkeypatch.setattr(
        settings,
        "apple_xcode_storekit_testing_root_certificates_pem",
        "-----BEGIN CERTIFICATE-----\nvalidation-only\n-----END CERTIFICATE-----",
        raising=True,
    )
    api_client = FakeAppStoreServerAPIClient()

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("non-Xcode payload must not be stored")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await storekit2.verify_apple_storekit2_purchase(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            product_type="membership_subscription",
            verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
            app_store_server_api_client=api_client,
            verified_jws=_verified_transaction_jws(
                trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
            ),
        )

    assert caught.value.status_code == 409
    assert caught.value.detail == "apple_xcode_storekit_test_environment_required"
    assert api_client.calls == []


@pytest.mark.anyio("asyncio")
async def test_storekit2_app_store_server_api_corroborates_course_and_stores_api_source(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    _enable_app_store_server_api(monkeypatch)
    api_client = FakeAppStoreServerAPIClient()
    calls: list[dict[str, object]] = []

    async def fake_store(verified, **kwargs):
        calls.append(
            {
                "transaction_id": verified.transaction_id,
                "product_key": kwargs["product_key"],
                "user_id": kwargs["user_id"],
                "verification_source": kwargs["verification_source"],
            }
        )
        return _store_result()

    def decoder(signed_jws: str):
        if signed_jws == SIGNED_JWS:
            return _course_transaction_payload()
        if signed_jws == API_SIGNED_JWS:
            return _course_transaction_payload()
        raise AssertionError(f"unexpected JWS: {signed_jws}")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await storekit2.verify_apple_storekit2_purchase(
        _course_evidence(),
        user_id=USER_ID,
        mapping=_course_mapping(),
        product_type="course_purchase",
        verifier=AppleJWSVerifier(decoder=decoder),
        app_store_server_api_client=api_client,
    )

    assert verified.evidence_shape.settleable is True
    assert verified.provider_transaction_id == "300000000000001"
    assert api_client.calls == ["300000000000001"]
    assert calls == [
        {
            "transaction_id": "300000000000001",
            "product_key": "course:11111111-2222-4333-8444-555555555555:purchase",
            "user_id": USER_ID,
            "verification_source": "app_store_server_api",
        }
    ]


@pytest.mark.anyio("asyncio")
async def test_storekit2_api_flag_off_preserves_slice1_and_does_not_call_api_client(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_api_enabled",
        False,
        raising=True,
    )
    api_client = FakeAppStoreServerAPIClient()
    calls: list[str] = []

    async def fake_store(verified, **kwargs):
        del verified
        calls.append(kwargs["verification_source"])
        return _store_result()

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fake_store,
    )

    verified = await storekit2.verify_apple_storekit2_purchase(
        _evidence(),
        user_id=USER_ID,
        mapping=_mapping(),
        product_type="membership_subscription",
        verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
        app_store_server_api_client=api_client,
    )

    assert verified.provider_transaction_id == "100000000000001"
    assert api_client.calls == []
    assert calls == ["storekit2_signed_transaction_jws"]


@pytest.mark.anyio("asyncio")
async def test_storekit2_app_store_server_api_missing_credentials_fail_closed(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    _enable_app_store_server_api(monkeypatch)
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_issuer_id",
        None,
        raising=True,
    )
    api_client = FakeAppStoreServerAPIClient()

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("uncorroborated App Store Server API evidence stored")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await storekit2.verify_apple_storekit2_purchase(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            product_type="membership_subscription",
            verifier=AppleJWSVerifier(decoder=lambda _jws: _transaction_payload()),
            app_store_server_api_client=api_client,
        )

    assert caught.value.status_code == 503
    assert caught.value.detail == "apple_app_store_server_api_configuration_missing"
    assert api_client.calls == []


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("api_payload_override", "expected_detail"),
    [
        (
            {"productId": "org.example.membership.annual"},
            "apple_app_store_transaction_mismatch",
        ),
        (
            {"transactionId": "different_transaction"},
            "apple_app_store_transaction_mismatch",
        ),
        (
            {"appAccountToken": "22222222-2222-4222-8222-222222222222"},
            "apple_app_store_transaction_mismatch",
        ),
        ({"environment": "Production"}, "apple_app_store_environment_mismatch"),
        ({"bundleId": "com.other"}, "apple_jws_bundle_id_mismatch"),
    ],
)
async def test_storekit2_app_store_server_api_mismatches_fail_before_store(
    monkeypatch,
    api_payload_override: dict[str, object],
    expected_detail: str,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(settings, "apple_iap_environment", "sandbox", raising=True)
    _enable_app_store_server_api(monkeypatch)
    api_client = FakeAppStoreServerAPIClient()

    async def fail_store(*args, **kwargs):
        del args, kwargs
        raise AssertionError("mismatched App Store Server API evidence stored")

    def decoder(signed_jws: str):
        if signed_jws == SIGNED_JWS:
            return _transaction_payload()
        if signed_jws == API_SIGNED_JWS:
            return _transaction_payload(**api_payload_override)
        raise AssertionError(f"unexpected JWS: {signed_jws}")

    monkeypatch.setattr(
        storekit2.apple_purchase_evidence,
        "store_verified_transaction",
        fail_store,
    )

    with pytest.raises(NativePaymentAdapterError) as caught:
        await storekit2.verify_apple_storekit2_purchase(
            _evidence(),
            user_id=USER_ID,
            mapping=_mapping(),
            product_type="membership_subscription",
            verifier=AppleJWSVerifier(decoder=decoder),
            app_store_server_api_client=api_client,
        )

    assert caught.value.detail == expected_detail
    assert api_client.calls == ["100000000000001"]
