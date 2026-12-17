from __future__ import annotations

import base64
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from jose import jwt

from ..config import settings

try:  # pragma: no cover - exercised when runtime trust roots are configured.
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
except ImportError:  # pragma: no cover - dependency comes from python-jose extras.
    x509 = None  # type: ignore[assignment]
    InvalidSignature = Exception  # type: ignore[assignment]
    hashes = None  # type: ignore[assignment]
    serialization = None  # type: ignore[assignment]
    ec = None  # type: ignore[assignment]
    padding = None  # type: ignore[assignment]
    rsa = None  # type: ignore[assignment]


AppleJWSDecoder = Callable[[str], Mapping[str, Any]]

APPLE_JWS_TRUST_SOURCE_APPLE_ROOT = "apple_root"
APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST = "xcode_storekit_test"
APPLE_JWS_TRUST_SOURCE_SYNTHETIC_DECODER = "synthetic_decoder"
XCODE_STOREKIT_TEST_TRANSACTION_ID_PREFIX = "xcode:"
XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_ID_PREFIX = "xcode-original:"

_XCODE_STOREKIT_TEST_TRANSACTION_IDENTITY_FIELDS = (
    "bundleId",
    "productId",
    "transactionId",
    "originalTransactionId",
    "webOrderLineItemId",
    "appAccountToken",
    "purchaseDate",
    "originalPurchaseDate",
    "type",
    "inAppOwnershipType",
    "subscriptionGroupIdentifier",
)
_XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_IDENTITY_FIELDS = (
    "bundleId",
    "productId",
    "originalTransactionId",
    "appAccountToken",
    "originalPurchaseDate",
    "type",
    "subscriptionGroupIdentifier",
)


