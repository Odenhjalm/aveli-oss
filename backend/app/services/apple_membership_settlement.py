from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import membership_support as membership_support_repo
from ..repositories import memberships as memberships_repo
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
from .onboarding_state import sync_onboarding_state
from .payment_settlement import (
    MembershipEntitlementResult,
    PaidPaymentRecordingResult,
    build_settlement_request,
    build_settlement_result,
)
from .apple_storekit_purchase import AppleStoreKitVerifiedPurchase
from .product_catalog import CatalogProviderMapping, ProductCatalogError
from . import product_catalog, welcome_email_service
from . import membership_billing_registry_service as billing_registry
from .product_mapping import ProductMapping


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppleMembershipSettlementResult:
    status: str
    replayed: bool
    order_id: str | None
    payment_id: str | None
    membership_id: str | None
    intro_enrollment_count: int
    membership_active: bool


class AppleMembershipSettlementError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 409) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


async def settle_verified_apple_membership_purchase(
    *,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    mapping: ProductMapping,
) -> AppleMembershipSettlementResult:
    provider_environment = _apple_provider_environment(verified.environment)
    catalog_mapping = await _resolve_apple_catalog_mapping(
        mapping=mapping,
        evidence=evidence,
        provider_environment=provider_environment,
    )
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
        raise AppleMembershipSettlementError(
            "apple_transaction_fingerprint_mismatch",
            status_code=409,
        ) from exc
    if claim.completed:
        if claim.record is None:  # pragma: no cover - claim invariant
            raise AppleMembershipSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        replay = settlement_events_repo.replay_result_for_record(
            claim.record,
            identity,
        )
        if replay is None:  # pragma: no cover - claim invariant
            raise AppleMembershipSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        return _settlement_result_from_payload(replay, replayed=True)
    if claim.processing:
        raise AppleMembershipSettlementError(
            "apple_transaction_processing",
            status_code=409,
        )

    ledger = claim.record
    should_mark_ledger_failed = False
    try:
        if ledger is not None and ledger.status not in {"received", "failed"}:
            raise AppleMembershipSettlementError(
                "apple_transaction_processing",
                status_code=409,
            )
        if ledger is None:
            ledger = await settlement_events_repo.create_received_settlement_event(
                event,
                provider_environment=provider_environment,
                provider_mapping_id=catalog_mapping.id,
            )
        elif ledger.status == "failed":
            if await _failed_settlement_has_durable_side_effects(
                ledger=ledger,
                user_id=user_id,
                provider_subscription_id=(
                    verified.provider_original_transaction_id
                    or verified.provider_transaction_id
                ),
            ):
                raise AppleMembershipSettlementError(
                    "apple_transaction_processing",
                    status_code=409,
                )
            ledger = await settlement_events_repo.reclaim_failed_settlement_event(
                event,
                provider_environment=provider_environment,
                provider_mapping_id=catalog_mapping.id,
            )
        should_mark_ledger_failed = True
        if verified.active:
            result = await _settle_new_event(
                event=event,
                ledger=ledger,
                verified=verified,
                evidence=evidence,
                user_id=user_id,
                mapping=mapping,
                provider_environment=provider_environment,
                provider_mapping_id=catalog_mapping.id,
            )
        else:
            result = await _settle_terminal_event(
                event=event,
                ledger=ledger,
                verified=verified,
                evidence=evidence,
                user_id=user_id,
                provider_environment=provider_environment,
            )
        return result
    except Exception as exc:
        if should_mark_ledger_failed:
            try:
                await settlement_events_repo.mark_settlement_event_failed(
                    identity.idempotency_key,
                    last_error=f"{type(exc).__name__}: {exc}",
                )
            except Exception:
                # Log any failure to mark settlement as failed while preserving the original exception.
                logger.warning(
                    "apple settlement ledger could not be marked failed "
                    "idempotency_key=%s",
                    identity.idempotency_key,
                    exc_info=True,
                )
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
    provider_environment: str,
    provider_mapping_id: str,
) -> AppleMembershipSettlementResult:
    amount_cents = _required_positive_int(
        mapping.amount_cents,
        detail="native_provider_configuration_missing",
    )
    currency = _required_currency(mapping.currency)
    provider_subscription_id = (
        verified.provider_original_transaction_id
        or verified.provider_transaction_id
    )

    # The StoreKit verifier has already bound appAccountToken to this auth
    # subject. Persist a conflicting relation before refusing the entitlement.
    try:
        admitted=await billing_registry.observe_verified_subscription(user_id=user_id,provider='apple',
            provider_environment='test' if provider_environment=='sandbox' else 'live',
            subscription_id=provider_subscription_id,customer_id=None,state='active',
            evidence={'provider_event_id':event.provider_event_id,'transaction_id':verified.provider_transaction_id})
    except billing_registry.BillingRelationError as exc:
        raise AppleMembershipSettlementError(exc.code) from exc
    if not admitted:
        raise AppleMembershipSettlementError('billing_relation_conflict')

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await membership_support_repo.lock_membership_subject(user_id,conn=conn)
            try:
                await billing_registry.require_same_open_relation(user_id=user_id,provider='apple',subscription_id=provider_subscription_id,conn=conn)
            except billing_registry.BillingRelationError as exc:
                raise AppleMembershipSettlementError(exc.code) from exc
            order = await orders_repo.create_order(
                user_id=user_id,
                course_id=None,
                amount_cents=amount_cents,
                currency=currency,
                metadata={
                    "checkout_type": "membership",
                    "provider": PurchaseProvider.apple_iap.value,
                    "platform": PurchasePlatform.ios.value,
                    "product_key": mapping.product_key,
                    "apple_product_id": evidence.product_id,
                    "apple_environment": provider_environment,
                    "original_transaction_id": provider_subscription_id,
                },
                order_type="subscription",
                stripe_subscription_id=provider_subscription_id,
                provider=PurchaseProvider.apple_iap.value,
                provider_payment_reference=verified.provider_transaction_id,
                provider_subscription_id=provider_subscription_id,
                provider_environment=provider_environment,
                product_key=mapping.product_key,
                provider_mapping_id=provider_mapping_id,
                conn=conn,
            )
            paid_order = await payments_repo.mark_order_paid(
                order["id"],
                subscription_id=provider_subscription_id,
                provider=PurchaseProvider.apple_iap.value,
                provider_payment_reference=verified.provider_transaction_id,
                provider_subscription_id=provider_subscription_id,
                provider_environment=provider_environment,
                product_key=mapping.product_key,
                provider_mapping_id=provider_mapping_id,
                conn=conn,
            )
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
                provider_mapping_id=provider_mapping_id,
                purchase_settlement_event_id=ledger.id,
                metadata={
                    "product_key": mapping.product_key,
                    "apple_product_id": evidence.product_id,
                    "apple_environment": provider_environment,
                    "original_transaction_id": provider_subscription_id,
                    "event_type": evidence.event_type.value,
                },
                payload={
                    "raw_payload_reference": evidence.raw_payload_reference,
                    "transaction_id": verified.provider_transaction_id,
                    "original_transaction_id": provider_subscription_id,
                    "receipt_status": verified.receipt_status,
                },
                conn=conn,
            )
            membership = await memberships_repo.upsert_membership_record(
                user_id,
                status="active",
                effective_at=verified.transaction.purchase_date,
                expires_at=verified.transaction.expires_at,
                canceled_at=None,
                ended_at=None,
                source="purchase",
                provider=PurchaseProvider.apple_iap.value,
                provider_subscription_id=provider_subscription_id,
                conn=conn,
            )
            await membership_support_repo.insert_billing_log(
                user_id=user_id,
                step="apple_iap_membership_settled",
                info={
                    "order_id": str(order["id"]),
                    "paid_order_status": str((paid_order or {}).get("status") or ""),
                    "payment_id": str(payment["id"]),
                    "membership_id": str(membership.get("membership_id") or ""),
                    "product_key": mapping.product_key,
                    "apple_product_id": evidence.product_id,
                    "transaction_id": verified.provider_transaction_id,
                    "original_transaction_id": provider_subscription_id,
                    "intro_enrollment_count": 0,
                },
                conn=conn,
            )
            request = build_settlement_request(event, order_id=str(order["id"]))
            build_settlement_result(
                request,
                payment=PaidPaymentRecordingResult(
                    order_id=str(order["id"]),
                    provider=PurchaseProvider.apple_iap.value,
                    provider_reference=verified.provider_transaction_id,
                    order_marked_paid=paid_order is not None,
                    payment_recorded=True,
                ),
                membership_entitlement=MembershipEntitlementResult(
                    user_id=user_id,
                    status="active",
                    entitlement_mutated=True,
                    membership_id=str(membership.get("membership_id") or ""),
                ),
            )
            result_payload = _settlement_result_payload(
                status="settled",
                order_id=str(order["id"]),
                payment_id=str(payment["id"]),
                membership_id=str(membership.get("membership_id") or ""),
                intro_enrollment_count=0,
                membership_active=True,
            )
            await settlement_events_repo.mark_settlement_event_completed(
                ledger.idempotency_key,
                settlement_result=result_payload,
                status="settled",
                order_id=str(order["id"]),
                payment_id=str(payment["id"]),
                conn=conn,
            )
            if event.event_type == PurchaseEventType.purchase:
                await welcome_email_service.queue_welcome_email(
                    user_id=user_id,
                    variant="member",
                    order_id=str(order["id"]),
                    conn=conn,
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    await sync_onboarding_state(user_id)
    from . import intro_per_teacher_autoenrollment_service

    await intro_per_teacher_autoenrollment_service.ensure_intro_enrollment_per_teacher_safely(
        user_id=user_id,
        trigger_source="apple_iap_membership_settlement",
    )
    return _settlement_result_from_payload(result_payload, replayed=False)


async def _settle_terminal_event(
    *,
    event: CanonicalPurchaseEvent,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    provider_environment: str,
) -> AppleMembershipSettlementResult:
    terminal_status = (
        verified.terminal_status
        if verified.terminal_status in {"expired", "revoked"}
        else "expired"
    )
    provider_subscription_id = (
        verified.provider_original_transaction_id
        or verified.provider_transaction_id
    )
    terminal_time = (
        verified.transaction.cancellation_date
        or verified.transaction.expires_at
        or datetime.now(timezone.utc)
    )

    try:
        await billing_registry.observe_verified_subscription(user_id=user_id,provider='apple',
            provider_environment='test' if provider_environment=='sandbox' else 'live',
            subscription_id=provider_subscription_id,customer_id=None,state='closed',
            evidence={'provider_event_id':event.provider_event_id,'terminal_status':terminal_status},cancel_intent=True)
    except billing_registry.BillingRelationError as exc:
        raise AppleMembershipSettlementError(exc.code) from exc

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await membership_support_repo.lock_membership_subject(user_id,conn=conn)
            existing = await memberships_repo.get_membership(user_id, conn=conn)
            membership = existing
            if _apple_membership_matches(existing, provider_subscription_id):
                membership = await memberships_repo.upsert_membership_record(
                    user_id,
                    status="expired"
                    if terminal_status == "expired"
                    else "inactive",
                    expires_at=verified.transaction.expires_at,
                    canceled_at=terminal_time
                    if terminal_status == "revoked"
                    else (existing or {}).get("canceled_at"),
                    ended_at=terminal_time,
                    source="purchase",
                    provider=PurchaseProvider.apple_iap.value,
                    provider_subscription_id=provider_subscription_id,
                    conn=conn,
                )
            await membership_support_repo.insert_billing_log(
                user_id=user_id,
                step=f"apple_iap_membership_{terminal_status}",
                info={
                    "membership_id": str((membership or {}).get("membership_id") or ""),
                    "matched_membership": _apple_membership_matches(
                        existing,
                        provider_subscription_id,
                    ),
                    "product_key": event.product_key,
                    "apple_product_id": evidence.product_id,
                    "apple_environment": provider_environment,
                    "transaction_id": verified.provider_transaction_id,
                    "original_transaction_id": provider_subscription_id,
                    "terminal_status": terminal_status,
                },
                conn=conn,
            )
            result_payload = _settlement_result_payload(
                status=terminal_status,
                order_id=None,
                payment_id=None,
                membership_id=_optional_text((membership or {}).get("membership_id")),
                intro_enrollment_count=0,
                membership_active=False,
            )
            await settlement_events_repo.mark_settlement_event_completed(
                ledger.idempotency_key,
                settlement_result=result_payload,
                status=terminal_status,
                order_id=None,
                payment_id=None,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    await sync_onboarding_state(user_id)
    return _settlement_result_from_payload(result_payload, replayed=False)


def _canonical_event(
    *,
    verified: AppleStoreKitVerifiedPurchase,
    evidence: AppleIapPurchaseEvidence,
    user_id: str,
    mapping: ProductMapping,
) -> CanonicalPurchaseEvent:
    provider_event_id = verified.provider_event_id
    if not verified.active and verified.terminal_status:
        provider_event_id = f"{provider_event_id}:{verified.terminal_status}"
    return CanonicalPurchaseEvent(
        provider=PurchaseProvider.apple_iap,
        provider_event_id=provider_event_id,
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
    raise AppleMembershipSettlementError(
        "apple_environment_unknown",
        status_code=409,
    )


async def _resolve_apple_catalog_mapping(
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
        raise AppleMembershipSettlementError(
            "native_product_mapping_missing",
            status_code=409,
        ) from exc

    if catalog_mapping.product_key != mapping.product_key:
        raise AppleMembershipSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    if catalog_mapping.provider_product_id != evidence.product_id:
        raise AppleMembershipSettlementError(
            "native_product_mapping_mismatch",
            status_code=409,
        )
    return catalog_mapping


def _settlement_result_payload(
    *,
    status: str,
    order_id: str | None,
    payment_id: str | None,
    membership_id: str | None,
    intro_enrollment_count: int,
    membership_active: bool,
) -> dict[str, Any]:
    return {
        "status": status,
        "order_id": order_id,
        "payment_id": payment_id,
        "membership_id": membership_id,
        "intro_enrollment_count": int(intro_enrollment_count),
        "membership_active": bool(membership_active),
    }


def _settlement_result_from_payload(
    payload: dict[str, Any],
    *,
    replayed: bool,
) -> AppleMembershipSettlementResult:
    return AppleMembershipSettlementResult(
        status="replayed" if replayed else str(payload.get("status") or "settled"),
        replayed=replayed,
        order_id=_optional_text(payload.get("order_id")),
        payment_id=_optional_text(payload.get("payment_id")),
        membership_id=_optional_text(payload.get("membership_id")),
        intro_enrollment_count=int(payload.get("intro_enrollment_count") or 0),
        membership_active=bool(payload.get("membership_active")),
    )


def _required_positive_int(value: Any, *, detail: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise AppleMembershipSettlementError(detail, status_code=503) from exc
    if parsed <= 0:
        raise AppleMembershipSettlementError(detail, status_code=503)
    return parsed


def _required_currency(value: Any) -> str:
    currency = str(value or "").strip().lower()
    if len(currency) != 3 or not currency.isalpha():
        raise AppleMembershipSettlementError(
            "native_provider_configuration_missing",
            status_code=503,
        )
    return currency


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _apple_membership_matches(
    membership: dict[str, Any] | None,
    provider_subscription_id: str | None,
) -> bool:
    if membership is None:
        return False
    if str(membership.get("provider") or "").strip() != PurchaseProvider.apple_iap.value:
        return False
    return (
        str(membership.get("provider_subscription_id") or "").strip()
        == str(provider_subscription_id or "").strip()
    )


async def _failed_settlement_has_durable_side_effects(
    *,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
    user_id: str,
    provider_subscription_id: str | None,
) -> bool:
    if ledger.order_id is not None or ledger.payment_id is not None:
        return True
    existing_membership = await memberships_repo.get_membership(user_id)
    if _apple_membership_matches(existing_membership, provider_subscription_id):
        return True
    existing_payment = await payments_repo.get_latest_paid_membership_payment(
        user_id,
        provider_subscription_id=provider_subscription_id,
    )
    return existing_payment is not None


__all__ = [
    "AppleMembershipSettlementError",
    "AppleMembershipSettlementResult",
    "settle_verified_apple_membership_purchase",
]
