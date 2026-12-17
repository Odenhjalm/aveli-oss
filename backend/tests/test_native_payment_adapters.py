from __future__ import annotations

import json
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.auth import get_current_user
from app.config import settings
from app.main import app
from app.routes import native_payments
from app.schemas.native_payments import (
    AppleIapPurchaseEvidence,
    GooglePlayBillingPurchaseEvidence,
    NativeProviderEvidenceShape,
    NativePurchaseVerificationResult,
)
from app.schemas.purchase_event import (
    CanonicalPurchaseEvent,
    PurchaseEventType,
    PurchasePlatform,
    PurchaseProvider,
)
from app.services import payment_settlement
from app.services.apple_iap_adapter import (
    AppleIapAdapter,
    AppleIapVerifiedPurchase,
    AppleReceiptValidationClient,
    AppleReceiptTransaction,
    NativePaymentAdapterError as AppleIapAdapterError,
)
from app.services.google_play_billing_adapter import (
    GooglePlayBillingAdapter,
    NativePaymentAdapterError as GooglePlayBillingAdapterError,
)
from app.services.app_review_audit_store import get_default_audit_event_store
from app.services.decision_intelligence import replay_flow
from app.services.payment_settlement import (
    assert_provider_adapter_has_no_entitlement_authority,
)
from app.services.product_mapping import ProductMapping


APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS = 12900
APPLE_MEMBERSHIP_CURRENCY = "sek"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _apple_evidence(**overrides: object) -> AppleIapPurchaseEvidence:
    user_id = str(overrides.pop("user_id", uuid4()))
    payload = {
        "product_id": "org.example.membership.monthly",
        "transaction_id": "apple_tx_123",
        "original_transaction_id": "apple_original_tx_123",
        "app_account_token": native_payments._native_user_binding_token(user_id),
        "receipt_data": "apple-receipt-data",
        "raw_payload_reference": "apple:transaction:apple_tx_123",
    }
    payload.update(overrides)
    return AppleIapPurchaseEvidence.model_validate(payload)


def _google_evidence(**overrides: object) -> GooglePlayBillingPurchaseEvidence:
    payload = {
        "package_name": "org.example.test",
        "product_id": "google.course.test",
        "purchase_token": "google_purchase_token_123",
        "obfuscated_external_account_id": "account_binding_123",
        "order_id": "GPA.1234-5678-9012-34567",
        "linked_purchase_token": "google_original_purchase_token_123",
        "raw_payload_reference": "google:purchase:google_purchase_token_123",
    }
    payload.update(overrides)
    return GooglePlayBillingPurchaseEvidence.model_validate(payload)


def _apple_mapping() -> ProductMapping:
    return ProductMapping(
        product_key="membership:month",
        apple_product_id="org.example.membership.monthly",
        amount_cents=APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        currency=APPLE_MEMBERSHIP_CURRENCY,
    )


def _apple_course_mapping() -> ProductMapping:
    return ProductMapping(
        product_key="course:11111111-2222-4333-8444-555555555555:purchase",
        apple_product_id="org.example.course.one",
        amount_cents=19900,
        currency="sek",
    )


def _google_mapping() -> ProductMapping:
    return ProductMapping(
        product_key="course:course_google:purchase",
        google_product_id="google.course.test",
    )


def _prepare_course_payload(platform: str = "ios") -> dict[str, str]:
    return {
        "course_id": "course_native_prepare",
        "platform": platform,
    }


def _prepare_membership_payload(platform: str = "android") -> dict[str, str]:
    return {
        "membership_interval": "month",
        "platform": platform,
    }


@pytest.mark.anyio("asyncio")
async def test_apple_adapter_disabled_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", False, raising=True)
    user_id = str(uuid4())

    with pytest.raises(AppleIapAdapterError) as caught:
        await AppleIapAdapter().verify_evidence(
            _apple_evidence(user_id=user_id),
            user_id=user_id,
            mapping=_apple_mapping(),
        )

    assert caught.value.status_code == 503
    assert caught.value.detail == "native_provider_disabled"
    assert caught.value.result.status == "disabled"
    assert caught.value.result.settleable is False
    assert caught.value.result.evidence_shape is None


def test_google_adapter_disabled_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(settings, "google_play_billing_enabled", False, raising=True)

    with pytest.raises(GooglePlayBillingAdapterError) as caught:
        GooglePlayBillingAdapter().verify_evidence(
            _google_evidence(),
            user_id=str(uuid4()),
            mapping=_google_mapping(),
        )

    assert caught.value.status_code == 503
    assert caught.value.detail == "native_provider_disabled"
    assert caught.value.result.status == "disabled"
    assert caught.value.result.settleable is False
    assert caught.value.result.evidence_shape is None


def test_native_evidence_required_fields_are_validated() -> None:
    with pytest.raises(ValidationError):
        _apple_evidence(transaction_id=" ")

    camel_case = AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": "org.example.membership.monthly",
            "transaction_id": "apple_tx_123",
            "original_transaction_id": "apple_original_tx_123",
            "app_account_token": "account_binding_123",
            "signedTransactionJws": "header.payload.signature",
            "raw_payload_reference": "storekit:apple_tx_123",
        }
    )
    assert camel_case.signed_transaction_jws == "header.payload.signature"

    jws_only = AppleIapPurchaseEvidence.model_validate(
        {
            "signed_transaction_jws": "header.payload.signature",
        }
    )
    assert jws_only.product_id is None
    assert jws_only.transaction_id is None
    assert jws_only.app_account_token is None
    assert jws_only.raw_payload_reference is None

    with pytest.raises(ValidationError):
        AppleIapPurchaseEvidence.model_validate(
            {
                "product_id": "org.example.membership.monthly",
                "app_account_token": "account_binding_123",
                "receipt_data": "legacy-receipt-data",
                "raw_payload_reference": "storekit:missing-transaction",
            }
        )

    with pytest.raises(ValidationError):
        GooglePlayBillingPurchaseEvidence.model_validate(
            {
                "package_name": "org.example.test",
                "product_id": "google.course.test",
                "obfuscated_external_account_id": "account_binding_123",
                "raw_payload_reference": "google:purchase:missing-token",
            }
        )


