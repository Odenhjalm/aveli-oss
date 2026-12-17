from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, Mapping
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser
from ..beta_route_dependencies import (
    enforce_beta_route_policy,
    has_beta_route_signal,
)
from ..config import settings
from ..repositories import courses as courses_repo
from ..schemas.native_payments import (
    AppleIapPurchaseEvidence,
    GooglePlayBillingPurchaseEvidence,
    NativePurchasePlatform,
    NativePurchasePrepareRequest,
    NativePurchasePrepareResponse,
    NativePurchaseVerificationResult,
)
from ..services.google_play_billing_adapter import (
    GooglePlayBillingAdapter,
    NativePaymentAdapterError as GooglePlayBillingAdapterError,
)
from ..services import checkout_service, product_catalog, product_mapping
from ..services.apple_course_settlement import (
    AppleCourseSettlementError,
    settle_verified_apple_course_purchase,
)
from ..services.apple_membership_settlement import (
    AppleMembershipSettlementError,
    settle_verified_apple_membership_purchase,
)
from ..services.apple_storekit2_verification import (
    APPLE_VERIFY_STAGE_APPLE_VERIFY_START,
    APPLE_VERIFY_STAGE_SETTLEMENT_HANDOFF,
    APPLE_VERIFY_STAGE_VERIFY_FAILURE,
    APPLE_VERIFY_STAGE_VERIFY_REQUEST_RECEIVED,
    APPLE_VERIFY_STAGE_VERIFY_REQUEST_VALIDATED,
    AppleStoreKitProductType,
    apple_verify_failure_headers,
    emit_apple_verify_stage,
    verify_apple_storekit2_purchase,
    verify_apple_storekit2_transaction_jws,
)
from ..services.apple_storekit_purchase import AppleStoreKitVerificationError
from ..services.product_catalog import CatalogProviderMapping, ProductCatalogError
from ..services.product_mapping import ProductMapping, ProductMappingError


router = APIRouter(prefix="/api/native-payments", tags=["native-payments"])


@dataclass(frozen=True)
class AppleProductResolution:
    mapping: ProductMapping
    product_type: AppleStoreKitProductType
    catalog_mapping: CatalogProviderMapping | None = None


async def require_native_payment_beta_route(
    request: Request,
    current: CurrentUser,
) -> None:
    if not has_beta_route_signal(request):
        return
    enforce_beta_route_policy(request, current_user=current)


NativePaymentBetaRoute = Annotated[
    None,
    Depends(require_native_payment_beta_route),
]


@router.post(
    "/prepare",
    response_model=NativePurchasePrepareResponse,
    response_model_exclude_none=True,
)
async def prepare_native_purchase(
    payload: NativePurchasePrepareRequest,
    current: CurrentUser,
    _beta_policy: NativePaymentBetaRoute,
) -> NativePurchasePrepareResponse:
    del _beta_policy
    user_id = _current_user_id(current)
    _require_native_platform_enabled(payload.platform)

    mapping = await _resolve_prepare_product_mapping(payload, user_id=user_id)
    provider_product_id = _provider_product_id_for_platform(
        mapping,
        payload.platform,
    )
    if provider_product_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_mapping_missing",
        )

    binding_token = _native_user_binding_token(user_id)
    if payload.platform == "ios":
        return NativePurchasePrepareResponse(
            product_key=mapping.product_key,
            provider_product_id=provider_product_id,
            app_account_token=binding_token,
        )
    return NativePurchasePrepareResponse(
        product_key=mapping.product_key,
        provider_product_id=provider_product_id,
        obfuscated_external_account_id=binding_token,
    )


