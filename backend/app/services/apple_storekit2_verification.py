from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Literal, Mapping
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from ..config import _PRODUCTION_ENVS, _app_env_lower, settings
from ..repositories import apple_purchase_evidence
from ..schemas.native_payments import (
    AppleIapPurchaseEvidence,
    NativeProviderEvidenceShape,
    NativePurchaseVerificationResult,
)
from ..schemas.purchase_event import (
    PurchaseEventType,
    PurchasePlatform,
    PurchaseProvider,
)
from .apple_app_store_server_api import (
    AppleAppStoreServerAPIClient,
    AppleAppStoreServerAPIClientProtocol,
    AppleAppStoreServerAPIError,
    current_app_store_server_api_config,
)
from .apple_jws_verifier import (
    APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    AppleJWSVerificationError,
    AppleJWSVerifier,
    AppleVerifiedTransactionJWS,
)
from .apple_storekit_purchase import (
    AppleStoreKitTransaction,
    AppleStoreKitVerificationError,
    AppleStoreKitVerifiedPurchase,
)
from .app_review_audit_store import get_default_audit_event_store
from .decision_intelligence import classify_apple_failure_cluster
from .product_mapping import ProductMapping, membership_interval_for_apple_product_id


AppleStoreKitProductType = Literal["membership_subscription", "course_purchase"]

APPLE_STOREKIT_RECEIPT_STATUS_OK = 0
APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT = 21006
APPLE_VERIFY_RESPONSE_FLOW_ID_HEADER = "X-Aveli-Apple-Verify-Flow-ID"
APPLE_VERIFY_RESPONSE_STAGE_HEADER = "X-Aveli-Apple-Verify-Stage"
APPLE_VERIFY_RESPONSE_DETAIL_HEADER = "X-Aveli-Apple-Verify-Detail"
APPLE_VERIFY_STAGE_VERIFY_REQUEST_RECEIVED = "VERIFY_REQUEST_RECEIVED"
APPLE_VERIFY_STAGE_VERIFY_REQUEST_VALIDATED = "VERIFY_REQUEST_VALIDATED"
APPLE_VERIFY_STAGE_APPLE_VERIFY_START = "APPLE_VERIFY_START"
APPLE_VERIFY_STAGE_APPLE_RESPONSE_RECEIVED = "APPLE_RESPONSE_RECEIVED"
APPLE_VERIFY_STAGE_VALIDATION_RESULT = "VALIDATION_RESULT"
APPLE_VERIFY_STAGE_SETTLEMENT_HANDOFF = "SETTLEMENT_HANDOFF"
APPLE_VERIFY_STAGE_VERIFY_FAILURE = "VERIFY_FAILURE"
_APPLE_VERIFY_FAILURE_STAGES = {"VERIFY_FAILURE", "FAILED"}

AppleVerifyStage = Literal[
    "VERIFY_REQUEST_RECEIVED",
    "VERIFY_REQUEST_VALIDATED",
    "APPLE_VERIFY_START",
    "VERIFY_FAILURE",
    "RECEIVED",
    "JWS_PRESENT_CHECK",
    "JWS_PARSE",
    "STOREKIT2_VERIFY_CALL",
    "APPLE_RESPONSE_RECEIVED",
    "VALIDATION_RESULT",
    "SETTLEMENT_HANDOFF",
    "FAILED",
]

