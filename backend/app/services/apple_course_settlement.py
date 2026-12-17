from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from ..repositories import purchase_settlement_events as settlement_events_repo
from ..schemas.native_payments import AppleIapPurchaseEvidence
from ..schemas.purchase_event import (
    CanonicalPurchaseEvent,
    PurchaseEventType,
    PurchasePlatform,
    PurchaseProvider,
)
from . import product_catalog
from .apple_storekit_purchase import AppleStoreKitVerifiedPurchase
from .payment_settlement import (
    CourseEntitlementResult,
    PaidPaymentRecordingResult,
    assert_paid_payment_result_before_entitlement,
    build_settlement_request,
    build_settlement_result,
)
from .product_catalog import CatalogProviderMapping, ProductCatalogError
from .product_mapping import ProductMapping
from . import stripe_webhook_course_service


@dataclass(frozen=True)
class AppleCourseSettlementResult:
    status: str
    replayed: bool
    order_id: str | None
    payment_id: str | None
    course_id: str | None
    enrollment_id: str | None


class AppleCourseSettlementError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 409) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


async def settle_verified_apple_course_purchase(
    *,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    mapping: ProductMapping,
) -> AppleCourseSettlementResult:
    provider_environment = _apple_provider_environment(verified.environment)
    catalog_mapping = await _resolve_apple_course_catalog_mapping(
        mapping=mapping,
        evidence=evidence,
        provider_environment=provider_environment,
    )
    course_id = await _course_id_for_catalog_mapping(catalog_mapping)
    event = _canonical_event(
        verified=verified,
        evidence=evidence,
        user_id=user_id,
        mapping=mapping,
    )
    identity = settlement_events_repo.settlement_event_identity(
        event,
        provider_environment=provider_environment,
    )
    try:
        claim = await settlement_events_repo.claim_settlement_event(identity)
    except settlement_events_repo.PurchaseSettlementEventCollisionError as exc:
        raise AppleCourseSettlementError(
            "apple_transaction_fingerprint_mismatch",
            status_code=409,
        ) from exc
    if claim.completed:
        if claim.record is None:  # pragma: no cover - claim invariant
            raise AppleCourseSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        replay = settlement_events_repo.replay_result_for_record(
            claim.record,
            identity,
        )
        if replay is None:  # pragma: no cover - claim invariant
            raise AppleCourseSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        return _settlement_result_from_payload(replay, replayed=True)
    if claim.processing:
        raise AppleCourseSettlementError(
            "apple_transaction_processing",
            status_code=409,
        )

    ledger = claim.record
    should_mark_ledger_failed = False
    try:
        if ledger is not None and ledger.status not in {"received", "failed"}:
            raise AppleCourseSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        if ledger is None:
            ledger = await settlement_events_repo.create_received_settlement_event(
                event,
                provider_environment=provider_environment,
                provider_mapping_id=catalog_mapping.id,
            )
        should_mark_ledger_failed = True
        if not verified.active:
            raise AppleCourseSettlementError(
                "apple_course_purchase_not_settleable",
                status_code=409,
            )
        return await _settle_new_event(
            event=event,
            ledger=ledger,
            verified=verified,
            evidence=evidence,
            user_id=user_id,
            mapping=mapping,
            catalog_mapping=catalog_mapping,
            course_id=course_id,
            provider_environment=provider_environment,
        )
    except Exception as exc:
        if should_mark_ledger_failed:
            try:
                await settlement_events_repo.mark_settlement_event_failed(
                    identity.idempotency_key,
                    last_error=f"{type(exc).__name__}: {exc}",
                )
            except Exception:
                pass
        raise
    finally:
        await claim.release()