@pytest.mark.anyio("asyncio")
async def test_missing_native_product_mapping_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)
    user_id = str(uuid4())

    with pytest.raises(AppleIapAdapterError) as apple_error:
        await AppleIapAdapter().verify_evidence(
            _apple_evidence(user_id=user_id),
            user_id=user_id,
            mapping=ProductMapping(product_key="course:course_apple:purchase"),
        )
    assert apple_error.value.status_code == 409
    assert apple_error.value.detail == "native_product_mapping_missing"
    assert apple_error.value.result.status == "mapping_missing"

    with pytest.raises(GooglePlayBillingAdapterError) as google_error:
        GooglePlayBillingAdapter().verify_evidence(
            _google_evidence(),
            user_id=str(uuid4()),
            mapping=ProductMapping(product_key="course:course_google:purchase"),
        )
    assert google_error.value.status_code == 409
    assert google_error.value.detail == "native_product_mapping_missing"
    assert google_error.value.result.status == "mapping_missing"


@pytest.mark.anyio("asyncio")
async def test_apple_payload_verifies_against_receipt_api_and_stays_adapter_only(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_iap_shared_secret", "secret", raising=True)
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    user_id = str(uuid4())
    now = datetime.now(timezone.utc)

    class FakeAppleReceiptClient:
        async def verify_receipt(self, **kwargs):
            assert kwargs["receipt_data"] == "apple-receipt-data"
            assert kwargs["shared_secret"] == "secret"
            return {
                "status": 0,
                "environment": "Sandbox",
                "receipt": {"bundle_id": "org.example.aveli"},
                "latest_receipt_info": [
                    {
                        "product_id": "org.example.membership.monthly",
                        "transaction_id": "apple_tx_123",
                        "original_transaction_id": "apple_original_tx_123",
                        "purchase_date_ms": str(
                            int((now - timedelta(minutes=5)).timestamp() * 1000)
                        ),
                        "expires_date_ms": str(
                            int((now + timedelta(days=30)).timestamp() * 1000)
                        ),
                    }
                ],
            }

    verified = await AppleIapAdapter(
        receipt_client=FakeAppleReceiptClient(),
        now=now,
    ).verify_evidence(
        _apple_evidence(user_id=user_id),
        user_id=user_id,
        mapping=_apple_mapping(),
    )
    apple_shape = verified.evidence_shape
    assert isinstance(verified, AppleIapVerifiedPurchase)
    assert isinstance(apple_shape, NativeProviderEvidenceShape)
    assert not isinstance(apple_shape, CanonicalPurchaseEvent)
    assert apple_shape.settleable is True
    assert verified.environment == "sandbox"


@pytest.mark.anyio("asyncio")
async def test_apple_course_non_consumable_verifies_without_expiration(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_iap_shared_secret", "secret", raising=True)
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    user_id = str(uuid4())
    now = datetime.now(timezone.utc)

    class FakeAppleReceiptClient:
        async def verify_receipt(self, **kwargs):
            assert kwargs["receipt_data"] == "apple-course-receipt-data"
            assert kwargs["shared_secret"] == "secret"
            return {
                "status": 0,
                "environment": "Sandbox",
                "receipt": {
                    "bundle_id": "org.example.aveli",
                    "in_app": [
                        {
                            "product_id": "org.example.course.one",
                            "transaction_id": "apple_course_tx_123",
                            "original_transaction_id": "apple_course_tx_123",
                            "purchase_date_ms": str(
                                int((now - timedelta(minutes=5)).timestamp() * 1000)
                            ),
                        }
                    ],
                },
            }

    evidence = AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": "org.example.course.one",
            "transaction_id": "apple_course_tx_123",
            "original_transaction_id": "apple_course_tx_123",
            "app_account_token": native_payments._native_user_binding_token(user_id),
            "receipt_data": "apple-course-receipt-data",
            "raw_payload_reference": "apple:transaction:apple_course_tx_123",
        }
    )
    verified = await AppleIapAdapter(
        receipt_client=FakeAppleReceiptClient(),
        now=now,
    ).verify_evidence(
        evidence,
        user_id=user_id,
        mapping=_apple_course_mapping(),
    )

    assert verified.active is True
    assert verified.terminal_status is None
    assert verified.evidence_shape.product_key == (
        "course:11111111-2222-4333-8444-555555555555:purchase"
    )
    assert verified.evidence_shape.settleable is True


@pytest.mark.anyio("asyncio")
async def test_apple_expired_receipt_verifies_terminal_without_settlement_authority(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_iap_shared_secret", "secret", raising=True)
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    user_id = str(uuid4())
    now = datetime.now(timezone.utc)

    class FakeAppleReceiptClient:
        async def verify_receipt(self, **kwargs):
            assert kwargs["receipt_data"] == "apple-receipt-data"
            return {
                "status": 21006,
                "environment": "Sandbox",
                "receipt": {"bundle_id": "org.example.aveli"},
                "latest_receipt_info": [
                    {
                        "product_id": "org.example.membership.monthly",
                        "transaction_id": "apple_tx_123",
                        "original_transaction_id": "apple_original_tx_123",
                        "purchase_date_ms": str(
                            int((now - timedelta(days=35)).timestamp() * 1000)
                        ),
                        "expires_date_ms": str(
                            int((now - timedelta(days=1)).timestamp() * 1000)
                        ),
                    }
                ],
            }

    verified = await AppleIapAdapter(
        receipt_client=FakeAppleReceiptClient(),
        now=now,
    ).verify_evidence(
        _apple_evidence(user_id=user_id),
        user_id=user_id,
        mapping=_apple_mapping(),
    )

    assert verified.active is False
    assert verified.terminal_status == "expired"
    assert verified.evidence_shape.settleable is False


def test_google_payload_still_does_not_produce_live_verification(monkeypatch) -> None:
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)

    with pytest.raises(GooglePlayBillingAdapterError) as google_error:
        GooglePlayBillingAdapter().verify_evidence(
            _google_evidence(),
            user_id=str(uuid4()),
            mapping=_google_mapping(),
        )
    google_shape = google_error.value.result.evidence_shape
    assert google_error.value.status_code == 503
    assert google_error.value.detail == "native_verification_not_implemented"
    assert isinstance(google_shape, NativeProviderEvidenceShape)
    assert not isinstance(google_shape, CanonicalPurchaseEvent)
    assert google_shape.settleable is False


