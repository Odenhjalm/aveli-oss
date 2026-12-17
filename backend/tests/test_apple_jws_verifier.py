from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from jose import jwt

from app.config import Settings
from app.services.apple_jws_verifier import (
    APPLE_JWS_TRUST_SOURCE_APPLE_ROOT,
    APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    AppleJWSVerificationError,
    AppleJWSVerifier,
    XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_ID_PREFIX,
    XCODE_STOREKIT_TEST_TRANSACTION_ID_PREFIX,
    hash_signed_payload,
    normalize_apple_environment,
)
from app.services.apple_storekit2_verification import (
    verify_apple_storekit2_transaction_jws,
)
from app.services.apple_storekit_purchase import AppleStoreKitVerificationError


CERT_NOW = datetime(2026, 6, 11, tzinfo=timezone.utc)
VALID_TRANSACTION_PAYLOAD = {
    "bundleId": "org.example.aveli",
    "environment": "Sandbox",
    "transactionId": "100000000000001",
    "originalTransactionId": "100000000000000",
    "webOrderLineItemId": "200000000000001",
    "productId": "org.example.membership.monthly",
    "appAccountToken": "11111111-1111-5111-8111-111111111111",
    "type": "Auto-Renewable Subscription",
    "inAppOwnershipType": "PURCHASED",
    "purchaseDate": 1780920000000,
    "originalPurchaseDate": 1780916400000,
    "expiresDate": 1783512000000,
}


def _certificate_name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _self_signed_root(common_name: str) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    root_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = _certificate_name(common_name)
    root_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(CERT_NOW - timedelta(days=1))
        .not_valid_after(CERT_NOW + timedelta(days=365))
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(root_key, hashes.SHA256())
    )
    return root_key, root_cert


def _signed_leaf(
    *,
    issuer_key: rsa.RSAPrivateKey,
    issuer_cert: x509.Certificate,
    common_name: str = "StoreKit Leaf",
) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(_certificate_name(common_name))
        .issuer_name(issuer_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(CERT_NOW - timedelta(days=1))
        .not_valid_after(CERT_NOW + timedelta(days=30))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(issuer_key, hashes.SHA256())
    )
    return leaf_key, leaf_cert