@router.post(
    "/apple/verify",
    response_model=NativePurchaseVerificationResult,
    response_model_exclude_none=True,
)
async def verify_apple_iap_purchase(
    payload: AppleIapPurchaseEvidence,
    request: Request,
    current: CurrentUser,
    _beta_policy: NativePaymentBetaRoute,
) -> NativePurchaseVerificationResult:
    del _beta_policy
    flow_id = _apple_verify_flow_id(payload)
    request_id = _apple_verify_request_id(request)
    emit_apple_verify_stage(
        flow_id,
        APPLE_VERIFY_STAGE_VERIFY_REQUEST_RECEIVED,
        _apple_verify_metadata(
            payload,
            request_id=request_id,
            status_class="received",
        ),
    )
    if not settings.apple_iap_enabled:
        _raise_apple_verify_http_exception(
            flow_id,
            payload,
            request_id=request_id,
            http_status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="native_provider_disabled",
        )
    if not settings.apple_jws_verification_enabled:
        _raise_apple_verify_http_exception(
            flow_id,
            payload,
            request_id=request_id,
            http_status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="apple_jws_verification_disabled",
        )
    if not str(payload.signed_transaction_jws or "").strip():
        _raise_apple_verify_http_exception(
            flow_id,
            payload,
            request_id=request_id,
            http_status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="apple_signed_transaction_jws_required",
        )

    user_id = _current_user_id(current)
    emit_apple_verify_stage(
        flow_id,
        APPLE_VERIFY_STAGE_VERIFY_REQUEST_VALIDATED,
        _apple_verify_metadata(
            payload,
            request_id=request_id,
            status_class="success",
            success=True,
        ),
    )
    try:
        emit_apple_verify_stage(
            flow_id,
            APPLE_VERIFY_STAGE_APPLE_VERIFY_START,
            _apple_verify_metadata(
                payload,
                request_id=request_id,
                status_class="started",
            ),
        )
        verified_jws = verify_apple_storekit2_transaction_jws(
            str(payload.signed_transaction_jws or "")
        )
    except AppleStoreKitVerificationError as exc:
        emit_apple_verify_stage(
            flow_id,
            APPLE_VERIFY_STAGE_VERIFY_FAILURE,
            {
                **_apple_verify_metadata(
                    payload,
                    verified_jws=None,
                    request_id=request_id,
                    error_detail=exc.detail,
                    failure_reason_class=_apple_verify_failure_reason_class(
                        exc.detail,
                        exc.status_code,
                    ),
                    http_status_code=exc.status_code,
                    exception_type=type(exc).__name__,
                    status_class="failure",
                    success=False,
                ),
                **dict(getattr(exc, "safe_metadata", {}) or {}),
            },
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=apple_verify_failure_headers(flow_id, detail=exc.detail),
        ) from exc

    resolution = await _resolve_apple_product_mapping(verified_jws.product_id)
    if resolution is None:
        _raise_apple_verify_http_exception(
            flow_id,
            payload,
            verified_jws=verified_jws,
            request_id=request_id,
            http_status=status.HTTP_409_CONFLICT,
            detail="native_product_mapping_missing",
        )

    try:
        emit_apple_verify_stage(
            flow_id,
            APPLE_VERIFY_STAGE_APPLE_VERIFY_START,
            _apple_verify_metadata(
                payload,
                verified_jws=verified_jws,
                product_type=resolution.product_type,
                request_id=request_id,
                status_class="started",
            ),
        )
        verified = await _verify_apple_purchase_evidence(
            payload,
            user_id=user_id,
            resolution=resolution,
            verified_jws=verified_jws,
            flow_id=flow_id,
            request_id=request_id,
        )
    except AppleStoreKitVerificationError as exc:
        emit_apple_verify_stage(
            flow_id,
            APPLE_VERIFY_STAGE_VERIFY_FAILURE,
            {
                **_apple_verify_metadata(
                    payload,
                    verified_jws=verified_jws,
                    product_type=resolution.product_type,
                    request_id=request_id,
                    error_detail=exc.detail,
                    failure_reason_class=_apple_verify_failure_reason_class(
                        exc.detail,
                        exc.status_code,
                    ),
                    http_status_code=exc.status_code,
                    exception_type=type(exc).__name__,
                    status_class="failure",
                    success=False,
                ),
                **dict(getattr(exc, "safe_metadata", {}) or {}),
            },
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=apple_verify_failure_headers(flow_id, detail=exc.detail),
        ) from exc
    settlement_payload = _apple_evidence_for_settlement(
        payload,
        verified=verified,
        verified_jws=verified_jws,
    )
    emit_apple_verify_stage(
        flow_id,
        APPLE_VERIFY_STAGE_SETTLEMENT_HANDOFF,
        _apple_verify_metadata(
            settlement_payload,
            verified_jws=verified_jws,
            product_type=resolution.product_type,
            request_id=request_id,
            status_class="success",
            success=True,
            settleable=verified.evidence_shape.settleable,
        ),
    )
    if resolution.product_type == "course_purchase":
        try:
            course_settlement = await settle_verified_apple_course_purchase(
                verified=verified,
                evidence=settlement_payload,
                user_id=user_id,
                mapping=resolution.mapping,
            )
        except AppleCourseSettlementError as exc:
            emit_apple_verify_stage(
                flow_id,
                APPLE_VERIFY_STAGE_VERIFY_FAILURE,
                _apple_verify_metadata(
                    settlement_payload,
                    verified_jws=verified_jws,
                    product_type=resolution.product_type,
                    request_id=request_id,
                    error_detail=exc.detail,
                    failure_reason_class="settlement_failed",
                    http_status_code=exc.status_code,
                    exception_type=type(exc).__name__,
                    status_class="failure",
                    success=False,
                    settleable=verified.evidence_shape.settleable,
                ),
            )
            raise HTTPException(
                status_code=exc.status_code,
                detail=exc.detail,
                headers=apple_verify_failure_headers(flow_id, detail=exc.detail),
            ) from exc
        return NativePurchaseVerificationResult(
            provider=verified.evidence_shape.provider,
            status=course_settlement.status,
            detail=_apple_course_settlement_detail(
                course_settlement.status,
                course_settlement.replayed,
            ),
            settleable=False,
            evidence_shape=verified.evidence_shape,
            order_id=course_settlement.order_id,
            payment_id=course_settlement.payment_id,
            course_id=course_settlement.course_id,
            enrollment_id=course_settlement.enrollment_id,
        )

    try:
        settlement = await settle_verified_apple_membership_purchase(
            verified=verified,
            evidence=settlement_payload,
            user_id=user_id,
            mapping=resolution.mapping,
        )
    except AppleMembershipSettlementError as exc:
        emit_apple_verify_stage(
            flow_id,
            APPLE_VERIFY_STAGE_VERIFY_FAILURE,
            _apple_verify_metadata(
                settlement_payload,
                verified_jws=verified_jws,
                product_type=resolution.product_type,
                request_id=request_id,
                error_detail=exc.detail,
                failure_reason_class="settlement_failed",
                http_status_code=exc.status_code,
                exception_type=type(exc).__name__,
                status_class="failure",
                success=False,
                settleable=verified.evidence_shape.settleable,
            ),
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=apple_verify_failure_headers(flow_id, detail=exc.detail),
        ) from exc
    return NativePurchaseVerificationResult(
        provider=verified.evidence_shape.provider,
        status=settlement.status,
        detail=_apple_settlement_detail(settlement.status, settlement.replayed),
        settleable=False,
        evidence_shape=verified.evidence_shape,
        membership_active=settlement.membership_active,
        membership_id=settlement.membership_id,
        order_id=settlement.order_id,
        payment_id=settlement.payment_id,
        intro_enrollment_count=settlement.intro_enrollment_count,
    )