def test_native_adapters_expose_no_entitlement_authority() -> None:
    assert_provider_adapter_has_no_entitlement_authority(AppleIapAdapter())
    assert_provider_adapter_has_no_entitlement_authority(GooglePlayBillingAdapter())


def test_native_adapters_do_not_import_settlement_or_repositories() -> None:
    for relative_path in (
        "backend/app/services/apple_iap_adapter.py",
        "backend/app/services/google_play_billing_adapter.py",
    ):
        source = (_repo_root() / relative_path).read_text(encoding="utf-8")
        assert "settle_purchase_event" not in source
        assert "CanonicalPurchaseEvent" not in source
        assert "repositories" not in source
        assert "payments_repo" not in source
        assert "memberships_repo" not in source
        assert "courses_repo" not in source


@pytest.mark.anyio("asyncio")
async def test_native_routes_fail_closed_while_disabled(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", False, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", False, raising=True)
    _override_current_user()

    try:
        apple_response = await async_client.post(
            "/api/native-payments/apple/verify",
            json=_apple_evidence().model_dump(mode="json"),
        )
        google_response = await async_client.post(
            "/api/native-payments/google/verify",
            json=_google_evidence().model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert apple_response.status_code == 503
    assert apple_response.json()["detail"] == "native_provider_disabled"
    assert google_response.status_code == 503
    assert google_response.json()["detail"] == "native_provider_disabled"


@pytest.mark.anyio("asyncio")
async def test_native_routes_fail_closed_when_enabled_without_mapping(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)

    async def fake_missing_apple_course_mapping(**kwargs):
        raise native_payments.ProductCatalogError("provider_product_mapping_missing")

    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_transaction_jws",
        lambda _jws: SimpleNamespace(product_id="org.example.membership.unapproved"),
    )
    monkeypatch.setattr(
        native_payments.product_catalog,
        "resolve_provider_product_mapping_any_environment",
        fake_missing_apple_course_mapping,
    )
    _override_current_user()

    try:
        apple_response = await async_client.post(
            "/api/native-payments/apple/verify",
            json=_apple_evidence(
                product_id="org.example.membership.unapproved",
                signed_transaction_jws="header.payload.signature",
            ).model_dump(mode="json"),
        )
        google_response = await async_client.post(
            "/api/native-payments/google/verify",
            json=_google_evidence().model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert apple_response.status_code == 409
    assert apple_response.json()["detail"] == "native_product_mapping_missing"
    assert google_response.status_code == 409
    assert google_response.json()["detail"] == "native_product_mapping_missing"


@pytest.mark.anyio("asyncio")
async def test_native_routes_fail_closed_when_apple_jws_disabled(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", False, raising=True)

    async def fake_apple_mapping(payload):
        del payload
        return native_payments.AppleProductResolution(
            mapping=_apple_mapping(),
            product_type="membership_subscription",
        )

    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fake_apple_mapping,
    )
    monkeypatch.setattr(
        native_payments,
        "_resolve_google_product_mapping",
        lambda payload: _google_mapping(),
    )
    _override_current_user()

    try:
        apple_response = await async_client.post(
            "/api/native-payments/apple/verify",
            json=_apple_evidence(user_id=_OVERRIDE_USER_ID).model_dump(mode="json"),
        )
        google_response = await async_client.post(
            "/api/native-payments/google/verify",
            json=_google_evidence().model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert apple_response.status_code == 503
    assert apple_response.json()["detail"] == "apple_jws_verification_disabled"
    assert google_response.status_code == 503
    assert google_response.json()["detail"] == "native_verification_not_implemented"


@pytest.mark.anyio("asyncio")
async def test_apple_verify_route_dispatches_catalog_course_to_course_settlement(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    user_id = "77777777-7777-4777-8777-777777777777"
    _override_current_user(user_id)
    calls: list[tuple[str, dict]] = []

    def fake_verify_jws(signed_jws: str):
        calls.append(
            ("verify_apple_storekit2_transaction_jws", {"signed_jws": signed_jws})
        )
        return SimpleNamespace(
            product_id="org.example.course.one",
            transaction_id="apple_course_tx_123",
            original_transaction_id="apple_course_tx_123",
            app_account_token=native_payments._native_user_binding_token(user_id),
        )

    async def fake_apple_mapping(product_id: str):
        calls.append(("resolve_apple_product_mapping", {"product_id": product_id}))
        return native_payments.AppleProductResolution(
            mapping=_apple_course_mapping(),
            product_type="course_purchase",
        )

    async def fake_storekit2_verify(
        payload,
        *,
        user_id: str,
        mapping,
        product_type: str,
        verified_jws,
        flow_id: str,
        request_id: str | None,
    ):
        del request_id
        calls.append(
            (
                "verify_apple_storekit2_purchase",
                {
                    "product_id": payload.product_id,
                    "signed_transaction_jws": payload.signed_transaction_jws,
                    "user_id": user_id,
                    "product_key": mapping.product_key,
                    "product_type": product_type,
                    "verified_jws_product_id": verified_jws.product_id,
                },
            )
        )
        now = datetime.now(timezone.utc)
        return AppleIapVerifiedPurchase(
            evidence_shape=NativeProviderEvidenceShape(
                provider=PurchaseProvider.apple_iap,
                platform=PurchasePlatform.ios,
                product_id=payload.product_id,
                product_key=mapping.product_key,
                provider_event_id=payload.transaction_id,
                provider_transaction_id=payload.transaction_id,
                provider_original_transaction_id=payload.original_transaction_id,
                event_type=PurchaseEventType.purchase,
                raw_payload_reference=payload.raw_payload_reference,
                settleable=True,
            ),
            transaction=AppleReceiptTransaction(
                product_id=payload.product_id,
                transaction_id=payload.transaction_id,
                original_transaction_id=payload.original_transaction_id,
                purchase_date=now,
                expires_at=None,
                cancellation_date=None,
            ),
            environment="sandbox",
            bundle_id="org.example.aveli",
            receipt_status=0,
        )

    async def fake_course_settlement(**kwargs):
        calls.append(
            (
                "settle_verified_apple_course_purchase",
                {
                    "product_key": kwargs["mapping"].product_key,
                    "user_id": kwargs["user_id"],
                },
            )
        )
        return SimpleNamespace(
            status="settled",
            replayed=False,
            order_id="order_apple_course",
            payment_id="payment_apple_course",
            course_id="11111111-2222-4333-8444-555555555555",
            enrollment_id="enrollment_apple_course",
        )

    async def fail_membership_settlement(*args, **kwargs):
        del args, kwargs
        raise AssertionError("course Apple verification must not settle membership")

    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_transaction_jws",
        fake_verify_jws,
    )
    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fake_apple_mapping,
    )
    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_purchase",
        fake_storekit2_verify,
    )
    monkeypatch.setattr(
        AppleIapAdapter,
        "verify_evidence",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Apple route must not use verifyReceipt")
        ),
    )
    monkeypatch.setattr(
        native_payments,
        "settle_verified_apple_course_purchase",
        fake_course_settlement,
    )
    monkeypatch.setattr(
        native_payments,
        "settle_verified_apple_membership_purchase",
        fail_membership_settlement,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            json={
                "product_id": "org.example.course.one",
                "transaction_id": "apple_course_tx_123",
                "original_transaction_id": "apple_course_tx_123",
                "app_account_token": native_payments._native_user_binding_token(
                    user_id
                ),
                "signed_transaction_jws": "header.payload.signature",
                "receipt_data": "legacy-receipt-must-be-ignored",
                "raw_payload_reference": "apple:transaction:apple_course_tx_123",
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["detail"] == "apple_course_settled"
    assert body["order_id"] == "order_apple_course"
    assert body["payment_id"] == "payment_apple_course"
    assert body["course_id"] == "11111111-2222-4333-8444-555555555555"
    assert body["enrollment_id"] == "enrollment_apple_course"
    assert "membership_active" not in body
    assert _call(calls, "verify_apple_storekit2_purchase") == {
        "product_id": "org.example.course.one",
        "signed_transaction_jws": "header.payload.signature",
        "user_id": user_id,
        "product_key": "course:11111111-2222-4333-8444-555555555555:purchase",
        "product_type": "course_purchase",
        "verified_jws_product_id": "org.example.course.one",
    }
    assert _call(calls, "settle_verified_apple_course_purchase")["user_id"] == user_id


@pytest.mark.anyio("asyncio")
async def test_apple_membership_route_uses_storekit2_jws_path(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_receipt_fallback_enabled",
        True,
        raising=True,
    )
    user_id = "88888888-8888-4888-8888-888888888888"
    flow_id = str(uuid4())
    _override_current_user(user_id)
    calls: list[tuple[str, dict]] = []

    def fake_verify_jws(signed_jws: str):
        calls.append(
            ("verify_apple_storekit2_transaction_jws", {"signed_jws": signed_jws})
        )
        return SimpleNamespace(
            product_id="org.example.membership.monthly",
            transaction_id="apple_membership_jws_tx_123",
            original_transaction_id="apple_membership_jws_original_tx_123",
            app_account_token=native_payments._native_user_binding_token(user_id),
        )

    async def fake_apple_mapping(product_id: str):
        assert product_id == "org.example.membership.monthly"
        return native_payments.AppleProductResolution(
            mapping=_apple_mapping(),
            product_type="membership_subscription",
        )

    def fail_legacy_adapter(*args, **kwargs):
        del args, kwargs
        raise AssertionError("flagged membership JWS path must not use verifyReceipt")

    async def fake_storekit2_verify(
        payload,
        *,
        user_id: str,
        mapping,
        product_type: str,
        verified_jws,
        flow_id: str,
        request_id: str | None,
    ):
        del request_id
        calls.append(
            (
                "verify_apple_storekit2_purchase",
                {
                    "signed_transaction_jws": payload.signed_transaction_jws,
                    "receipt_data": payload.receipt_data,
                    "payload_product_id": payload.product_id,
                    "payload_app_account_token": payload.app_account_token,
                    "payload_raw_payload_reference": payload.raw_payload_reference,
                    "user_id": user_id,
                    "product_key": mapping.product_key,
                    "product_type": product_type,
                    "flow_id": flow_id,
                    "verified_jws_transaction_id": verified_jws.transaction_id,
                    "verified_jws_product_id": verified_jws.product_id,
                    "verified_jws_app_account_token": verified_jws.app_account_token,
                },
            )
        )
        transaction_id = verified_jws.transaction_id
        original_transaction_id = verified_jws.original_transaction_id
        now = datetime.now(timezone.utc)
        return AppleIapVerifiedPurchase(
            evidence_shape=NativeProviderEvidenceShape(
                provider=PurchaseProvider.apple_iap,
                platform=PurchasePlatform.ios,
                product_id=verified_jws.product_id,
                product_key=mapping.product_key,
                provider_event_id=transaction_id,
                provider_transaction_id=transaction_id,
                provider_original_transaction_id=original_transaction_id,
                event_type=PurchaseEventType.purchase,
                raw_payload_reference=f"storekit:{transaction_id}",
                settleable=True,
            ),
            transaction=AppleReceiptTransaction(
                product_id=verified_jws.product_id,
                transaction_id=transaction_id,
                original_transaction_id=original_transaction_id,
                purchase_date=now,
                expires_at=now + timedelta(days=30),
                cancellation_date=None,
            ),
            environment="sandbox",
            bundle_id="org.example.aveli",
            receipt_status=0,
        )

    async def fake_membership_settlement(**kwargs):
        calls.append(
            (
                "settle_verified_apple_membership_purchase",
                {
                    "product_key": kwargs["mapping"].product_key,
                    "transaction_id": kwargs["evidence"].transaction_id,
                    "product_id": kwargs["evidence"].product_id,
                    "app_account_token": kwargs["evidence"].app_account_token,
                    "raw_payload_reference": kwargs["evidence"].raw_payload_reference,
                    "flow_id": kwargs["evidence"].flow_id,
                    "user_id": kwargs["user_id"],
                },
            )
        )
        return SimpleNamespace(
            status="settled",
            replayed=False,
            membership_active=True,
            membership_id="membership_jws",
            order_id="order_jws",
            payment_id="payment_jws",
            intro_enrollment_count=12,
        )

    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_transaction_jws",
        fake_verify_jws,
    )
    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fake_apple_mapping,
    )
    monkeypatch.setattr(AppleIapAdapter, "verify_evidence", fail_legacy_adapter)
    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_purchase",
        fake_storekit2_verify,
    )
    monkeypatch.setattr(
        native_payments,
        "settle_verified_apple_membership_purchase",
        fake_membership_settlement,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            json={
                "flow_id": flow_id,
                "signed_transaction_jws": "header.payload.signature",
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["detail"] == "apple_membership_settled"
    assert body["membership_active"] is True
    assert body["membership_id"] == "membership_jws"
    assert _call(calls, "verify_apple_storekit2_purchase") == {
        "signed_transaction_jws": "header.payload.signature",
        "receipt_data": None,
        "payload_product_id": None,
        "payload_app_account_token": None,
        "payload_raw_payload_reference": None,
        "user_id": user_id,
        "product_key": "membership:month",
        "product_type": "membership_subscription",
        "flow_id": flow_id,
        "verified_jws_transaction_id": "apple_membership_jws_tx_123",
        "verified_jws_product_id": "org.example.membership.monthly",
        "verified_jws_app_account_token": native_payments._native_user_binding_token(
            user_id
        ),
    }
    assert _call(calls, "settle_verified_apple_membership_purchase") == {
        "product_key": "membership:month",
        "transaction_id": "apple_membership_jws_tx_123",
        "product_id": "org.example.membership.monthly",
        "app_account_token": native_payments._native_user_binding_token(user_id),
        "raw_payload_reference": "storekit:apple_membership_jws_tx_123",
        "flow_id": None,
        "user_id": user_id,
    }


@pytest.mark.anyio("asyncio")
async def test_apple_membership_jws_missing_fails_without_receipt_fallback(
    async_client,
    monkeypatch,
    caplog,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_receipt_fallback_enabled",
        False,
        raising=True,
    )
    user_id = "99999999-9999-4999-8999-999999999999"
    flow_id = str(uuid4())
    caplog.set_level(logging.INFO, logger="app.apple_iap_verification")
    _override_current_user(user_id)

    async def fake_apple_mapping(payload):
        del payload
        return native_payments.AppleProductResolution(
            mapping=_apple_mapping(),
            product_type="membership_subscription",
        )

    def fail_legacy_adapter(*args, **kwargs):
        del args, kwargs
        raise AssertionError("receipt fallback is disabled")

    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fake_apple_mapping,
    )
    monkeypatch.setattr(AppleIapAdapter, "verify_evidence", fail_legacy_adapter)
    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_purchase",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("receipt-only requests must fail before StoreKit verify")
        ),
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            headers={"X-Request-ID": "req-missing-jws-test"},
            json=_apple_evidence(user_id=user_id, flow_id=flow_id).model_dump(
                mode="json"
            ),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert response.json()["detail"] == "apple_signed_transaction_jws_required"
    assert response.headers["x-aveli-apple-verify-flow-id"] == flow_id
    assert response.headers["x-aveli-apple-verify-stage"] == "VERIFY_FAILURE"
    assert (
        response.headers["x-aveli-apple-verify-detail"]
        == "apple_signed_transaction_jws_required"
    )
    records = _apple_stage_records(caplog)
    assert [record.stage for record in records] == [
        "VERIFY_REQUEST_RECEIVED",
        "VERIFY_FAILURE",
    ]
    assert {record.flow_id for record in records} == {flow_id}
    failed = records[-1]
    assert failed.failure_reason_class == "jws_missing"
    assert failed.http_status_code == 422
    assert failed.status_code == 422
    assert failed.has_jws is False
    assert failed.has_transaction_id is True
    assert failed.has_bundle_id is False
    assert failed.exception_type == "HTTPException"
    combined = "\n".join(record.getMessage() for record in records)
    assert "apple-receipt-data" not in combined
    stored = get_default_audit_event_store().list_by_flow_id(flow_id)
    stored_failed = [event for event in stored if event["stage"] == "VERIFY_FAILURE"][
        -1
    ]
    assert stored_failed["request_id"] == "req-missing-jws-test"
    assert stored_failed["http_status_code"] == 422
    assert stored_failed["status_code"] == 422
    assert stored_failed["detail"] == "apple_signed_transaction_jws_required"
    assert stored_failed["error_code"] == "apple_signed_transaction_jws_required"
    assert stored_failed["failure_reason_class"] == "jws_missing"
    assert stored_failed["cluster_type"] == "JWS_MISSING"
    assert stored_failed["error_cluster"] == "JWS_MISSING"
    assert stored_failed["exception_type"] == "HTTPException"
    assert stored_failed["has_jws"] is False
    assert stored_failed["has_transaction_id"] is True
    assert stored_failed["transaction_id"] == "apple_tx_123"
    assert "apple-receipt-data" not in json.dumps(stored)
    replay = replay_flow(flow_id)
    assert replay["event_count"] >= 2
    assert replay["ordered_events"][-1]["fields"]["detail"] == (
        "apple_signed_transaction_jws_required"
    )
    assert replay["ordered_events"][-1]["cluster_type"] == "JWS_MISSING"


