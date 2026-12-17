from __future__ import annotations

import json
from uuid import uuid4

import pytest

from app.routes import app_review_diagnostics
from app.services.app_review_audit_store import get_default_audit_event_store


pytestmark = pytest.mark.anyio("asyncio")


RAW_JWS = "raw.header.payload.signature"
RAW_X5C = "MIIRAWX5CCERTBASE64"
RAW_PEM = "-----BEGIN CERTIFICATE-----\nraw\n-----END CERTIFICATE-----"
RAW_RECEIPT = "apple-receipt-data-secret"
RAW_APP_ACCOUNT_TOKEN = "raw-app-account-token-secret"
RAW_EMAIL = "learner@example.com"
RAW_NAME = "Learner Person"


def _append_untrusted_jws_flow(flow_id: str) -> None:
    get_default_audit_event_store().append_event(
        {
            "flow_id": flow_id,
            "source": "backend",
            "stage": "FAILED",
            "event_type": "apple_iap_verify_stage",
            "timestamp": "2026-06-15T10:00:00+00:00",
            "request_id": "req-jws-trust-test",
            "product_id": "org.example.membership.monthly",
            "purchase_event_type": "purchase",
            "http_status_code": 422,
            "detail": "apple_jws_certificate_untrusted",
            "error_code": "apple_jws_certificate_untrusted",
            "failure_reason_class": "jws_parse_failed",
            "cluster_type": "APPLE_REJECTED",
            "jws_certificate_chain": [
                {
                    "index": 0,
                    "subject": "CN=Presented StoreKit Leaf",
                    "issuer": "CN=Presented StoreKit Root",
                    "serial_number": "01",
                    "not_before": "2026-06-11T00:00:00+00:00",
                    "not_after": "2027-06-11T00:00:00+00:00",
                    "sha256_fingerprint": "AA:BB:CC",
                    "spki_sha256_fingerprint": "DD:EE:FF",
                    "is_self_signed": False,
                    "is_terminal_candidate": False,
                    "x5c": RAW_X5C,
                    "pem": RAW_PEM,
                    "appAccountToken": RAW_APP_ACCOUNT_TOKEN,
                    "email": RAW_EMAIL,
                    "name": RAW_NAME,
                },
                {
                    "index": 1,
                    "subject": "CN=Presented StoreKit Root",
                    "issuer": "CN=Presented StoreKit Root",
                    "serial_number": "02",
                    "not_before": "2026-06-11T00:00:00+00:00",
                    "not_after": "2027-06-11T00:00:00+00:00",
                    "sha256_fingerprint": "11:22:33",
                    "spki_sha256_fingerprint": "44:55:66",
                    "is_self_signed": True,
                    "is_terminal_candidate": True,
                },
            ],
            "jws_trust_comparison": {
                "apple_roots_loaded_count": 3,
                "xcode_roots_loaded_count": 1,
                "apple_root_fingerprints_sha256": ["77:88:99"],
                "xcode_root_fingerprints_sha256": ["AA:AA:AA"],
                "terminal_cert_sha256": "11:22:33",
                "terminal_subject": "CN=Presented StoreKit Root",
                "terminal_issuer": "CN=Presented StoreKit Root",
                "terminal_matches_apple_root": False,
                "terminal_matches_xcode_root": False,
                "raw_jws": RAW_JWS,
                "x5c": RAW_X5C,
                "pem": RAW_PEM,
            },
            "signed_transaction_jws": RAW_JWS,
            "receipt_data": RAW_RECEIPT,
            "app_account_token": RAW_APP_ACCOUNT_TOKEN,
            "email": RAW_EMAIL,
            "name": RAW_NAME,
        }
    )