async def _verify_apple_purchase_evidence(
    payload: AppleIapPurchaseEvidence,
    *,
    user_id: str,
    resolution: AppleProductResolution,
    verified_jws: Any,
    flow_id: str,
    request_id: str | None,
):
    return await verify_apple_storekit2_purchase(
        payload,
        user_id=user_id,
        mapping=resolution.mapping,
        product_type=resolution.product_type,
        verified_jws=verified_jws,
        flow_id=flow_id,
        request_id=request_id,
    )


def _apple_verify_flow_id(payload: AppleIapPurchaseEvidence) -> str:
    return str(payload.flow_id or uuid4())


def _apple_verify_request_id(request: Request) -> str | None:
    state_request_id = getattr(request.state, "request_id", None)
    normalized = str(state_request_id or "").strip()
    if normalized:
        return normalized[:128]
    header_request_id = str(request.headers.get("x-request-id") or "").strip()
    return header_request_id[:128] or None


def _apple_verify_metadata(
    payload: AppleIapPurchaseEvidence,
    *,
    verified_jws: Any | None = None,
    product_type: AppleStoreKitProductType | None = None,
    request_id: str | None = None,
    error_detail: str | None = None,
    failure_reason_class: str | None = None,
    http_status_code: int | None = None,
    exception_type: str | None = None,
    status_class: str | None = None,
    success: bool | None = None,
    settleable: bool | None = None,
) -> dict[str, object | None]:
    product_id = str(payload.product_id or "").strip() or None
    transaction_id = str(payload.transaction_id or "").strip() or None
    environment = None
    bundle_id = None
    has_bundle_id = False
    if verified_jws is not None:
        product_id = (
            product_id
            or str(getattr(verified_jws, "product_id", "") or "").strip()
            or None
        )
        transaction_id = (
            transaction_id
            or str(getattr(verified_jws, "transaction_id", "") or "").strip()
            or None
        )
        environment = (
            str(getattr(verified_jws, "provider_environment", "") or "").strip() or None
        )
        bundle_id = str(getattr(verified_jws, "bundle_id", "") or "").strip() or None
        has_bundle_id = bool(bundle_id)
    return {
        "bundle_id": bundle_id,
        "detail": error_detail,
        "environment": environment,
        "error_code": error_detail,
        "exception_type": exception_type,
        "failure_reason_class": failure_reason_class,
        "has_bundle_id": has_bundle_id,
        "has_jws": bool(str(payload.signed_transaction_jws or "").strip()),
        "has_transaction_id": bool(transaction_id),
        "http_status_code": http_status_code,
        "product_id": product_id,
        "product_type": product_type,
        "purchase_event_type": getattr(payload.event_type, "value", payload.event_type),
        "request_id": request_id,
        "settleable": settleable,
        "status_code": http_status_code,
        "status_class": status_class,
        "success": success,
        "transaction_id": transaction_id,
    }