def _cert_pem(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")


def _cert_x5c(cert: x509.Certificate) -> str:
    return base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode(
        "ascii"
    )


def _cert_sha256(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def _private_key_pem(key: ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")


def _signed_transaction_jws(
    *,
    signing_key: ec.EllipticCurvePrivateKey,
    leaf_cert: x509.Certificate,
    payload: dict[str, object] | None = None,
    certificate_chain: list[x509.Certificate] | None = None,
) -> str:
    chain = certificate_chain or [leaf_cert]
    return jwt.encode(
        payload or VALID_TRANSACTION_PAYLOAD,
        _private_key_pem(signing_key),
        algorithm="ES256",
        headers={"x5c": [_cert_x5c(cert) for cert in chain]},
    )


def test_valid_synthetic_jws_maps_transaction_fields() -> None:
    verifier = AppleJWSVerifier(decoder=lambda _jws: VALID_TRANSACTION_PAYLOAD)

    verified = verifier.verify_signed_transaction(
        "header.payload.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )

    assert verified.provider_environment == "sandbox"
    assert verified.transaction_id == "100000000000001"
    assert verified.original_transaction_id == "100000000000000"
    assert verified.web_order_line_item_id == "200000000000001"
    assert verified.product_id == "org.example.membership.monthly"
    assert verified.bundle_id == "org.example.aveli"
    assert verified.app_account_token == "11111111-1111-5111-8111-111111111111"
    assert verified.purchase_date == datetime(
        2026,
        6,
        8,
        12,
        0,
        tzinfo=timezone.utc,
    )
    assert verified.signed_transaction_jws_hash == hash_signed_payload(
        "header.payload.signature"
    )


def test_xcode_storekit_testing_transaction_identity_is_separate_and_stable() -> None:
    payload = {
        **VALID_TRANSACTION_PAYLOAD,
        "environment": "Xcode",
        "transactionId": "0",
        "originalTransactionId": "0",
        "webOrderLineItemId": "0",
    }
    verifier = AppleJWSVerifier(decoder=lambda _jws: payload)

    first = verifier.normalize_verified_transaction(
        payload,
        signed_transaction_jws="header.payload.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
        trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    )
    resigned = verifier.normalize_verified_transaction(
        payload,
        signed_transaction_jws="resigned.payload.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
        trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    )
    next_simulated_transaction = verifier.normalize_verified_transaction(
        {**payload, "purchaseDate": 1780920300000},
        signed_transaction_jws="next.payload.signature",
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
        trust_source=APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    )

    assert first.provider_environment == "sandbox"
    assert first.raw_transaction_id == "0"
    assert first.raw_original_transaction_id == "0"
    assert first.transaction_id.startswith(XCODE_STOREKIT_TEST_TRANSACTION_ID_PREFIX)
    assert first.original_transaction_id is not None
    assert first.original_transaction_id.startswith(
        XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_ID_PREFIX
    )
    assert first.transaction_id == resigned.transaction_id
    assert first.original_transaction_id == resigned.original_transaction_id
    assert first.signed_transaction_jws_hash != resigned.signed_transaction_jws_hash
    assert next_simulated_transaction.transaction_id != first.transaction_id


def test_wrong_bundle_id_fails_closed() -> None:
    verifier = AppleJWSVerifier(decoder=lambda _jws: VALID_TRANSACTION_PAYLOAD)

    with pytest.raises(AppleJWSVerificationError, match="bundle_id_mismatch"):
        verifier.verify_signed_transaction(
            "header.payload.signature",
            expected_bundle_id="com.other",
            expected_environment="sandbox",
        )


def test_wrong_environment_fails_closed() -> None:
    verifier = AppleJWSVerifier(decoder=lambda _jws: VALID_TRANSACTION_PAYLOAD)

    with pytest.raises(AppleJWSVerificationError, match="environment_mismatch"):
        verifier.verify_signed_transaction(
            "header.payload.signature",
            expected_bundle_id="org.example.aveli",
            expected_environment="production",
        )


def test_malformed_and_unsigned_payloads_fail_closed() -> None:
    verifier = AppleJWSVerifier()

    with pytest.raises(AppleJWSVerificationError, match="compact_signature_required"):
        verifier.decode_apple_signed_jws("not-a-jws")

    with pytest.raises(AppleJWSVerificationError, match="header_invalid"):
        verifier.decode_apple_signed_jws("unsigned.payload.signature")


def test_environment_normalization_is_explicit() -> None:
    assert normalize_apple_environment("Sandbox") == "sandbox"
    assert normalize_apple_environment("Production") == "production"
    with pytest.raises(AppleJWSVerificationError):
        normalize_apple_environment("live")


def test_xcode_storekit_test_cert_is_rejected_by_default() -> None:
    xcode_root_key, xcode_root_cert = _self_signed_root("StoreKit")
    leaf_key, leaf_cert = _signed_leaf(
        issuer_key=xcode_root_key,
        issuer_cert=xcode_root_cert,
    )
    _, apple_root_cert = _self_signed_root("Apple Root CA - G3")
    signed_jws = _signed_transaction_jws(signing_key=leaf_key, leaf_cert=leaf_cert)

    verifier = AppleJWSVerifier(
        root_certificates_pem=_cert_pem(apple_root_cert),
        now=CERT_NOW,
    )

    with pytest.raises(AppleJWSVerificationError, match="certificate_untrusted"):
        verifier.verify_signed_transaction(
            signed_jws,
            expected_bundle_id="org.example.aveli",
            expected_environment="sandbox",
        )


def test_untrusted_certificate_error_includes_safe_chain_metadata() -> None:
    presented_root_key, presented_root_cert = _self_signed_root(
        "Presented StoreKit Root"
    )
    leaf_key, leaf_cert = _signed_leaf(
        issuer_key=presented_root_key,
        issuer_cert=presented_root_cert,
        common_name="Presented StoreKit Leaf",
    )
    _, apple_root_cert = _self_signed_root("Apple Root CA - G3")
    _, trusted_xcode_root_cert = _self_signed_root("Trusted StoreKit Root")
    signed_jws = _signed_transaction_jws(
        signing_key=leaf_key,
        leaf_cert=leaf_cert,
        certificate_chain=[leaf_cert, presented_root_cert],
    )

    verifier = AppleJWSVerifier(
        root_certificates_pem=_cert_pem(apple_root_cert),
        xcode_storekit_testing_trust_enabled=True,
        xcode_storekit_testing_root_certificates_pem=_cert_pem(trusted_xcode_root_cert),
        now=CERT_NOW,
    )

    with pytest.raises(
        AppleJWSVerificationError, match="certificate_untrusted"
    ) as caught:
        verifier.verify_signed_transaction(
            signed_jws,
            expected_bundle_id="org.example.aveli",
            expected_environment="sandbox",
        )

    metadata = caught.value.safe_metadata
    chain = metadata["jws_certificate_chain"]
    comparison = metadata["jws_trust_comparison"]

    assert [cert["index"] for cert in chain] == [0, 1]
    assert chain[0]["subject"] == "CN=Presented StoreKit Leaf"
    assert chain[0]["issuer"] == "CN=Presented StoreKit Root"
    assert chain[0]["is_self_signed"] is False
    assert chain[0]["is_terminal_candidate"] is False
    assert chain[1]["subject"] == "CN=Presented StoreKit Root"
    assert chain[1]["issuer"] == "CN=Presented StoreKit Root"
    assert chain[1]["sha256_fingerprint"] == _cert_sha256(presented_root_cert)
    assert chain[1]["spki_sha256_fingerprint"]
    assert chain[1]["is_self_signed"] is True
    assert chain[1]["is_terminal_candidate"] is True

    assert comparison == {
        "apple_roots_loaded_count": 1,
        "xcode_roots_loaded_count": 1,
        "apple_root_fingerprints_sha256": [_cert_sha256(apple_root_cert)],
        "xcode_root_fingerprints_sha256": [_cert_sha256(trusted_xcode_root_cert)],
        "terminal_cert_sha256": _cert_sha256(presented_root_cert),
        "terminal_subject": "CN=Presented StoreKit Root",
        "terminal_issuer": "CN=Presented StoreKit Root",
        "terminal_matches_apple_root": False,
        "terminal_matches_xcode_root": False,
    }

    serialized = json.dumps(metadata)
    assert signed_jws not in serialized
    assert _cert_x5c(presented_root_cert) not in serialized
    assert "BEGIN CERTIFICATE" not in serialized
    assert VALID_TRANSACTION_PAYLOAD["appAccountToken"] not in serialized


def test_storekit2_untrusted_certificate_still_returns_422_and_no_settlement() -> None:
    presented_root_key, presented_root_cert = _self_signed_root(
        "Presented StoreKit Root"
    )
    leaf_key, leaf_cert = _signed_leaf(
        issuer_key=presented_root_key,
        issuer_cert=presented_root_cert,
    )
    _, apple_root_cert = _self_signed_root("Apple Root CA - G3")
    signed_jws = _signed_transaction_jws(
        signing_key=leaf_key,
        leaf_cert=leaf_cert,
        certificate_chain=[leaf_cert, presented_root_cert],
    )
    verifier = AppleJWSVerifier(
        root_certificates_pem=_cert_pem(apple_root_cert),
        now=CERT_NOW,
    )

    with pytest.raises(AppleStoreKitVerificationError) as caught:
        verify_apple_storekit2_transaction_jws(signed_jws, verifier=verifier)

    assert caught.value.status_code == 422
    assert caught.value.detail == "apple_jws_certificate_untrusted"
    assert caught.value.result.status == "verification_failed"
    assert caught.value.result.settleable is False
    assert caught.value.safe_metadata["jws_trust_comparison"][
        "terminal_cert_sha256"
    ] == _cert_sha256(presented_root_cert)


def test_xcode_storekit_test_cert_is_accepted_only_when_enabled() -> None:
    xcode_root_key, xcode_root_cert = _self_signed_root("StoreKit")
    leaf_key, leaf_cert = _signed_leaf(
        issuer_key=xcode_root_key,
        issuer_cert=xcode_root_cert,
    )
    _, apple_root_cert = _self_signed_root("Apple Root CA - G3")
    signed_jws = _signed_transaction_jws(signing_key=leaf_key, leaf_cert=leaf_cert)

    verifier = AppleJWSVerifier(
        root_certificates_pem=_cert_pem(apple_root_cert),
        xcode_storekit_testing_trust_enabled=True,
        xcode_storekit_testing_root_certificates_pem=_cert_pem(xcode_root_cert),
        now=CERT_NOW,
    )

    verified = verifier.verify_signed_transaction(
        signed_jws,
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )

    assert verified.trust_source == APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST
    assert verified.transaction_id == VALID_TRANSACTION_PAYLOAD["transactionId"]
    assert verified.product_id == VALID_TRANSACTION_PAYLOAD["productId"]


def test_apple_root_verification_behavior_is_unchanged_when_xcode_trust_is_enabled() -> (
    None
):
    apple_root_key, apple_root_cert = _self_signed_root("Apple Root CA - G3")
    leaf_key, leaf_cert = _signed_leaf(
        issuer_key=apple_root_key,
        issuer_cert=apple_root_cert,
        common_name="Apple StoreKit Leaf",
    )
    _, xcode_root_cert = _self_signed_root("StoreKit")
    signed_jws = _signed_transaction_jws(signing_key=leaf_key, leaf_cert=leaf_cert)

    verifier = AppleJWSVerifier(
        root_certificates_pem=_cert_pem(apple_root_cert),
        xcode_storekit_testing_trust_enabled=True,
        xcode_storekit_testing_root_certificates_pem=_cert_pem(xcode_root_cert),
        now=CERT_NOW,
    )

    verified = verifier.verify_signed_transaction(
        signed_jws,
        expected_bundle_id="org.example.aveli",
        expected_environment="sandbox",
    )

    assert verified.trust_source == APPLE_JWS_TRUST_SOURCE_APPLE_ROOT


def test_xcode_storekit_test_trust_config_requires_root_pem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")

    with pytest.raises(ValueError, match="requires .*ROOT_CERTIFICATES_PEM"):
        Settings(
            _env_file=None,
            apple_xcode_storekit_testing_trust_enabled=True,
        )


def test_production_config_cannot_enable_xcode_storekit_test_trust(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, xcode_root_cert = _self_signed_root("StoreKit")
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(ValueError, match="cannot be enabled in production"):
        Settings(
            _env_file=None,
            apple_xcode_storekit_testing_trust_enabled=True,
            apple_xcode_storekit_testing_root_certificates_pem=_cert_pem(
                xcode_root_cert
            ),
        )