APPLE_VERIFY_STAGES: frozenset[str] = frozenset(
    {
        "VERIFY_REQUEST_RECEIVED",
        "VERIFY_REQUEST_VALIDATED",
        "APPLE_VERIFY_START",
        "VERIFY_FAILURE",
        "RECEIVED",
        "JWS_PRESENT_CHECK",
        "JWS_PARSE",
        "STOREKIT2_VERIFY_CALL",
        "APPLE_RESPONSE_RECEIVED",
        "VALIDATION_RESULT",
        "SETTLEMENT_HANDOFF",
        "FAILED",
    }
)
_APPLE_VERIFY_LOGGER = logging.getLogger("app.apple_iap_verification")
_SAFE_STAGE_METADATA_KEYS = frozenset(
    {
        "environment",
        "failure_reason_class",
        "cluster_type",
        "bundle_id",
        "detail",
        "error_code",
        "error_cluster",
        "exception_type",
        "has_bundle_id",
        "has_jws",
        "has_transaction_id",
        "http_status_code",
        "product_id",
        "product_type",
        "purchase_event_type",
        "request_id",
        "settleable",
        "status_code",
        "status_class",
        "success",
        "terminal_status",
        "transaction_id",
        "verification_stage",
        "verification_source",
        "jws_certificate_chain",
        "jws_trust_comparison",
    }
)
_SAFE_CERTIFICATE_CHAIN_METADATA_KEYS = (
    "index",
    "subject",
    "issuer",
    "serial_number",
    "not_before",
    "not_after",
    "sha256_fingerprint",
    "spki_sha256_fingerprint",
    "is_self_signed",
    "is_terminal_candidate",
)
_SAFE_TRUST_COMPARISON_METADATA_KEYS = (
    "apple_roots_loaded_count",
    "xcode_roots_loaded_count",
    "apple_root_fingerprints_sha256",
    "xcode_root_fingerprints_sha256",
    "terminal_cert_sha256",
    "terminal_subject",
    "terminal_issuer",
    "terminal_matches_apple_root",
    "terminal_matches_xcode_root",
)


def emit_apple_verify_stage(
    flow_id: str | None,
    stage: AppleVerifyStage,
    metadata: Mapping[str, Any] | None = None,
) -> None:
    normalized_stage = str(stage or "").strip()
    safe_metadata = _safe_stage_metadata(metadata)
    if normalized_stage not in APPLE_VERIFY_STAGES:
        safe_metadata["observability_invalid_stage"] = normalized_stage
        normalized_stage = APPLE_VERIFY_STAGE_VERIFY_FAILURE
    _normalize_status_code_aliases(safe_metadata)
    if normalized_stage in _APPLE_VERIFY_FAILURE_STAGES and "cluster_type" not in safe_metadata:
        safe_metadata["cluster_type"] = classify_apple_failure_cluster(
            stage=normalized_stage,
            reason_class=safe_metadata.get("failure_reason_class"),
            http_status_code=_optional_int(safe_metadata.get("http_status_code")),
            environment=safe_metadata.get("environment"),
            has_jws=_optional_bool(safe_metadata.get("has_jws")),
            has_transaction_id=_optional_bool(safe_metadata.get("has_transaction_id")),
        )
    if "cluster_type" in safe_metadata and "error_cluster" not in safe_metadata:
        safe_metadata["error_cluster"] = safe_metadata["cluster_type"]
    if "detail" in safe_metadata and "error_code" not in safe_metadata:
        safe_metadata["error_code"] = safe_metadata["detail"]
    safe_metadata.setdefault("verification_stage", normalized_stage)
    event = {
        "flow_id": _observability_flow_id(flow_id),
        "source": "backend",
        "stage": normalized_stage,
        "event_type": "apple_iap_verify_stage",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **safe_metadata,
    }
    try:
        _APPLE_VERIFY_LOGGER.info("APPLE_IAP_VERIFY_STAGE", extra=event)
    except Exception:  # pragma: no cover - observability must not affect payment flow
        pass
    try:
        get_default_audit_event_store().append_event(event)
    except Exception:  # pragma: no cover - observability must not affect payment flow
        pass


def _observability_flow_id(flow_id: str | None) -> str:
    normalized = str(flow_id or "").strip()
    return normalized or str(uuid4())


def apple_verify_failure_headers(
    flow_id: str | None,
    *,
    detail: str,
    stage: str = APPLE_VERIFY_STAGE_VERIFY_FAILURE,
) -> dict[str, str]:
    headers = {
        APPLE_VERIFY_RESPONSE_FLOW_ID_HEADER: _observability_flow_id(flow_id),
        APPLE_VERIFY_RESPONSE_STAGE_HEADER: str(stage or "").strip()
        or APPLE_VERIFY_STAGE_VERIFY_FAILURE,
    }
    normalized_detail = str(detail or "").strip()
    if normalized_detail:
        headers[APPLE_VERIFY_RESPONSE_DETAIL_HEADER] = normalized_detail[:160]
    return headers