def _raise_apple_verify_http_exception(
    flow_id: str,
    payload: AppleIapPurchaseEvidence,
    *,
    http_status: int,
    detail: str,
    verified_jws: Any | None = None,
    request_id: str | None = None,
) -> None:
    emit_apple_verify_stage(
        flow_id,
        APPLE_VERIFY_STAGE_VERIFY_FAILURE,
        _apple_verify_metadata(
            payload,
            verified_jws=verified_jws,
            request_id=request_id,
            error_detail=detail,
            failure_reason_class=_apple_verify_failure_reason_class(
                detail,
                http_status,
            ),
            http_status_code=http_status,
            exception_type="HTTPException",
            status_class="failure",
            success=False,
        ),
    )
    raise HTTPException(
        status_code=http_status,
        detail=detail,
        headers=apple_verify_failure_headers(flow_id, detail=detail),
    )


def _apple_verify_failure_reason_class(
    detail: str | None,
    http_status_code: int | None = None,
) -> str:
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
    if http_status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
        return "configuration_missing"
    if http_status_code == status.HTTP_422_UNPROCESSABLE_ENTITY:
        return "verification_failed"
    if http_status_code == status.HTTP_409_CONFLICT:
        return "validation_rejected"
    return "verification_failed"


@router.post(
    "/google/verify",
    response_model=NativePurchaseVerificationResult,
    response_model_exclude_none=True,
)
async def verify_google_play_billing_purchase(
    payload: GooglePlayBillingPurchaseEvidence,
    current: CurrentUser,
    _beta_policy: NativePaymentBetaRoute,
) -> NativePurchaseVerificationResult:
    del _beta_policy
    if not settings.google_play_billing_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="native_provider_disabled",
        )

    mapping = _resolve_google_product_mapping(payload)
    if mapping is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_mapping_missing",
        )

    try:
        return GooglePlayBillingAdapter().verify_evidence(
            payload,
            user_id=_current_user_id(current),
            mapping=mapping,
        )
    except GooglePlayBillingAdapterError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


async def _resolve_apple_product_mapping(
    product_id: str,
) -> AppleProductResolution | None:
    interval = product_mapping.membership_interval_for_apple_product_id(product_id)
    if interval is not None:
        try:
            return AppleProductResolution(
                mapping=product_mapping.resolve_membership_subscription_mapping(
                    interval,
                    require_stripe=False,
                ),
                product_type="membership_subscription",
            )
        except ProductMappingError:
            return None
    return await _resolve_apple_course_product_mapping(product_id)


async def _resolve_apple_course_product_mapping(
    product_id: str,
) -> AppleProductResolution | None:
    try:
        catalog_mapping = (
            await product_catalog.resolve_provider_product_mapping_any_environment(
                provider="apple_iap",
                provider_product_id=product_id,
                provider_price_id=None,
                platform="ios",
                require_sellable=True,
            )
        )
        product = await product_catalog.get_product_by_key(
            catalog_mapping.product_key,
            require_active=True,
        )
    except ProductCatalogError:
        return None

    if product.product_type != "course_purchase":
        return None
    if product.target_kind != "course":
        return None
    if not product.sellable:
        return None
    if catalog_mapping.store_product_type != "non_consumable":
        return None
    if _course_id_from_product_key(catalog_mapping.product_key) is None:
        return None

    return AppleProductResolution(
        mapping=ProductMapping(
            product_key=catalog_mapping.product_key,
            apple_product_id=catalog_mapping.provider_product_id,
            amount_cents=catalog_mapping.amount_cents,
            currency=catalog_mapping.currency,
        ),
        product_type="course_purchase",
        catalog_mapping=catalog_mapping,
    )