async def test_apple_jws_trust_endpoint_returns_safe_metadata(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(app_review_diagnostics, "_app_env_lower", lambda: "sandbox")
    flow_id = f"jws-trust-{uuid4()}"
    _append_untrusted_jws_flow(flow_id)

    response = await async_client.get(f"/flow/{flow_id}/apple-jws-trust")

    assert response.status_code == 200
    body = response.json()
    assert body["flow_id"] == flow_id
    assert body["request_id"] == "req-jws-trust-test"
    assert body["product_id"] == "org.example.membership.monthly"
    assert body["purchase_event_type"] == "purchase"
    assert body["stage"] == "FAILED"
    assert body["http_status_code"] == 422
    assert body["detail"] == "apple_jws_certificate_untrusted"
    assert body["error_code"] == "apple_jws_certificate_untrusted"
    assert body["failure_reason_class"] == "jws_parse_failed"
    assert body["cluster_type"] == "APPLE_REJECTED"
    assert body["settlement_reached"] is False
    assert body["jws_certificate_chain"] == [
        {
            "index": 0,
            "subject": "CN=Presented StoreKit Leaf",
            "issuer": "CN=Presented StoreKit Root",
            "serial_number": "01",
            "not_before": "2026-06-11T00:00:00+00:00",
            "not_after": "2027-06-11T00:00:00+00:00",
            "sha256_fingerprint": "AA:BB:CC",
            "spki_sha256_fingerprint": "DD:EE:FF",
            "is_self_signed": False,
            "is_terminal_candidate": False,
        },
        {
            "index": 1,
            "subject": "CN=Presented StoreKit Root",
            "issuer": "CN=Presented StoreKit Root",
            "serial_number": "02",
            "not_before": "2026-06-11T00:00:00+00:00",
            "not_after": "2027-06-11T00:00:00+00:00",
            "sha256_fingerprint": "11:22:33",
            "spki_sha256_fingerprint": "44:55:66",
            "is_self_signed": True,
            "is_terminal_candidate": True,
        },
    ]
    assert body["jws_trust_comparison"] == {
        "apple_roots_loaded_count": 3,
        "xcode_roots_loaded_count": 1,
        "apple_root_fingerprints_sha256": ["77:88:99"],
        "xcode_root_fingerprints_sha256": ["AA:AA:AA"],
        "terminal_cert_sha256": "11:22:33",
        "terminal_subject": "CN=Presented StoreKit Root",
        "terminal_issuer": "CN=Presented StoreKit Root",
        "terminal_matches_apple_root": False,
        "terminal_matches_xcode_root": False,
    }


async def test_apple_jws_trust_endpoint_omits_raw_sensitive_material(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(app_review_diagnostics, "_app_env_lower", lambda: "sandbox")
    flow_id = f"jws-trust-redaction-{uuid4()}"
    _append_untrusted_jws_flow(flow_id)

    response = await async_client.get(f"/flow/{flow_id}/apple-jws-trust")

    assert response.status_code == 200
    serialized = json.dumps(response.json())
    for forbidden in (
        RAW_JWS,
        RAW_X5C,
        RAW_PEM,
        RAW_RECEIPT,
        RAW_APP_ACCOUNT_TOKEN,
        RAW_EMAIL,
        RAW_NAME,
    ):
        assert forbidden not in serialized
    for forbidden_key in (
        "raw_jws",
        "x5c",
        "pem",
        "receipt_data",
        "signed_transaction_jws",
        "app_account_token",
        "appAccountToken",
        "email",
        "name",
    ):
        assert f'"{forbidden_key}"' not in serialized


async def test_apple_jws_trust_endpoint_fails_closed_in_production(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        app_review_diagnostics,
        "_app_env_lower",
        lambda: "production",
    )
    flow_id = f"jws-trust-prod-{uuid4()}"
    _append_untrusted_jws_flow(flow_id)

    response = await async_client.get(f"/flow/{flow_id}/apple-jws-trust")

    assert response.status_code == 404
    assert response.json()["detail"] == "Not found"


async def test_apple_jws_trust_endpoint_keeps_explain_projection_compatible(
    async_client,
    monkeypatch,
) -> None:
    monkeypatch.setattr(app_review_diagnostics, "_app_env_lower", lambda: "sandbox")
    flow_id = f"jws-trust-explain-{uuid4()}"
    _append_untrusted_jws_flow(flow_id)

    explain = await async_client.get(f"/flow/{flow_id}/explain")
    trust = await async_client.get(f"/flow/{flow_id}/apple-jws-trust")

    assert explain.status_code == 200
    assert trust.status_code == 200
    serialized_explain = json.dumps(explain.json())
    assert "jws_certificate_chain" not in serialized_explain
    assert "jws_trust_comparison" not in serialized_explain
    assert explain.json()["settlement_outcome"]["settled"] is False