def _normalize_status_code_aliases(metadata: dict[str, Any]) -> None:
    if "http_status_code" not in metadata and "status_code" in metadata:
        metadata["http_status_code"] = metadata["status_code"]
    if "status_code" not in metadata and "http_status_code" in metadata:
        metadata["status_code"] = metadata["http_status_code"]


def _safe_stage_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    safe: dict[str, Any] = {}
    for key, value in metadata.items():
        normalized_key = str(key or "").strip()
        if normalized_key not in _SAFE_STAGE_METADATA_KEYS:
            continue
        if normalized_key == "jws_certificate_chain":
            safe[normalized_key] = _safe_certificate_chain_metadata(value)
            continue
        if normalized_key == "jws_trust_comparison":
            safe[normalized_key] = _safe_trust_comparison_metadata(value)
            continue
        if isinstance(value, bool) or value is None:
            safe[normalized_key] = value
        elif isinstance(value, int):
            safe[normalized_key] = value
        else:
            safe[normalized_key] = str(value)[:160]
    return safe


def _safe_certificate_chain_metadata(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    safe_chain: list[dict[str, Any]] = []
    for raw_cert in list(value)[:8]:
        if not isinstance(raw_cert, Mapping):
            continue
        safe_cert = {
            key: _safe_stage_structured_value(raw_cert[key])
            for key in _SAFE_CERTIFICATE_CHAIN_METADATA_KEYS
            if key in raw_cert
        }
        if safe_cert:
            safe_chain.append(safe_cert)
    return safe_chain


def _safe_trust_comparison_metadata(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    return {
        key: _safe_stage_structured_value(value[key])
        for key in _SAFE_TRUST_COMPARISON_METADATA_KEYS
        if key in value
    }


def _safe_stage_structured_value(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, (list, tuple)):
        return [_safe_stage_structured_value(item) for item in list(value)[:16]]
    return str(value)[:240]


def _optional_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None


def _failure_reason_class(detail: str | None, status_code: int | None = None) -> str:
    normalized = str(detail or "").strip()
    if normalized == "apple_signed_transaction_jws_required":
        return "jws_missing"
    if normalized == "native_product_mapping_missing":
        return "mapping_missing"
    if normalized in {
        "native_provider_disabled",
        "apple_jws_verification_disabled",
    }:
        return "provider_disabled"
    if normalized.startswith("apple_jws_"):
        return "jws_parse_failed"
    if normalized.startswith("apple_app_store_"):
        return "apple_response_failed"
    if normalized.startswith("apple_transaction_") or normalized.startswith(
        "apple_original_transaction_"
    ):
        return "transaction_mismatch"
    if normalized.startswith("apple_app_account_") or normalized.startswith(
        "apple_user_binding_"
    ):
        return "account_binding_mismatch"
    if status_code == 503:
        return "configuration_missing"
    if status_code == 422:
        return "verification_failed"
    if status_code == 409:
        return "validation_rejected"
    return "verification_failed"


def _stage_metadata(
    evidence: AppleIapPurchaseEvidence,
    *,
    verified_jws: AppleVerifiedTransactionJWS | None = None,
    product_type: AppleStoreKitProductType | None = None,
    verification_source: str | None = None,
    request_id: str | None = None,
    success: bool | None = None,
    status_class: str | None = None,
    terminal_status: str | None = None,
    settleable: bool | None = None,
) -> dict[str, Any]:
    product_id = str(evidence.product_id or "").strip() or None
    transaction_id = str(evidence.transaction_id or "").strip() or None
    environment = None
    bundle_id = None
    has_bundle_id = False
    if verified_jws is not None:
        product_id = product_id or str(verified_jws.product_id or "").strip() or None
        transaction_id = (
            transaction_id or str(verified_jws.transaction_id or "").strip() or None
        )
        environment = str(verified_jws.provider_environment or "").strip() or None
        bundle_id = str(verified_jws.bundle_id or "").strip() or None
        has_bundle_id = bool(bundle_id)

    return {
        "bundle_id": bundle_id,
        "environment": environment,
        "has_bundle_id": has_bundle_id,
        "has_jws": bool(str(evidence.signed_transaction_jws or "").strip()),
        "has_transaction_id": bool(transaction_id),
        "product_id": product_id,
        "product_type": product_type,
        "purchase_event_type": getattr(
            evidence.event_type, "value", evidence.event_type
        ),
        "request_id": request_id,
        "settleable": settleable,
        "status_class": status_class,
        "success": success,
        "terminal_status": terminal_status,
        "transaction_id": transaction_id,
        "verification_source": verification_source,
    }


async def verify_apple_storekit2_purchase(
    evidence: AppleIapPurchaseEvidence,
    *,
    user_id: str,
    mapping: ProductMapping,
    product_type: AppleStoreKitProductType,
    verifier: AppleJWSVerifier | None = None,
    app_store_server_api_client: AppleAppStoreServerAPIClientProtocol | None = None,
    verified_jws: AppleVerifiedTransactionJWS | None = None,
    flow_id: str | None = None,
    request_id: str | None = None,
) -> AppleStoreKitVerifiedPurchase:
    normalized_flow_id = _observability_flow_id(flow_id)
    active_verified_jws = verified_jws
    try:
        signed_jws = str(evidence.signed_transaction_jws or "").strip()
        if not signed_jws:
            raise _error(
                "invalid",
                "apple_signed_transaction_jws_required",
                422,
            )

        active_verifier = verifier or AppleJWSVerifier()
        emit_apple_verify_stage(
            normalized_flow_id,
            APPLE_VERIFY_STAGE_APPLE_VERIFY_START,
            _stage_metadata(
                evidence,
                verified_jws=active_verified_jws,
                product_type=product_type,
                request_id=request_id,
                status_class="started",
            ),
        )
        if active_verified_jws is None:
            active_verified_jws = verify_apple_storekit2_transaction_jws(
                signed_jws,
                verifier=active_verifier,
            )

        shape = _evidence_shape_from_verified_jws(
            evidence,
            verified_jws=active_verified_jws,
            user_id=user_id,
            mapping=mapping,
        )

        _assert_jws_matches_request(
            active_verified_jws,
            evidence,
            user_id=user_id,
            shape=shape,
        )
        _assert_mapping_matches_verified_jws(
            active_verified_jws,
            mapping=mapping,
            product_type=product_type,
            shape=shape,
        )

        authoritative_jws = active_verified_jws
        verification_source = "storekit2_signed_transaction_jws"
        if (
            active_verified_jws.trust_source
            == APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST
        ):
            _assert_xcode_storekit_testing_settlement_allowed(
                active_verified_jws,
                evidence_shape=shape,
            )
        elif settings.apple_app_store_server_api_enabled:
            authoritative_jws = await _corroborate_with_app_store_server_api(
                active_verified_jws,
                verifier=active_verifier,
                api_client=app_store_server_api_client,
                evidence_shape=shape,
            )
            verification_source = "app_store_server_api"

        emit_apple_verify_stage(
            normalized_flow_id,
            APPLE_VERIFY_STAGE_APPLE_RESPONSE_RECEIVED,
            _stage_metadata(
                evidence,
                verified_jws=authoritative_jws,
                product_type=product_type,
                verification_source=verification_source,
                request_id=request_id,
                status_class="success",
            ),
        )

        try:
            await apple_purchase_evidence.store_verified_transaction(
                authoritative_jws,
                product_key=mapping.product_key,
                user_id=user_id,
                verification_source=verification_source,
            )
        except apple_purchase_evidence.ApplePurchaseEvidenceCollisionError as exc:
            raise _error(
                "invalid",
                "apple_verified_transaction_fingerprint_mismatch",
                409,
                evidence_shape=shape,
            ) from exc

        if (
            evidence.event_type
            in {
                PurchaseEventType.cancellation,
                PurchaseEventType.refund,
                PurchaseEventType.revoke,
            }
            or authoritative_jws.revocation_date is not None
        ):
            raise _error(
                "revoked",
                "apple_transaction_revoked",
                409,
                evidence_shape=shape,
            )

        transaction = AppleStoreKitTransaction(
            product_id=authoritative_jws.product_id,
            transaction_id=authoritative_jws.transaction_id,
            original_transaction_id=authoritative_jws.original_transaction_id,
            purchase_date=authoritative_jws.purchase_date or datetime.now(timezone.utc),
            expires_at=authoritative_jws.expires_at,
            cancellation_date=authoritative_jws.revocation_date,
        )
        if product_type == "course_purchase":
            result = AppleStoreKitVerifiedPurchase(
                evidence_shape=shape.model_copy(update={"settleable": True}),
                transaction=transaction,
                environment=authoritative_jws.provider_environment,
                bundle_id=authoritative_jws.bundle_id,
                receipt_status=APPLE_STOREKIT_RECEIPT_STATUS_OK,
            )
            emit_apple_verify_stage(
                normalized_flow_id,
                APPLE_VERIFY_STAGE_VALIDATION_RESULT,
                _stage_metadata(
                    evidence,
                    verified_jws=authoritative_jws,
                    product_type=product_type,
                    verification_source=verification_source,
                    request_id=request_id,
                    success=True,
                    status_class="success",
                    settleable=result.evidence_shape.settleable,
                ),
            )
            return result

        now = datetime.now(timezone.utc)
        if authoritative_jws.expires_at is None or authoritative_jws.expires_at <= now:
            result = AppleStoreKitVerifiedPurchase(
                evidence_shape=shape,
                transaction=transaction,
                environment=authoritative_jws.provider_environment,
                bundle_id=authoritative_jws.bundle_id,
                receipt_status=APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT,
                active=False,
                terminal_status="expired",
            )
            emit_apple_verify_stage(
                normalized_flow_id,
                APPLE_VERIFY_STAGE_VALIDATION_RESULT,
                _stage_metadata(
                    evidence,
                    verified_jws=authoritative_jws,
                    product_type=product_type,
                    verification_source=verification_source,
                    request_id=request_id,
                    success=True,
                    status_class="success",
                    terminal_status=result.terminal_status,
                    settleable=result.evidence_shape.settleable,
                ),
            )
            return result

        result = AppleStoreKitVerifiedPurchase(
            evidence_shape=shape.model_copy(update={"settleable": True}),
            transaction=transaction,
            environment=authoritative_jws.provider_environment,
            bundle_id=authoritative_jws.bundle_id,
            receipt_status=APPLE_STOREKIT_RECEIPT_STATUS_OK,
        )
        emit_apple_verify_stage(
            normalized_flow_id,
            APPLE_VERIFY_STAGE_VALIDATION_RESULT,
            _stage_metadata(
                evidence,
                verified_jws=authoritative_jws,
                product_type=product_type,
                verification_source=verification_source,
                request_id=request_id,
                success=True,
                status_class="success",
                settleable=result.evidence_shape.settleable,
            ),
        )
        return result
    except AppleStoreKitVerificationError as exc:
        emit_apple_verify_stage(
            normalized_flow_id,
            APPLE_VERIFY_STAGE_VERIFY_FAILURE,
            {
                **_stage_metadata(
                    evidence,
                    verified_jws=active_verified_jws,
                    product_type=product_type,
                    request_id=request_id,
                    status_class="failure",
                    success=False,
                ),
                "detail": exc.detail,
                "error_code": exc.detail,
                "failure_reason_class": _failure_reason_class(
                    exc.detail,
                    exc.status_code,
                ),
                "http_status_code": exc.status_code,
                "exception_type": type(exc).__name__,
                **dict(getattr(exc, "safe_metadata", {}) or {}),
            },
        )
        raise


def verify_apple_storekit2_transaction_jws(
    signed_jws: str,
    *,
    verifier: AppleJWSVerifier | None = None,
) -> AppleVerifiedTransactionJWS:
    active_verifier = verifier or AppleJWSVerifier()
    try:
        return active_verifier.verify_signed_transaction(
            signed_jws,
            expected_bundle_id=settings.apple_iap_bundle_id,
            expected_environment=settings.apple_iap_environment,
        )
    except AppleJWSVerificationError as exc:
        detail = str(exc)
        raise _error(
            _status_for_jws_error(detail),
            detail,
            _status_code_for_jws_error(detail),
            safe_metadata=getattr(exc, "safe_metadata", None),
        ) from exc


def _evidence_shape_from_verified_jws(
    evidence: AppleIapPurchaseEvidence,
    *,
    verified_jws: AppleVerifiedTransactionJWS,
    user_id: str,
    mapping: ProductMapping,
) -> NativeProviderEvidenceShape:
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("user_id is required")
    UUID(normalized_user_id)

    return NativeProviderEvidenceShape(
        provider=PurchaseProvider.apple_iap,
        platform=PurchasePlatform.ios,
        product_id=verified_jws.product_id,
        product_key=mapping.product_key,
        provider_event_id=verified_jws.transaction_id,
        provider_transaction_id=verified_jws.transaction_id,
        provider_original_transaction_id=verified_jws.original_transaction_id,
        event_type=evidence.event_type,
        raw_payload_reference=_verified_raw_payload_reference(verified_jws),
        settleable=False,
    )


def _assert_mapping_matches_verified_jws(
    verified_jws: AppleVerifiedTransactionJWS,
    *,
    mapping: ProductMapping,
    product_type: AppleStoreKitProductType,
    shape: NativeProviderEvidenceShape,
) -> None:
    if mapping.apple_product_id != verified_jws.product_id:
        raise _error(
            "mapping_missing",
            "native_product_mapping_missing",
            409,
            evidence_shape=shape,
        )
    if product_type == "membership_subscription":
        if membership_interval_for_apple_product_id(verified_jws.product_id) is None:
            raise _error(
                "mapping_missing",
                "native_product_mapping_missing",
                409,
                evidence_shape=shape,
            )
        if not str(mapping.product_key or "").startswith("membership:"):
            raise _error(
                "mapping_missing",
                "native_product_mapping_missing",
                409,
                evidence_shape=shape,
            )
    elif product_type == "course_purchase":
        if not _is_course_purchase_product_key(mapping.product_key):
            raise _error(
                "mapping_missing",
                "native_product_mapping_missing",
                409,
                evidence_shape=shape,
            )
    else:  # pragma: no cover - Literal type guard.
        raise _error(
            "mapping_missing",
            "native_product_mapping_missing",
            409,
            evidence_shape=shape,
        )


def _verified_raw_payload_reference(verified_jws: AppleVerifiedTransactionJWS) -> str:
    return f"storekit:{verified_jws.transaction_id}"


def _request_transaction_id(verified_jws: AppleVerifiedTransactionJWS) -> str:
    return verified_jws.raw_transaction_id or verified_jws.transaction_id


def _request_original_transaction_id(
    verified_jws: AppleVerifiedTransactionJWS,
) -> str | None:
    return (
        verified_jws.raw_original_transaction_id or verified_jws.original_transaction_id
    )


def _accepted_raw_payload_references(
    verified_jws: AppleVerifiedTransactionJWS,
) -> set[str]:
    references = {_verified_raw_payload_reference(verified_jws)}
    if verified_jws.raw_transaction_id:
        references.add(f"storekit:{verified_jws.raw_transaction_id}")
    return references


def _assert_xcode_storekit_testing_settlement_allowed(
    verified_jws: AppleVerifiedTransactionJWS,
    *,
    evidence_shape: NativeProviderEvidenceShape,
) -> None:
    if _app_env_lower() in _PRODUCTION_ENVS:
        raise _error(
            "configuration_missing",
            "apple_xcode_storekit_test_settlement_not_allowed_in_production",
            503,
            evidence_shape=evidence_shape,
        )
    if (
        not settings.apple_xcode_storekit_testing_trust_enabled
        or not str(
            settings.apple_xcode_storekit_testing_root_certificates_pem or ""
        ).strip()
    ):
        raise _error(
            "configuration_missing",
            "apple_xcode_storekit_test_settlement_disabled",
            503,
            evidence_shape=evidence_shape,
        )

    raw_environment = str(
        verified_jws.decoded_transaction.get("environment") or ""
    ).strip()
    if raw_environment.lower() != "xcode":
        raise _error(
            "invalid",
            "apple_xcode_storekit_test_environment_required",
            409,
            evidence_shape=evidence_shape,
        )


def _assert_jws_matches_request(
    verified: AppleVerifiedTransactionJWS,
    evidence: AppleIapPurchaseEvidence,
    *,
    user_id: str,
    shape: NativeProviderEvidenceShape,
) -> None:
    expected_binding = _native_user_binding_token(user_id)
    if (
        evidence.transaction_id is not None
        and _request_transaction_id(verified) != evidence.transaction_id
    ):
        raise _error(
            "invalid", "apple_transaction_id_mismatch", 409, evidence_shape=shape
        )
    if (
        evidence.original_transaction_id is not None
        and _request_original_transaction_id(verified)
        != evidence.original_transaction_id
    ):
        raise _error(
            "invalid",
            "apple_original_transaction_id_mismatch",
            409,
            evidence_shape=shape,
        )
    if evidence.product_id is not None and verified.product_id != evidence.product_id:
        raise _error("invalid", "apple_product_mismatch", 409, evidence_shape=shape)
    if (
        evidence.raw_payload_reference is not None
        and evidence.raw_payload_reference
        not in _accepted_raw_payload_references(verified)
    ):
        raise _error(
            "invalid",
            "apple_raw_payload_reference_mismatch",
            409,
            evidence_shape=shape,
        )
    if verified.app_account_token is None:
        raise _error(
            "invalid",
            "apple_app_account_token_missing",
            409,
            evidence_shape=shape,
        )
    if verified.app_account_token != expected_binding:
        raise _error(
            "invalid",
            "apple_app_account_token_mismatch",
            409,
            evidence_shape=shape,
        )
    if evidence.app_account_token is not None:
        if evidence.app_account_token != expected_binding:
            raise _error(
                "invalid", "apple_user_binding_mismatch", 409, evidence_shape=shape
            )
        if verified.app_account_token != evidence.app_account_token:
            raise _error(
                "invalid",
                "apple_app_account_token_mismatch",
                409,
                evidence_shape=shape,
            )
    if verified.ownership_type is not None:
        normalized = str(verified.ownership_type or "").strip().upper()
        if normalized != "PURCHASED":
            raise _error(
                "invalid",
                "apple_in_app_ownership_type_unsupported",
                409,
                evidence_shape=shape,
            )


async def _corroborate_with_app_store_server_api(
    verified_client_jws: AppleVerifiedTransactionJWS,
    *,
    verifier: AppleJWSVerifier,
    api_client: AppleAppStoreServerAPIClientProtocol | None,
    evidence_shape: NativeProviderEvidenceShape,
) -> AppleVerifiedTransactionJWS:
    try:
        api_config = current_app_store_server_api_config()
        active_client = api_client or AppleAppStoreServerAPIClient(api_config)
        transaction_info = await active_client.get_transaction_info(
            verified_client_jws.transaction_id
        )
    except AppleAppStoreServerAPIError as exc:
        raise _error(
            _status_for_app_store_server_api_error(exc.detail),
            exc.detail,
            exc.status_code,
            evidence_shape=evidence_shape,
        ) from exc

    try:
        verified_api_jws = verifier.verify_signed_transaction(
            transaction_info.signed_transaction_info,
            expected_bundle_id=api_config.bundle_id,
            expected_environment=api_config.environment,
        )
    except AppleJWSVerificationError as exc:
        detail = str(exc)
        if detail == "apple_jws_environment_mismatch":
            raise _error(
                "invalid",
                "apple_app_store_environment_mismatch",
                409,
                evidence_shape=evidence_shape,
            ) from exc
        raise _error(
            _status_for_jws_error(detail),
            detail,
            _status_code_for_jws_error(detail),
            evidence_shape=evidence_shape,
            safe_metadata=getattr(exc, "safe_metadata", None),
        ) from exc

    _assert_app_store_server_transaction_matches_client(
        verified_api_jws,
        verified_client_jws,
        evidence_shape=evidence_shape,
    )
    return verified_api_jws


def _assert_app_store_server_transaction_matches_client(
    verified_api_jws: AppleVerifiedTransactionJWS,
    verified_client_jws: AppleVerifiedTransactionJWS,
    *,
    evidence_shape: NativeProviderEvidenceShape,
) -> None:
    if (
        verified_api_jws.provider_environment
        != verified_client_jws.provider_environment
    ):
        raise _error(
            "invalid",
            "apple_app_store_environment_mismatch",
            409,
            evidence_shape=evidence_shape,
        )

    comparisons = (
        (verified_api_jws.bundle_id, verified_client_jws.bundle_id),
        (verified_api_jws.transaction_id, verified_client_jws.transaction_id),
        (
            verified_api_jws.original_transaction_id,
            verified_client_jws.original_transaction_id,
        ),
        (verified_api_jws.product_id, verified_client_jws.product_id),
        (verified_api_jws.app_account_token, verified_client_jws.app_account_token),
        (verified_api_jws.ownership_type, verified_client_jws.ownership_type),
        (verified_api_jws.purchase_date, verified_client_jws.purchase_date),
        (verified_api_jws.expires_at, verified_client_jws.expires_at),
        (verified_api_jws.revocation_date, verified_client_jws.revocation_date),
        (verified_api_jws.revocation_reason, verified_client_jws.revocation_reason),
    )
    if any(left != right for left, right in comparisons):
        raise _error(
            "invalid",
            "apple_app_store_transaction_mismatch",
            409,
            evidence_shape=evidence_shape,
        )


def _native_user_binding_token(user_id: str) -> str:
    normalized_user_id = str(user_id or "").strip()
    return str(
        uuid5(
            NAMESPACE_URL,
            f"aveli:native-purchase-binding:{normalized_user_id}",
        )
    )


def _is_course_purchase_product_key(product_key: str) -> bool:
    parts = str(product_key or "").split(":")
    return len(parts) == 3 and parts[0] == "course" and parts[2] == "purchase"


def _status_for_jws_error(detail: str) -> str:
    if detail in {
        "apple_jws_bundle_id_required",
        "apple_jws_trust_roots_missing",
        "apple_jws_trust_root_invalid",
        "apple_jws_xcode_storekit_test_trust_roots_missing",
        "apple_jws_xcode_storekit_test_trust_root_invalid",
    }:
        return "configuration_missing"
    return "verification_failed"


def _status_code_for_jws_error(detail: str) -> int:
    if _status_for_jws_error(detail) == "configuration_missing":
        return 503
    return 422


def _status_for_app_store_server_api_error(detail: str) -> str:
    if detail == "apple_app_store_server_api_configuration_missing":
        return "configuration_missing"
    if detail in {
        "apple_app_store_environment_mismatch",
        "apple_app_store_transaction_not_found",
        "apple_app_store_transaction_mismatch",
    }:
        return "invalid"
    return "verification_failed"


def _error(
    result_status: str,
    detail: str,
    status_code: int,
    *,
    evidence_shape: NativeProviderEvidenceShape | None = None,
    safe_metadata: Mapping[str, Any] | None = None,
) -> AppleStoreKitVerificationError:
    return AppleStoreKitVerificationError(
        detail=detail,
        status_code=status_code,
        result=NativePurchaseVerificationResult(
            provider=PurchaseProvider.apple_iap,
            status=result_status,  # type: ignore[arg-type]
            detail=detail,
            settleable=False,
            evidence_shape=evidence_shape,
        ),
        safe_metadata=dict(safe_metadata or {}),
    )


__all__ = [
    "APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT",
    "APPLE_STOREKIT_RECEIPT_STATUS_OK",
    "APPLE_VERIFY_STAGES",
    "AppleStoreKitProductType",
    "emit_apple_verify_stage",
    "verify_apple_storekit2_purchase",
    "verify_apple_storekit2_transaction_jws",
]