@pytest.mark.anyio("asyncio")
async def test_apple_verify_invalid_jws_persists_safe_failed_flow(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    user_id = "91919191-9191-4919-8919-919191919191"
    flow_id = str(uuid4())
    raw_jws = "header.payload.signature"
    _override_current_user(user_id)

    def fake_verify_jws(signed_jws: str):
        assert signed_jws == raw_jws
        raise native_payments.AppleStoreKitVerificationError(
            detail="apple_jws_invalid_signature",
            status_code=422,
            result=NativePurchaseVerificationResult(
                provider=PurchaseProvider.apple_iap,
                status="invalid",
                detail="apple_jws_invalid_signature",
            ),
        )

    async def fail_mapping(*args, **kwargs):
        del args, kwargs
        raise AssertionError("invalid JWS must fail before product mapping")

    async def fail_settlement(*args, **kwargs):
        del args, kwargs
        raise AssertionError("invalid JWS must not reach settlement")

    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_transaction_jws",
        fake_verify_jws,
    )
    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fail_mapping,
    )
    monkeypatch.setattr(
        native_payments,
        "settle_verified_apple_membership_purchase",
        fail_settlement,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            headers={"X-Request-ID": "req-invalid-jws-test"},
            json={
                "flow_id": flow_id,
                "product_id": "org.example.membership.monthly",
                "transaction_id": "apple_tx_observable",
                "signed_transaction_jws": raw_jws,
                "event_type": "purchase",
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert response.json()["detail"] == "apple_jws_invalid_signature"
    assert response.headers["x-aveli-apple-verify-flow-id"] == flow_id
    assert response.headers["x-aveli-apple-verify-stage"] == "VERIFY_FAILURE"
    assert (
        response.headers["x-aveli-apple-verify-detail"]
        == "apple_jws_invalid_signature"
    )
    stored = get_default_audit_event_store().list_by_flow_id(flow_id)
    stages = [event["stage"] for event in stored]
    assert "VERIFY_REQUEST_RECEIVED" in stages
    assert "VERIFY_REQUEST_VALIDATED" in stages
    assert "APPLE_VERIFY_START" in stages
    failed = [event for event in stored if event["stage"] == "VERIFY_FAILURE"][-1]
    assert failed["request_id"] == "req-invalid-jws-test"
    assert failed["http_status_code"] == 422
    assert failed["status_code"] == 422
    assert failed["detail"] == "apple_jws_invalid_signature"
    assert failed["error_code"] == "apple_jws_invalid_signature"
    assert failed["failure_reason_class"] == "jws_parse_failed"
    assert failed["cluster_type"] == "APPLE_REJECTED"
    assert failed["error_cluster"] == "APPLE_REJECTED"
    assert failed["exception_type"] == "AppleStoreKitVerificationError"
    assert failed["product_id"] == "org.example.membership.monthly"
    assert failed["transaction_id"] == "apple_tx_observable"
    assert failed["has_jws"] is True
    assert failed["has_transaction_id"] is True
    serialized = json.dumps(stored)
    assert raw_jws not in serialized
    assert native_payments._native_user_binding_token(user_id) not in serialized
    replay = replay_flow(flow_id)
    assert replay["reconstructed_timeline"]["apple_verify_stages"]
    assert replay["ordered_events"][-1]["fields"]["detail"] == (
        "apple_jws_invalid_signature"
    )
    assert replay["ordered_events"][-1]["cluster_type"] == "APPLE_REJECTED"


@pytest.mark.anyio("asyncio")
async def test_apple_verify_certificate_untrusted_failed_flow_includes_safe_metadata(
    async_client,
    monkeypatch,
    caplog,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    user_id = "92929292-9292-4929-8929-929292929292"
    flow_id = str(uuid4())
    raw_jws = "header.payload.signature"
    raw_x5c = "MIIRAWX5CCERTBASE64"
    raw_pem = "-----BEGIN CERTIFICATE-----\nraw\n-----END CERTIFICATE-----"
    raw_receipt = "apple-receipt-data-secret"
    app_account_token = native_payments._native_user_binding_token(user_id)
    caplog.set_level(logging.INFO, logger="app.apple_iap_verification")
    _override_current_user(user_id)

    safe_metadata = {
        "jws_certificate_chain": [
            {
                "index": 0,
                "subject": "CN=Presented StoreKit Testing Root",
                "issuer": "CN=Presented StoreKit Testing Root",
                "serial_number": "01",
                "not_before": "2026-06-11T00:00:00+00:00",
                "not_after": "2027-06-11T00:00:00+00:00",
                "sha256_fingerprint": "AA:BB:CC",
                "spki_sha256_fingerprint": "DD:EE:FF",
                "is_self_signed": True,
                "is_terminal_candidate": True,
                "x5c": raw_x5c,
                "pem": raw_pem,
                "appAccountToken": app_account_token,
            }
        ],
        "jws_trust_comparison": {
            "apple_roots_loaded_count": 3,
            "xcode_roots_loaded_count": 1,
            "apple_root_fingerprints_sha256": ["11:22:33"],
            "xcode_root_fingerprints_sha256": ["44:55:66"],
            "terminal_cert_sha256": "AA:BB:CC",
            "terminal_subject": "CN=Presented StoreKit Testing Root",
            "terminal_issuer": "CN=Presented StoreKit Testing Root",
            "terminal_matches_apple_root": False,
            "terminal_matches_xcode_root": False,
            "raw_jws": raw_jws,
            "pem": raw_pem,
        },
        "signed_transaction_jws": raw_jws,
        "receipt_data": raw_receipt,
    }

    def fake_verify_jws(signed_jws: str):
        assert signed_jws == raw_jws
        raise native_payments.AppleStoreKitVerificationError(
            detail="apple_jws_certificate_untrusted",
            status_code=422,
            result=NativePurchaseVerificationResult(
                provider=PurchaseProvider.apple_iap,
                status="verification_failed",
                detail="apple_jws_certificate_untrusted",
                settleable=False,
            ),
            safe_metadata=safe_metadata,
        )

    async def fail_mapping(*args, **kwargs):
        del args, kwargs
        raise AssertionError("untrusted JWS must fail before product mapping")

    async def fail_settlement(*args, **kwargs):
        del args, kwargs
        raise AssertionError("untrusted JWS must not reach settlement")

    monkeypatch.setattr(
        native_payments,
        "verify_apple_storekit2_transaction_jws",
        fake_verify_jws,
    )
    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        fail_mapping,
    )
    monkeypatch.setattr(
        native_payments,
        "settle_verified_apple_membership_purchase",
        fail_settlement,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            headers={"X-Request-ID": "req-cert-untrusted-test"},
            json={
                "flow_id": flow_id,
                "product_id": "org.example.membership.monthly",
                "transaction_id": "apple_tx_cert_untrusted",
                "app_account_token": app_account_token,
                "signed_transaction_jws": raw_jws,
                "receipt_data": raw_receipt,
                "event_type": "purchase",
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert response.json()["detail"] == "apple_jws_certificate_untrusted"
    assert response.headers["x-aveli-apple-verify-flow-id"] == flow_id
    assert response.headers["x-aveli-apple-verify-stage"] == "VERIFY_FAILURE"
    records = _apple_stage_records(caplog)
    failed_log = records[-1]
    assert failed_log.jws_trust_comparison["terminal_cert_sha256"] == "AA:BB:CC"
    assert failed_log.jws_certificate_chain[0]["sha256_fingerprint"] == "AA:BB:CC"

    stored = get_default_audit_event_store().list_by_flow_id(flow_id)
    failed = [event for event in stored if event["stage"] == "VERIFY_FAILURE"][-1]
    assert failed["request_id"] == "req-cert-untrusted-test"
    assert failed["http_status_code"] == 422
    assert failed["status_code"] == 422
    assert failed["detail"] == "apple_jws_certificate_untrusted"
    assert failed["failure_reason_class"] == "jws_parse_failed"
    assert failed["error_cluster"] == "APPLE_REJECTED"
    assert failed["exception_type"] == "AppleStoreKitVerificationError"
    assert failed["jws_certificate_chain"] == [
        {
            "index": 0,
            "subject": "CN=Presented StoreKit Testing Root",
            "issuer": "CN=Presented StoreKit Testing Root",
            "serial_number": "01",
            "not_before": "2026-06-11T00:00:00+00:00",
            "not_after": "2027-06-11T00:00:00+00:00",
            "sha256_fingerprint": "AA:BB:CC",
            "spki_sha256_fingerprint": "DD:EE:FF",
            "is_self_signed": True,
            "is_terminal_candidate": True,
        }
    ]
    assert failed["jws_trust_comparison"] == {
        "apple_roots_loaded_count": 3,
        "xcode_roots_loaded_count": 1,
        "apple_root_fingerprints_sha256": ["11:22:33"],
        "xcode_root_fingerprints_sha256": ["44:55:66"],
        "terminal_cert_sha256": "AA:BB:CC",
        "terminal_subject": "CN=Presented StoreKit Testing Root",
        "terminal_issuer": "CN=Presented StoreKit Testing Root",
        "terminal_matches_apple_root": False,
        "terminal_matches_xcode_root": False,
    }

    replay = replay_flow(flow_id)
    assert replay["ordered_events"][-1]["fields"]["detail"] == (
        "apple_jws_certificate_untrusted"
    )
    serialized = json.dumps({"stored": stored, "replay": replay})
    assert raw_jws not in serialized
    assert raw_x5c not in serialized
    assert raw_pem not in serialized
    assert raw_receipt not in serialized
    assert app_account_token not in serialized
    assert "signed_transaction_jws" not in serialized
    assert "receipt_data" not in serialized
    assert "appAccountToken" not in serialized
    assert "x5c" not in serialized
    assert "pem" not in serialized


@pytest.mark.anyio("asyncio")
async def test_apple_course_receipt_only_fails_with_signed_jws_required(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    user_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    _override_current_user(user_id)

    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("receipt-only requests must fail before mapping")
        ),
    )
    monkeypatch.setattr(
        AppleIapAdapter,
        "verify_evidence",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("course receipt-only request must not use verifyReceipt")
        ),
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            json={
                "product_id": "org.example.course.one",
                "transaction_id": "apple_course_tx_123",
                "original_transaction_id": "apple_course_tx_123",
                "app_account_token": native_payments._native_user_binding_token(
                    user_id
                ),
                "receipt_data": "apple-course-receipt-data",
                "raw_payload_reference": "apple:transaction:apple_course_tx_123",
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert response.json()["detail"] == "apple_signed_transaction_jws_required"


@pytest.mark.anyio("asyncio")
async def test_apple_membership_receipt_fallback_flag_is_non_authoritative(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    monkeypatch.setattr(settings, "apple_jws_verification_enabled", True, raising=True)
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_receipt_fallback_enabled",
        True,
        raising=True,
    )
    user_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    _override_current_user(user_id)

    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("receipt-only fallback must fail before mapping")
        ),
    )
    monkeypatch.setattr(
        AppleIapAdapter,
        "verify_evidence",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("legacy AppleIapAdapter must not be authoritative")
        ),
    )
    monkeypatch.setattr(
        AppleReceiptValidationClient,
        "verify_receipt",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("verifyReceipt client must not be called")
        ),
    )

    try:
        response = await async_client.post(
            "/api/native-payments/apple/verify",
            json=_apple_evidence(user_id=user_id).model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 422
    assert response.json()["detail"] == "apple_signed_transaction_jws_required"


@pytest.mark.anyio("asyncio")
async def test_native_prepare_fails_closed_while_provider_disabled(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", False, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", False, raising=True)
    _override_current_user("11111111-1111-4111-8111-111111111111")

    try:
        apple_response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
        google_response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_membership_payload("android"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert apple_response.status_code == 503
    assert apple_response.json()["detail"] == "native_provider_disabled"
    assert google_response.status_code == 503
    assert google_response.json()["detail"] == "native_provider_disabled"


@pytest.mark.anyio("asyncio")
async def test_native_prepare_fails_closed_when_provider_mapping_missing(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    _override_current_user("22222222-2222-4222-8222-222222222222")

    async def fake_mapping(payload, *, user_id: str) -> ProductMapping:
        del payload, user_id
        return ProductMapping(product_key="course:course_native_prepare:purchase")

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        fake_mapping,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 409
    assert response.json()["detail"] == "native_product_mapping_missing"


@pytest.mark.anyio("asyncio")
async def test_native_prepare_real_ios_course_mapping_remains_closed(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    _override_current_user("22222222-2222-4222-8222-222222222222")

    async def fake_get_course(*, course_id: str | None = None, slug: str | None = None):
        del slug
        return {
            "id": course_id,
            "required_enrollment_source": "purchase",
            "sellable": True,
            "price_amount_cents": 1900,
            "price_currency": "sek",
            "stripe_product_id": "prod_course_native",
            "active_stripe_price_id": "price_course_native",
        }

    async def fake_can_purchase_course(current_user, course):
        del current_user, course
        return True, None

    monkeypatch.setattr(native_payments.courses_repo, "get_course", fake_get_course)
    monkeypatch.setattr(
        native_payments.checkout_service,
        "can_purchase_course",
        fake_can_purchase_course,
    )

    try:
        response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 409
    assert response.json()["detail"] == "native_product_mapping_missing"


@pytest.mark.anyio("asyncio")
async def test_native_prepare_fails_closed_when_course_not_sellable(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    _override_current_user("33333333-3333-4333-8333-333333333333")

    async def fake_get_course(*, course_id: str | None = None, slug: str | None = None):
        del course_id, slug
        return {
            "id": "course_native_prepare",
            "required_enrollment_source": "purchase",
            "sellable": False,
            "price_amount_cents": 1900,
            "price_currency": "sek",
            "stripe_product_id": "prod_course_native",
            "active_stripe_price_id": "price_course_native",
        }

    monkeypatch.setattr(native_payments.courses_repo, "get_course", fake_get_course)

    try:
        response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 409
    assert response.json()["detail"] == "native_product_not_sellable"


@pytest.mark.anyio("asyncio")
async def test_native_prepare_returns_ios_product_key_product_id_and_binding(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    user_id = "44444444-4444-4444-8444-444444444444"
    _override_current_user(user_id)

    async def fake_mapping(payload, *, user_id: str) -> ProductMapping:
        assert payload.course_id == "course_native_prepare"
        assert user_id == "44444444-4444-4444-8444-444444444444"
        return ProductMapping(
            product_key="course:course_native_prepare:purchase",
            apple_product_id="apple.course.native.prepare",
        )

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        fake_mapping,
    )

    try:
        first = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
        second = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert first.status_code == 200
    assert second.status_code == 200
    body = first.json()
    assert body["product_key"] == "course:course_native_prepare:purchase"
    assert body["provider_product_id"] == "apple.course.native.prepare"
    UUID(body["app_account_token"])
    assert body["app_account_token"] == second.json()["app_account_token"]
    assert body["app_account_token"] != user_id
    assert "obfuscated_external_account_id" not in body


@pytest.mark.anyio("asyncio")
async def test_native_prepare_returns_android_membership_product_id_and_binding(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)
    user_id = "55555555-5555-4555-8555-555555555555"
    _override_current_user(user_id)

    async def fake_mapping(payload, *, user_id: str) -> ProductMapping:
        assert payload.membership_interval.value == "month"
        assert user_id == "55555555-5555-4555-8555-555555555555"
        return ProductMapping(
            product_key="membership:month",
            google_product_id="google.membership.month.prepare",
        )

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        fake_mapping,
    )

    try:
        first = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_membership_payload("android"),
        )
        second = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_membership_payload("android"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert first.status_code == 200
    assert second.status_code == 200
    body = first.json()
    assert body["product_key"] == "membership:month"
    assert body["provider_product_id"] == "google.membership.month.prepare"
    UUID(body["obfuscated_external_account_id"])
    assert (
        body["obfuscated_external_account_id"]
        == second.json()["obfuscated_external_account_id"]
    )
    assert body["obfuscated_external_account_id"] != user_id
    assert "app_account_token" not in body


@pytest.mark.anyio("asyncio")
async def test_native_prepare_does_not_call_adapters_or_settlement(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    _override_current_user("66666666-6666-4666-8666-666666666666")

    async def fake_mapping(payload, *, user_id: str) -> ProductMapping:
        del payload, user_id
        return ProductMapping(
            product_key="course:course_native_prepare:purchase",
            apple_product_id="apple.course.native.prepare",
        )

    def fail_adapter(*args, **kwargs):
        del args, kwargs
        raise AssertionError("prepare must not call native verification adapters")

    async def fail_settlement(*args, **kwargs):
        del args, kwargs
        raise AssertionError("prepare must not call settlement")

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        fake_mapping,
    )
    monkeypatch.setattr(AppleIapAdapter, "verify_evidence", fail_adapter)
    monkeypatch.setattr(GooglePlayBillingAdapter, "verify_evidence", fail_adapter)
    monkeypatch.setattr(payment_settlement, "settle_purchase_event", fail_settlement)

    try:
        response = await async_client.post(
            "/api/native-payments/prepare",
            json=_prepare_course_payload("ios"),
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200


def test_phase_4a_does_not_add_frontend_native_runtime_dependency() -> None:
    pubspec = (_repo_root() / "frontend/pubspec.yaml").read_text(encoding="utf-8")

    assert "in_app_purchase" in pubspec
    assert "billing_client" not in pubspec
    assert "store_kit" not in pubspec


_OVERRIDE_USER_ID = str(uuid4())


def _override_current_user(user_id: str | None = None) -> None:
    async def fake_current_user() -> dict[str, str]:
        return {"user_id": user_id or _OVERRIDE_USER_ID}

    app.dependency_overrides[get_current_user] = fake_current_user


def _call(calls: list[tuple[str, dict]], name: str) -> dict:
    return next(payload for call_name, payload in calls if call_name == name)


def _apple_stage_records(caplog):
    return [
        record
        for record in caplog.records
        if record.name == "app.apple_iap_verification"
        and record.getMessage() == "APPLE_IAP_VERIFY_STAGE"
    ]