async def _settle_new_event(
    *,
    event: CanonicalPurchaseEvent,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    mapping: ProductMapping,
    catalog_mapping: CatalogProviderMapping,
    course_id: str,
    provider_environment: str,
) -> AppleCourseSettlementResult:
    amount_cents = _required_positive_int(
        catalog_mapping.amount_cents,
        detail="native_provider_configuration_missing",
    )
    currency = _required_currency(catalog_mapping.currency)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            order = await orders_repo.create_order(
                user_id=user_id,
                course_id=course_id,
                amount_cents=amount_cents,
                currency=currency,
                metadata={
                    "checkout_type": "course",
                    "provider": PurchaseProvider.apple_iap.value,
                    "platform": PurchasePlatform.ios.value,
                    "product_key": mapping.product_key,
                    "apple_product_id": evidence.product_id,
                    "apple_environment": provider_environment,
                    "transaction_id": verified.provider_transaction_id,
                    "original_transaction_id": verified.provider_original_transaction_id,
                    "purchase_settlement_event_id": ledger.id,
                },
                order_type="one_off",
                provider=PurchaseProvider.apple_iap.value,
                provider_payment_reference=verified.provider_transaction_id,
                provider_environment=provider_environment,
                product_key=mapping.product_key,
                provider_mapping_id=catalog_mapping.id,
                conn=conn,
            )
            paid_order = await payments_repo.mark_order_paid(
                order["id"],
                provider=PurchaseProvider.apple_iap.value,
                provider_payment_reference=verified.provider_transaction_id,
                provider_environment=provider_environment,
                product_key=mapping.product_key,
                provider_mapping_id=catalog_mapping.id,
                conn=conn,
            )
            if paid_order is None:
                raise RuntimeError("Apple course order was not marked paid")

            payment = await payments_repo.record_payment(
                order_id=order["id"],
                provider=PurchaseProvider.apple_iap.value,
                provider_reference=verified.provider_transaction_id,
                status="paid",
                amount_cents=amount_cents,
                currency=currency,
                provider_environment=provider_environment,
                provider_event_id=event.provider_event_id,
                product_key=mapping.product_key,
                provider_mapping_id=catalog_mapping.id,
                purchase_settlement_event_id=ledger.id,
                metadata={
                    "product_key": mapping.product_key,
                    "apple_product_id": evidence.product_id,
                    "apple_environment": provider_environment,
                    "event_type": evidence.event_type.value,
                },
                payload={
                    "raw_payload_reference": evidence.raw_payload_reference,
                    "transaction_id": verified.provider_transaction_id,
                    "original_transaction_id": verified.provider_original_transaction_id,
                    "receipt_status": verified.receipt_status,
                },
                conn=conn,
            )
            payment_result = PaidPaymentRecordingResult(
                order_id=str(order["id"]),
                provider=PurchaseProvider.apple_iap.value,
                provider_reference=verified.provider_transaction_id,
                order_marked_paid=True,
                payment_recorded=True,
            )
            assert_paid_payment_result_before_entitlement(payment_result)

            enrollment = await stripe_webhook_course_service.handle_paid_checkout_order(
                order=paid_order,
                event_type="apple_iap_course_purchase",
                conn=conn,
                send_welcome=event.event_type == PurchaseEventType.purchase,
            )
            request = build_settlement_request(event, order_id=str(order["id"]))
            build_settlement_result(
                request,
                payment=payment_result,
                course_entitlement=CourseEntitlementResult(
                    user_id=user_id,
                    course_id=course_id,
                    source=str(enrollment.get("source") or ""),
                    entitlement_mutated=True,
                    enrollment_id=(
                        str(enrollment["id"]) if enrollment.get("id") else None
                    ),
                ),
            )
            result_payload = _settlement_result_payload(
                status="settled",
                order_id=str(order["id"]),
                payment_id=str(payment["id"]),
                course_id=course_id,
                enrollment_id=(
                    str(enrollment["id"]) if enrollment.get("id") else None
                ),
            )
            await settlement_events_repo.mark_settlement_event_completed(
                ledger.idempotency_key,
                settlement_result=result_payload,
                status="settled",
                order_id=str(order["id"]),
                payment_id=str(payment["id"]),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return _settlement_result_from_payload(result_payload, replayed=False)


def _canonical_event(
    *,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    mapping: ProductMapping,
) -> CanonicalPurchaseEvent:
    return CanonicalPurchaseEvent(
        provider=PurchaseProvider.apple_iap,
        provider_event_id=verified.provider_event_id,
        provider_transaction_id=verified.provider_transaction_id,
        provider_original_transaction_id=verified.provider_original_transaction_id,
        product_key=mapping.product_key,
        user_id=UUID(user_id),
        platform=PurchasePlatform.ios,
        event_type=evidence.event_type,
        event_timestamp=verified.transaction.purchase_date
        or datetime.now(timezone.utc),
        raw_payload_reference=evidence.raw_payload_reference,
    )


def _apple_provider_environment(environment: str) -> str:
    normalized = str(environment or "").strip().lower()
    if normalized in {"sandbox", "production"}:
        return normalized
    raise AppleCourseSettlementError(
        "apple_environment_unknown",
        status_code=409,
    )


async def _resolve_apple_course_catalog_mapping(
    *,
    mapping: ProductMapping,
    evidence: AppleIapPurchaseEvidence,
    provider_environment: str,
) -> CatalogProviderMapping:
    try:
        catalog_mapping = await product_catalog.resolve_provider_product_mapping(
            provider=PurchaseProvider.apple_iap.value,
            provider_environment=provider_environment,
            provider_product_id=evidence.product_id,
            provider_price_id=None,
            platform=PurchasePlatform.ios.value,
            require_sellable=True,
        )
    except ProductCatalogError as exc:
        raise AppleCourseSettlementError(
            "native_product_mapping_missing",
            status_code=409,
        ) from exc

    if catalog_mapping.product_key != mapping.product_key:
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    if catalog_mapping.provider_product_id != evidence.product_id:
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    if catalog_mapping.store_product_type != "non_consumable":
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    return catalog_mapping


async def _course_id_for_catalog_mapping(
    mapping: CatalogProviderMapping,
) -> str:
    product = await product_catalog.get_product_by_key(
        mapping.product_key,
        require_active=True,
    )
    if product.product_type != "course_purchase" or product.target_kind != "course":
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    if not product.sellable:
        raise AppleCourseSettlementError(
            "native_product_not_sellable",
            status_code=409,
        )
    course_id = _course_id_from_product_key(mapping.product_key)
    if product.target_id is not None and product.target_id != course_id:
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    return course_id


def _course_id_from_product_key(product_key: str) -> str:
    parts = str(product_key or "").split(":")
    if len(parts) != 3 or parts[0] != "course" or parts[2] != "purchase":
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    try:
        return str(UUID(parts[1]))
    except ValueError as exc:
        raise AppleCourseSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        ) from exc