def _apple_evidence_for_settlement(
    payload: AppleIapPurchaseEvidence,
    *,
    verified: Any,
    verified_jws: Any,
) -> AppleIapPurchaseEvidence:
    return payload.model_copy(
        update={
            "flow_id": None,
            "product_id": verified.transaction.product_id,
            "transaction_id": verified.provider_transaction_id,
            "original_transaction_id": verified.provider_original_transaction_id,
            "app_account_token": verified_jws.app_account_token,
            "raw_payload_reference": verified.evidence_shape.raw_payload_reference,
        }
    )


def _apple_settlement_detail(status_value: str, replayed: bool) -> str:
    if replayed:
        return "apple_membership_replayed"
    if status_value == "expired":
        return "apple_membership_expired"
    if status_value == "revoked":
        return "apple_membership_revoked"
    return "apple_membership_settled"


def _apple_course_settlement_detail(status_value: str, replayed: bool) -> str:
    if replayed:
        return "apple_course_replayed"
    if status_value == "settled":
        return "apple_course_settled"
    return "apple_course_not_settled"


def _resolve_google_product_mapping(
    payload: GooglePlayBillingPurchaseEvidence,
) -> ProductMapping | None:
    return None


def _require_native_platform_enabled(platform: NativePurchasePlatform) -> None:
    if platform == "ios" and not settings.apple_iap_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="native_provider_disabled",
        )
    if platform == "android" and not settings.google_play_billing_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="native_provider_disabled",
        )


async def _resolve_prepare_product_mapping(
    payload: NativePurchasePrepareRequest,
    *,
    user_id: str,
) -> ProductMapping:
    if payload.course_id is not None:
        return await _resolve_prepare_course_mapping(
            payload.course_id,
            user_id=user_id,
            platform=payload.platform,
        )
    if payload.membership_interval is None:  # pragma: no cover - schema invariant
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="native_product_target_missing",
        )
    return _resolve_prepare_membership_mapping(
        payload.membership_interval,
        platform=payload.platform,
    )


async def _resolve_prepare_course_mapping(
    course_id: str,
    *,
    user_id: str,
    platform: NativePurchasePlatform,
) -> ProductMapping:
    course = await courses_repo.get_course(course_id=course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_not_sellable",
        )

    can_purchase, _reason = await checkout_service.can_purchase_course(
        {"id": user_id},
        course,
    )
    if not can_purchase:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_not_sellable",
        )

    try:
        return product_mapping.resolve_course_purchase_mapping(
            course,
            require_stripe=platform != "ios",
        )
    except ProductMappingError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_not_sellable",
        ) from exc


def _resolve_prepare_membership_mapping(
    interval: object,
    *,
    platform: NativePurchasePlatform,
) -> ProductMapping:
    if platform == 'ios':
        raise HTTPException(status_code=403,detail={
            'code':'native_purchase_not_eligible',
            'message':'Köp är inte tillgängligt i den här appversionen.',
            'recovery_action':None,
        })
    try:
        return product_mapping.resolve_membership_subscription_mapping(
            interval,
            require_stripe=platform != "ios",
        )
    except ProductMappingError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="native_product_not_sellable",
        ) from exc


def _provider_product_id_for_platform(
    mapping: ProductMapping,
    platform: NativePurchasePlatform,
) -> str | None:
    if platform == "ios":
        value = mapping.apple_product_id
    else:
        value = mapping.google_product_id
    normalized = str(value or "").strip()
    return normalized or None


def _course_id_from_product_key(product_key: str) -> str | None:
    parts = str(product_key or "").split(":")
    if len(parts) != 3 or parts[0] != "course" or parts[2] != "purchase":
        return None
    normalized = parts[1].strip()
    return normalized or None


def _native_user_binding_token(user_id: str) -> str:
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="native_user_binding_missing",
        )
    return str(
        uuid5(
            NAMESPACE_URL,
            f"aveli:native-purchase-binding:{normalized_user_id}",
        )
    )


def _current_user_id(current: Mapping[str, object]) -> str:
    for key in ("user_id", "sub", "id"):
        value = str(current.get(key) or "").strip()
        if value:
            return value
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="native_user_binding_missing",
    )


__all__ = ["router"]