class AppleJWSVerificationError(RuntimeError):
    """Raised when Apple signed transaction evidence fails closed."""

    def __init__(
        self,
        detail: str,
        *,
        safe_metadata: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.safe_metadata = dict(safe_metadata or {})


@dataclass(frozen=True)
class AppleVerifiedTransactionJWS:
    provider_environment: str
    transaction_id: str
    original_transaction_id: str | None
    web_order_line_item_id: str | None
    product_id: str
    bundle_id: str
    app_account_token: str | None
    transaction_type: str | None
    ownership_type: str | None
    purchase_date: datetime | None
    original_purchase_date: datetime | None
    expires_at: datetime | None
    revocation_date: datetime | None
    revocation_reason: str | None
    signed_transaction_jws_hash: str
    decoded_transaction: dict[str, Any]
    trust_source: str = APPLE_JWS_TRUST_SOURCE_APPLE_ROOT
    raw_transaction_id: str | None = None
    raw_original_transaction_id: str | None = None


@dataclass(frozen=True)
class _DecodedAppleJWS:
    payload: dict[str, Any]
    trust_source: str


def hash_signed_payload(signed_payload: str) -> str:
    value = str(signed_payload or "").strip()
    if not value:
        raise AppleJWSVerificationError("apple_jws_payload_required")
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_apple_environment(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"sandbox", "xcode"}:
        return "sandbox"
    if normalized in {"production", "prod"}:
        return "production"
    raise AppleJWSVerificationError("apple_jws_environment_invalid")


def _stable_payload_text(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _xcode_storekit_testing_identity_hash(
    payload: Mapping[str, Any],
    *,
    fields: Sequence[str],
) -> str:
    identity = {field: _stable_payload_text(payload, field) for field in fields}
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def xcode_storekit_testing_transaction_id(payload: Mapping[str, Any]) -> str:
    return (
        XCODE_STOREKIT_TEST_TRANSACTION_ID_PREFIX
        + _xcode_storekit_testing_identity_hash(
            payload,
            fields=_XCODE_STOREKIT_TEST_TRANSACTION_IDENTITY_FIELDS,
        )
    )


def xcode_storekit_testing_original_transaction_id(
    payload: Mapping[str, Any],
) -> str | None:
    if _stable_payload_text(payload, "originalTransactionId") is None:
        return None
    return (
        XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_ID_PREFIX
        + _xcode_storekit_testing_identity_hash(
            payload,
            fields=_XCODE_STOREKIT_TEST_ORIGINAL_TRANSACTION_IDENTITY_FIELDS,
        )
    )


def _required_text(payload: Mapping[str, Any], key: str, detail: str) -> str:
    value = str(payload.get(key) or "").strip()
    if not value:
        raise AppleJWSVerificationError(detail)
    return value


def _optional_text(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _apple_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc)
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        raise AppleJWSVerificationError("apple_jws_datetime_invalid") from None


def _expected_bundle_id(value: str | None) -> str:
    expected = str(value or settings.apple_iap_bundle_id or "").strip()
    if not expected:
        raise AppleJWSVerificationError("apple_jws_bundle_id_required")
    return expected


def _expected_environment(value: str | None) -> str:
    configured = (
        value
        or settings.apple_app_store_server_environment
        or settings.apple_iap_environment
        or ""
    )
    return normalize_apple_environment(configured)


def _pem_blocks(value: str | None) -> list[bytes]:
    if not value:
        return []
    blocks: list[bytes] = []
    current: list[str] = []
    for line in value.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        current.append(stripped)
        if stripped == "-----END CERTIFICATE-----":
            blocks.append(("\n".join(current) + "\n").encode("utf-8"))
            current = []
    return blocks


def _certificate_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    raise AppleJWSVerificationError("apple_jws_certificate_time_invalid")


def _cert_not_before(cert: Any) -> datetime:
    value = getattr(cert, "not_valid_before_utc", None)
    if value is None:
        value = getattr(cert, "not_valid_before", None)
    return _certificate_datetime(value)


def _cert_not_after(cert: Any) -> datetime:
    value = getattr(cert, "not_valid_after_utc", None)
    if value is None:
        value = getattr(cert, "not_valid_after", None)
    return _certificate_datetime(value)


class AppleJWSVerifier:
    def __init__(
        self,
        *,
        decoder: AppleJWSDecoder | None = None,
        root_certificates_pem: str | None = None,
        xcode_storekit_testing_trust_enabled: bool | None = None,
        xcode_storekit_testing_root_certificates_pem: str | None = None,
        now: datetime | None = None,
    ) -> None:
        self._decoder = decoder
        self._root_certificates_pem = root_certificates_pem
        self._xcode_storekit_testing_trust_enabled = (
            xcode_storekit_testing_trust_enabled
        )
        self._xcode_storekit_testing_root_certificates_pem = (
            xcode_storekit_testing_root_certificates_pem
        )
        self._now = now

    def decode_apple_signed_jws(self, signed_jws: str) -> dict[str, Any]:
        value = str(signed_jws or "").strip()
        if value.count(".") != 2:
            raise AppleJWSVerificationError("apple_jws_compact_signature_required")
        if self._decoder is not None:
            decoded = dict(self._decoder(value))
            if not decoded:
                raise AppleJWSVerificationError("apple_jws_payload_empty")
            return decoded
        return self._decode_and_verify_compact_jws(value).payload

    def verify_signed_transaction(
        self,
        signed_transaction_jws: str,
        *,
        expected_bundle_id: str | None = None,
        expected_environment: str | None = None,
    ) -> AppleVerifiedTransactionJWS:
        value = str(signed_transaction_jws or "").strip()
        if value.count(".") != 2:
            raise AppleJWSVerificationError("apple_jws_compact_signature_required")
        if self._decoder is not None:
            decoded = dict(self._decoder(value))
            if not decoded:
                raise AppleJWSVerificationError("apple_jws_payload_empty")
            trust_source = APPLE_JWS_TRUST_SOURCE_SYNTHETIC_DECODER
        else:
            verified = self._decode_and_verify_compact_jws(value)
            decoded = verified.payload
            trust_source = verified.trust_source
        return self.normalize_verified_transaction(
            decoded,
            signed_transaction_jws=value,
            expected_bundle_id=expected_bundle_id,
            expected_environment=expected_environment,
            trust_source=trust_source,
        )

    def normalize_verified_transaction(
        self,
        payload: Mapping[str, Any],
        *,
        signed_transaction_jws: str,
        expected_bundle_id: str | None = None,
        expected_environment: str | None = None,
        trust_source: str = APPLE_JWS_TRUST_SOURCE_APPLE_ROOT,
    ) -> AppleVerifiedTransactionJWS:
        bundle_id = _required_text(payload, "bundleId", "apple_jws_bundle_id_missing")
        if bundle_id != _expected_bundle_id(expected_bundle_id):
            raise AppleJWSVerificationError("apple_jws_bundle_id_mismatch")

        raw_environment = _required_text(
            payload, "environment", "apple_jws_environment_missing"
        )
        environment = normalize_apple_environment(raw_environment)
        if environment != _expected_environment(expected_environment):
            raise AppleJWSVerificationError("apple_jws_environment_mismatch")

        transaction_id = _required_text(
            payload,
            "transactionId",
            "apple_jws_transaction_id_missing",
        )
        product_id = _required_text(
            payload, "productId", "apple_jws_product_id_missing"
        )
        original_transaction_id = _optional_text(payload, "originalTransactionId")
        raw_transaction_id: str | None = None
        raw_original_transaction_id: str | None = None
        if (
            trust_source == APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST
            and raw_environment.strip().lower() == "xcode"
        ):
            raw_transaction_id = transaction_id
            raw_original_transaction_id = original_transaction_id
            transaction_id = xcode_storekit_testing_transaction_id(payload)
            original_transaction_id = xcode_storekit_testing_original_transaction_id(
                payload
            )

        return AppleVerifiedTransactionJWS(
            provider_environment=environment,
            transaction_id=transaction_id,
            original_transaction_id=original_transaction_id,
            web_order_line_item_id=_optional_text(payload, "webOrderLineItemId"),
            product_id=product_id,
            bundle_id=bundle_id,
            app_account_token=_optional_text(payload, "appAccountToken"),
            transaction_type=_optional_text(payload, "type"),
            ownership_type=_optional_text(payload, "inAppOwnershipType"),
            purchase_date=_apple_datetime(payload.get("purchaseDate")),
            original_purchase_date=_apple_datetime(payload.get("originalPurchaseDate")),
            expires_at=_apple_datetime(payload.get("expiresDate")),
            revocation_date=_apple_datetime(payload.get("revocationDate")),
            revocation_reason=_optional_text(payload, "revocationReason"),
            signed_transaction_jws_hash=hash_signed_payload(signed_transaction_jws),
            decoded_transaction=dict(payload),
            trust_source=trust_source,
            raw_transaction_id=raw_transaction_id,
            raw_original_transaction_id=raw_original_transaction_id,
        )

    def _decode_and_verify_compact_jws(self, signed_jws: str) -> _DecodedAppleJWS:
        if x509 is None or serialization is None:
            raise AppleJWSVerificationError("apple_jws_crypto_unavailable")

        try:
            header = jwt.get_unverified_header(signed_jws)
        except Exception as exc:
            raise AppleJWSVerificationError("apple_jws_header_invalid") from exc

        if header.get("alg") != "ES256":
            raise AppleJWSVerificationError("apple_jws_algorithm_invalid")
        x5c_chain = header.get("x5c")
        if not isinstance(x5c_chain, Sequence) or isinstance(x5c_chain, (str, bytes)):
            raise AppleJWSVerificationError("apple_jws_certificate_chain_missing")
        certificates = self._load_certificate_chain(x5c_chain)
        trust_source = self._validate_certificate_chain(certificates)
        leaf_key = (
            certificates[0]
            .public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

        try:
            decoded = jwt.decode(
                signed_jws,
                leaf_key,
                algorithms=["ES256"],
                options={
                    "verify_aud": False,
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                },
            )
        except Exception as exc:
            raise AppleJWSVerificationError("apple_jws_signature_invalid") from exc

        if not isinstance(decoded, Mapping):
            raise AppleJWSVerificationError("apple_jws_payload_invalid")
        return _DecodedAppleJWS(payload=dict(decoded), trust_source=trust_source)

    def _load_certificate_chain(self, x5c_chain: Sequence[Any]) -> list[Any]:
        certificates: list[Any] = []
        for raw_cert in x5c_chain:
            if not isinstance(raw_cert, str) or not raw_cert.strip():
                raise AppleJWSVerificationError("apple_jws_certificate_invalid")
            try:
                der = base64.b64decode(raw_cert)
                certificates.append(x509.load_der_x509_certificate(der))
            except Exception as exc:
                raise AppleJWSVerificationError(
                    "apple_jws_certificate_invalid"
                ) from exc
        if not certificates:
            raise AppleJWSVerificationError("apple_jws_certificate_chain_missing")
        return certificates

    def _load_trusted_roots(self) -> list[Any]:
        roots_pem = (
            self._root_certificates_pem or settings.apple_jws_root_certificates_pem
        )
        roots = []
        for pem in _pem_blocks(roots_pem):
            try:
                roots.append(x509.load_pem_x509_certificate(pem))
            except Exception as exc:
                raise AppleJWSVerificationError("apple_jws_trust_root_invalid") from exc
        if not roots:
            raise AppleJWSVerificationError("apple_jws_trust_roots_missing")
        return roots

    def _load_xcode_storekit_testing_roots(self) -> list[Any]:
        roots_pem = (
            self._xcode_storekit_testing_root_certificates_pem
            or settings.apple_xcode_storekit_testing_root_certificates_pem
        )
        roots = []
        for pem in _pem_blocks(roots_pem):
            try:
                roots.append(x509.load_pem_x509_certificate(pem))
            except Exception as exc:
                raise AppleJWSVerificationError(
                    "apple_jws_xcode_storekit_test_trust_root_invalid"
                ) from exc
        if not roots:
            raise AppleJWSVerificationError(
                "apple_jws_xcode_storekit_test_trust_roots_missing"
            )
        return roots

    def _is_xcode_storekit_testing_trust_enabled(self) -> bool:
        if self._xcode_storekit_testing_trust_enabled is not None:
            return self._xcode_storekit_testing_trust_enabled
        return settings.apple_xcode_storekit_testing_trust_enabled

    def _validate_certificate_chain(self, certificates: Sequence[Any]) -> str:
        now = (self._now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        for cert in certificates:
            if now < _cert_not_before(cert) or now > _cert_not_after(cert):
                raise AppleJWSVerificationError("apple_jws_certificate_expired")

        for child, issuer in zip(certificates, certificates[1:]):
            if child.issuer != issuer.subject:
                raise AppleJWSVerificationError("apple_jws_certificate_issuer_mismatch")
            self._verify_certificate_signature(child, issuer)

        terminal = certificates[-1]
        apple_roots = self._load_trusted_roots()
        terminal_matches_apple_root = self._terminal_trusted_by_roots(
            terminal,
            apple_roots,
            now,
        )
        if terminal_matches_apple_root:
            return APPLE_JWS_TRUST_SOURCE_APPLE_ROOT

        xcode_roots: list[Any] = []
        terminal_matches_xcode_root = False
        if self._is_xcode_storekit_testing_trust_enabled():
            xcode_roots = self._load_xcode_storekit_testing_roots()
            terminal_matches_xcode_root = self._terminal_trusted_by_roots(
                terminal,
                xcode_roots,
                now,
            )
            if terminal_matches_xcode_root:
                return APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST

        raise AppleJWSVerificationError(
            "apple_jws_certificate_untrusted",
            safe_metadata=self._certificate_trust_failure_metadata(
                certificates,
                apple_roots=apple_roots,
                xcode_roots=xcode_roots,
                terminal_matches_apple_root=terminal_matches_apple_root,
                terminal_matches_xcode_root=terminal_matches_xcode_root,
            ),
        )

    def _terminal_trusted_by_roots(
        self,
        terminal: Any,
        roots: Sequence[Any],
        now: datetime,
    ) -> bool:
        trusted = False
        for root in roots:
            if now < _cert_not_before(root) or now > _cert_not_after(root):
                continue
            if terminal.subject == root.subject:
                terminal_public = terminal.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                root_public = root.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                trusted = terminal_public == root_public
            elif terminal.issuer == root.subject:
                try:
                    self._verify_certificate_signature(terminal, root)
                    trusted = True
                except AppleJWSVerificationError:
                    trusted = False
            if trusted:
                break
        return trusted

    def _verify_certificate_signature(self, child: Any, issuer: Any) -> None:
        public_key = issuer.public_key()
        try:
            if isinstance(public_key, ec.EllipticCurvePublicKey):
                public_key.verify(
                    child.signature,
                    child.tbs_certificate_bytes,
                    ec.ECDSA(child.signature_hash_algorithm),
                )
                return
            if isinstance(public_key, rsa.RSAPublicKey):
                public_key.verify(
                    child.signature,
                    child.tbs_certificate_bytes,
                    padding.PKCS1v15(),
                    child.signature_hash_algorithm,
                )
                return
        except InvalidSignature as exc:
            raise AppleJWSVerificationError(
                "apple_jws_certificate_signature_invalid"
            ) from exc
        raise AppleJWSVerificationError("apple_jws_certificate_key_unsupported")

    def _certificate_trust_failure_metadata(
        self,
        certificates: Sequence[Any],
        *,
        apple_roots: Sequence[Any],
        xcode_roots: Sequence[Any],
        terminal_matches_apple_root: bool,
        terminal_matches_xcode_root: bool,
    ) -> dict[str, Any]:
        terminal = certificates[-1]
        return {
            "jws_certificate_chain": [
                self._certificate_metadata(
                    cert,
                    index=index,
                    is_terminal_candidate=index == len(certificates) - 1,
                )
                for index, cert in enumerate(certificates)
            ],
            "jws_trust_comparison": {
                "apple_roots_loaded_count": len(apple_roots),
                "xcode_roots_loaded_count": len(xcode_roots),
                "apple_root_fingerprints_sha256": [
                    self._certificate_sha256_fingerprint(root) for root in apple_roots
                ],
                "xcode_root_fingerprints_sha256": [
                    self._certificate_sha256_fingerprint(root) for root in xcode_roots
                ],
                "terminal_cert_sha256": self._certificate_sha256_fingerprint(terminal),
                "terminal_subject": terminal.subject.rfc4514_string(),
                "terminal_issuer": terminal.issuer.rfc4514_string(),
                "terminal_matches_apple_root": terminal_matches_apple_root,
                "terminal_matches_xcode_root": terminal_matches_xcode_root,
            },
        }

    def _certificate_metadata(
        self,
        cert: Any,
        *,
        index: int,
        is_terminal_candidate: bool,
    ) -> dict[str, Any]:
        return {
            "index": index,
            "subject": cert.subject.rfc4514_string(),
            "issuer": cert.issuer.rfc4514_string(),
            "serial_number": format(cert.serial_number, "X"),
            "not_before": _cert_not_before(cert).isoformat(),
            "not_after": _cert_not_after(cert).isoformat(),
            "sha256_fingerprint": self._certificate_sha256_fingerprint(cert),
            "spki_sha256_fingerprint": self._certificate_spki_sha256_fingerprint(cert),
            "is_self_signed": self._certificate_is_self_signed(cert),
            "is_terminal_candidate": is_terminal_candidate,
        }

    def _certificate_sha256_fingerprint(self, cert: Any) -> str:
        return cert.fingerprint(hashes.SHA256()).hex(":").upper()

    def _certificate_spki_sha256_fingerprint(self, cert: Any) -> str:
        public_key = cert.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return hashlib.sha256(public_key).digest().hex(":").upper()

    def _certificate_is_self_signed(self, cert: Any) -> bool:
        if cert.subject != cert.issuer:
            return False
        try:
            self._verify_certificate_signature(cert, cert)
        except AppleJWSVerificationError:
            return False
        return True


__all__ = [
    "APPLE_JWS_TRUST_SOURCE_APPLE_ROOT",
    "APPLE_JWS_TRUST_SOURCE_SYNTHETIC_DECODER",
    "APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST",
    "AppleJWSVerificationError",
    "AppleJWSVerifier",
    "AppleVerifiedTransactionJWS",
    "hash_signed_payload",
    "normalize_apple_environment",
]