def _settlement_result_payload(
    *,
    status: str,
    order_id: str | None,
    payment_id: str | None,
    course_id: str | None,
    enrollment_id: str | None,
) -> dict[str, Any]:
    return {
        "status": status,
        "order_id": order_id,
        "payment_id": payment_id,
        "course_id": course_id,
        "enrollment_id": enrollment_id,
    }


def _settlement_result_from_payload(
    payload: dict[str, Any],
    *,
    replayed: bool,
) -> AppleCourseSettlementResult:
    return AppleCourseSettlementResult(
        status="replayed" if replayed else str(payload.get("status") or "settled"),
        replayed=replayed,
        order_id=_optional_text(payload.get("order_id")),
        payment_id=_optional_text(payload.get("payment_id")),
        course_id=_optional_text(payload.get("course_id")),
        enrollment_id=_optional_text(payload.get("enrollment_id")),
    )


def _required_positive_int(value: Any, *, detail: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise AppleCourseSettlementError(detail, status_code=503) from exc
    if parsed <= 0:
        raise AppleCourseSettlementError(detail, status_code=503)
    return parsed


def _required_currency(value: Any) -> str:
    currency = str(value or "").strip().lower()
    if len(currency) != 3 or not currency.isalpha():
        raise AppleCourseSettlementError(
            "native_provider_configuration_missing",
            status_code=503,
        )
    return currency


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


__all__ = [
    "AppleCourseSettlementError",
    "AppleCourseSettlementResult",
    "settle_verified_apple_course_purchase",
]
