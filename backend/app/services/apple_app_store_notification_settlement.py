from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Literal, Mapping
from uuid import UUID

from psycopg.rows import dict_row

from ..db import pool
from ..repositories import (
    apple_app_store_notifications,
    apple_purchase_evidence,
    memberships as memberships_repo,
    orders as orders_repo,
    payments as payments_repo,
    purchase_settlement_events as settlement_events_repo,
)
from ..schemas.native_payments import AppleIapPurchaseEvidence, NativeProviderEvidenceShape
from ..schemas.purchase_event import (
    CanonicalPurchaseEvent,
    PurchaseEventType,
    PurchasePlatform,
    PurchaseProvider,
)
from . import product_catalog, stripe_webhook_course_service
from .apple_jws_verifier import AppleVerifiedTransactionJWS
from .apple_membership_settlement import (
    AppleMembershipSettlementError,
    settle_verified_apple_membership_purchase,
)
from .apple_storekit_purchase import (
    AppleStoreKitTransaction,
    AppleStoreKitVerifiedPurchase,
)
from .app_store_server_notifications import VerifiedAppStoreServerNotification
from .product_catalog import CatalogProviderMapping, ProductCatalogError
from .product_mapping import ProductMapping


logger = logging.getLogger(__name__)


SUPPORTED_NOTIFICATION_TYPES = frozenset(
    {
        "SUBSCRIBED",
        "DID_RENEW",
        "DID_CHANGE_RENEWAL_STATUS",
        "DID_FAIL_TO_RENEW",
        "EXPIRED",
        "REFUND",
        "REVOKE",
    }
)

ACTIVE_MEMBERSHIP_PAYMENT_NOTIFICATIONS = frozenset({"SUBSCRIBED", "DID_RENEW"})
TERMINAL_NOTIFICATION_TYPES = frozenset({"EXPIRED", "REFUND", "REVOKE"})
APPLE_STOREKIT_RECEIPT_STATUS_OK = 0
APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT = 21006


ProductKind = Literal["membership", "course", "unsupported"]


class AppleAppStoreNotificationSettlementError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 409) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class AppleAppStoreNotificationSettlementResult:
    status: str
    detail: str
    replayed: bool = False
    entitlement_mutated: bool = False
    order_id: str | None = None
    payment_id: str | None = None
    membership_id: str | None = None
    course_id: str | None = None
    enrollment_id: str | None = None


@dataclass(frozen=True)
class AppleNotificationSettlementContext:
    user_id: str
    product_key: str | None = None
    provider_mapping_id: str | None = None
    order_id: str | None = None
    payment_id: str | None = None
    course_id: str | None = None
    app_account_token: str | None = None
    amount_cents: int | None = None
    currency: str | None = None
    store_product_type: str | None = None


async def process_app_store_server_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    stored: apple_app_store_notifications.AppleAppStoreNotificationStoreResult,
) -> AppleAppStoreNotificationSettlementResult:
    if stored.record.processing_status in {"ignored", "failed"}:
        return AppleAppStoreNotificationSettlementResult(
            status=stored.record.processing_status,
            detail=f"apple_notification_{stored.record.processing_status}",
            replayed=True,
        )

    if notification.transaction is None:
        return await _mark_notification_ignored(
            notification,
            detail="apple_notification_transaction_missing",
        )

    notification_type = _normalized_notification_type(notification)
    has_revocation = notification.transaction.revocation_date is not None
    if notification_type not in SUPPORTED_NOTIFICATION_TYPES and not has_revocation:
        return await _mark_notification_ignored(
            notification,
            detail="apple_notification_unsupported",
        )

    context = await resolve_trusted_notification_context(notification)
    if context is None:
        return await _mark_notification_ignored(
            notification,
            detail="apple_notification_unresolved",
        )

    catalog_mapping = await _resolve_catalog_mapping(notification, context)
    context = _merge_catalog_context(context, catalog_mapping)
    product_kind = await _product_kind(context)

    verified_transaction_record = await _store_notification_transaction(
        notification,
        context=context,
    )
    await apple_app_store_notifications.mark_notification_processing_status(
        provider_environment=notification.provider_environment,
        notification_uuid=notification.notification_uuid,
        processing_status="stored",
        product_key=context.product_key,
        provider_mapping_id=context.provider_mapping_id,
        apple_verified_transaction_id=verified_transaction_record.record.id,
    )

    if product_kind == "membership":
        if _is_terminal_membership_notification(notification):
            return await _settle_membership_status_notification(
                notification,
                context=context,
                event_type=PurchaseEventType.revoke
                if _is_revoke_or_refund(notification)
                else PurchaseEventType.cancellation,
            )
        if notification_type in ACTIVE_MEMBERSHIP_PAYMENT_NOTIFICATIONS:
            return await _settle_membership_payment_notification(
                notification,
                context=context,
            )
        return await _settle_membership_status_notification(
            notification,
            context=context,
            event_type=_membership_status_event_type(notification),
        )

    if product_kind == "course":
        if _is_revoke_or_refund(notification) or has_revocation:
            return await _settle_course_refund_or_revoke_notification(
                notification,
                context=context,
            )
        return await _mark_notification_ignored(
            notification,
            detail="apple_course_notification_grant_unsupported",
        )

    return await _mark_notification_ignored(
        notification,
        detail="apple_notification_product_unsupported",
    )


async def resolve_trusted_notification_context(
    notification: VerifiedAppStoreServerNotification,
) -> AppleNotificationSettlementContext | None:
    ids = _notification_transaction_ids(notification)
    if not ids:
        return None

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        for resolver in (
            _resolve_from_verified_transaction,
            _resolve_from_settlement_event,
            _resolve_from_order,
            _resolve_from_payment,
        ):
            context = await resolver(conn, notification, ids)
            if context is not None:
                return context
    return None


async def _resolve_from_verified_transaction(
    conn: Any,
    notification: VerifiedAppStoreServerNotification,
    ids: list[str],
) -> AppleNotificationSettlementContext | None:
    query = """
        SELECT user_id::text AS user_id,
               product_key,
               provider_mapping_id::text AS provider_mapping_id,
               app_account_token
          FROM app.apple_verified_transactions
         WHERE provider_environment = %s
           AND user_id IS NOT NULL
           AND (
                transaction_id = ANY(%s::text[])
                OR original_transaction_id = ANY(%s::text[])
           )
         ORDER BY verified_at DESC, created_at DESC
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (notification.provider_environment, ids, ids))
        row = await cur.fetchone()
    if row is None:
        return None
    return AppleNotificationSettlementContext(
        user_id=str(row["user_id"]),
        product_key=_optional_text(row.get("product_key")),
        provider_mapping_id=_optional_text(row.get("provider_mapping_id")),
        app_account_token=_optional_text(row.get("app_account_token")),
    )


async def _resolve_from_settlement_event(
    conn: Any,
    notification: VerifiedAppStoreServerNotification,
    ids: list[str],
) -> AppleNotificationSettlementContext | None:
    query = """
        SELECT user_id::text AS user_id,
               product_key,
               provider_mapping_id::text AS provider_mapping_id,
               order_id::text AS order_id,
               payment_id::text AS payment_id
          FROM app.purchase_settlement_events
         WHERE provider = 'apple_iap'
           AND provider_environment = %s
           AND user_id IS NOT NULL
           AND (
                provider_transaction_id = ANY(%s::text[])
                OR provider_original_transaction_id = ANY(%s::text[])
           )
         ORDER BY completed_at DESC NULLS LAST, created_at DESC
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (notification.provider_environment, ids, ids))
        row = await cur.fetchone()
    if row is None:
        return None
    return AppleNotificationSettlementContext(
        user_id=str(row["user_id"]),
        product_key=_optional_text(row.get("product_key")),
        provider_mapping_id=_optional_text(row.get("provider_mapping_id")),
        order_id=_optional_text(row.get("order_id")),
        payment_id=_optional_text(row.get("payment_id")),
    )


async def _resolve_from_order(
    conn: Any,
    notification: VerifiedAppStoreServerNotification,
    ids: list[str],
) -> AppleNotificationSettlementContext | None:
    query = """
        SELECT id::text AS order_id,
               user_id::text AS user_id,
               course_id::text AS course_id,
               product_key,
               provider_mapping_id::text AS provider_mapping_id
          FROM app.orders
         WHERE provider = 'apple_iap'
           AND provider_environment = %s
           AND (
                provider_payment_reference = ANY(%s::text[])
                OR provider_subscription_id = ANY(%s::text[])
                OR stripe_subscription_id = ANY(%s::text[])
           )
         ORDER BY updated_at DESC, created_at DESC
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (notification.provider_environment, ids, ids, ids))
        row = await cur.fetchone()
    if row is None:
        return None
    return AppleNotificationSettlementContext(
        user_id=str(row["user_id"]),
        product_key=_optional_text(row.get("product_key")),
        provider_mapping_id=_optional_text(row.get("provider_mapping_id")),
        order_id=str(row["order_id"]),
        course_id=_optional_text(row.get("course_id")),
    )


async def _resolve_from_payment(
    conn: Any,
    notification: VerifiedAppStoreServerNotification,
    ids: list[str],
) -> AppleNotificationSettlementContext | None:
    query = """
        SELECT p.id::text AS payment_id,
               p.order_id::text AS order_id,
               o.user_id::text AS user_id,
               o.course_id::text AS course_id,
               COALESCE(p.product_key, o.product_key) AS product_key,
               COALESCE(
                   p.provider_mapping_id::text,
                   o.provider_mapping_id::text
               ) AS provider_mapping_id
          FROM app.payments p
          JOIN app.orders o ON o.id = p.order_id
         WHERE p.provider = 'apple_iap'
           AND COALESCE(p.provider_environment, o.provider_environment) = %s
           AND (
                p.provider_reference = ANY(%s::text[])
                OR p.provider_event_id = ANY(%s::text[])
                OR o.provider_payment_reference = ANY(%s::text[])
                OR o.provider_subscription_id = ANY(%s::text[])
           )
         ORDER BY p.updated_at DESC, p.created_at DESC
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (notification.provider_environment, ids, ids, ids, ids),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return AppleNotificationSettlementContext(
        user_id=str(row["user_id"]),
        product_key=_optional_text(row.get("product_key")),
        provider_mapping_id=_optional_text(row.get("provider_mapping_id")),
        order_id=_optional_text(row.get("order_id")),
        payment_id=_optional_text(row.get("payment_id")),
        course_id=_optional_text(row.get("course_id")),
    )


async def _resolve_catalog_mapping(
    notification: VerifiedAppStoreServerNotification,
    context: AppleNotificationSettlementContext,
) -> CatalogProviderMapping:
    if notification.product_id is None:
        error = await _fail_notification(
            notification,
            detail="apple_notification_product_missing",
        )
        raise error
    try:
        return await product_catalog.resolve_provider_product_mapping(
            provider=PurchaseProvider.apple_iap.value,
            provider_environment=notification.provider_environment,
            provider_product_id=notification.product_id,
            provider_price_id=None,
            platform=PurchasePlatform.ios.value,
            require_sellable=False,
        )
    except ProductCatalogError as exc:
        if context.product_key and _product_kind_from_key(context.product_key) != "unsupported":
            return CatalogProviderMapping(
                id=context.provider_mapping_id or "",
                product_key=context.product_key,
                provider=PurchaseProvider.apple_iap.value,
                provider_environment=notification.provider_environment,
                platform=PurchasePlatform.ios.value,
                provider_product_id=notification.product_id,
                provider_price_id=None,
                store_product_type=_store_product_type_for_key(context.product_key),
                amount_cents=None,
                currency=None,
                version_hash=None,
                active=True,
                sellable=False,
                metadata={},
            )
        error = await _fail_notification(
            notification,
            detail="apple_notification_product_mapping_missing",
        )
        raise error from exc


def _merge_catalog_context(
    context: AppleNotificationSettlementContext,
    mapping: CatalogProviderMapping,
) -> AppleNotificationSettlementContext:
    return replace(
        context,
        product_key=context.product_key or mapping.product_key,
        provider_mapping_id=context.provider_mapping_id or mapping.id or None,
        amount_cents=mapping.amount_cents,
        currency=mapping.currency,
        store_product_type=mapping.store_product_type,
    )


async def _product_kind(context: AppleNotificationSettlementContext) -> ProductKind:
    if context.product_key:
        kind = _product_kind_from_key(context.product_key)
        if kind != "unsupported":
            return kind
    if context.store_product_type == "auto_renewable_subscription":
        return "membership"
    if context.store_product_type == "non_consumable":
        return "course"
    return "unsupported"


async def _store_notification_transaction(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
) -> apple_purchase_evidence.AppleVerifiedTransactionStoreResult:
    if notification.transaction is None:
        raise AppleAppStoreNotificationSettlementError(
            "apple_notification_transaction_missing",
            status_code=409,
        )
    try:
        return await apple_purchase_evidence.store_verified_transaction(
            notification.transaction,
            product_key=context.product_key,
            provider_mapping_id=context.provider_mapping_id,
            user_id=context.user_id,
            verification_source="app_store_server_notification",
        )
    except apple_purchase_evidence.ApplePurchaseEvidenceCollisionError as exc:
        error = await _fail_notification(
            notification,
            detail=str(exc) or "apple_verified_transaction_fingerprint_mismatch",
        )
        raise error from exc


async def _settle_membership_payment_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
) -> AppleAppStoreNotificationSettlementResult:
    verified = _verified_purchase_from_notification(
        notification,
        context=context,
        event_type=PurchaseEventType.renewal
        if _normalized_notification_type(notification) == "DID_RENEW"
        else PurchaseEventType.purchase,
        active=True,
    )
    evidence = _purchase_evidence_from_notification(
        notification,
        context=context,
        event_type=verified.evidence_shape.event_type,
    )
    mapping = _product_mapping_from_context(notification, context)
    try:
        result = await settle_verified_apple_membership_purchase(
            verified=verified,
            evidence=evidence,
            user_id=context.user_id,
            mapping=mapping,
        )
    except AppleMembershipSettlementError as exc:
        error = await _fail_notification(
            notification,
            detail=exc.detail,
            status_code=exc.status_code,
        )
        raise error from exc
    return AppleAppStoreNotificationSettlementResult(
        status=result.status,
        detail="apple_notification_membership_settled",
        replayed=result.replayed,
        entitlement_mutated=not result.replayed,
        order_id=result.order_id,
        payment_id=result.payment_id,
        membership_id=result.membership_id,
    )


async def _settle_membership_status_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    event_type: PurchaseEventType,
) -> AppleAppStoreNotificationSettlementResult:
    event = _canonical_notification_event(
        notification,
        context=context,
        event_type=event_type,
    )
    identity = settlement_events_repo.settlement_event_identity(
        event,
        provider_environment=notification.provider_environment,
    )
    claim = await _claim_notification_settlement(identity, notification)
    if claim.completed:
        return _replayed_result(claim.record, detail="apple_notification_replayed")
    if claim.processing:
        raise AppleAppStoreNotificationSettlementError(
            "apple_notification_processing",
            status_code=409,
        )

    ledger = claim.record
    try:
        if ledger is None:
            ledger = await settlement_events_repo.create_received_settlement_event(
                event,
                provider_environment=notification.provider_environment,
                provider_mapping_id=context.provider_mapping_id,
            )
        result = await _apply_membership_status_notification(
            notification,
            context=context,
            ledger=ledger,
        )
        return result
    except Exception as exc:
        await _mark_ledger_failed_safely(identity.idempotency_key, exc)
        raise
    finally:
        await claim.release()


async def _apply_membership_status_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
) -> AppleAppStoreNotificationSettlementResult:
    provider_subscription_id = _provider_subscription_id(notification)
    if provider_subscription_id is None:
        return await _complete_ignored_event(
            notification,
            context=context,
            ledger=ledger,
            detail="apple_notification_original_transaction_missing",
        )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            existing = await memberships_repo.get_membership(context.user_id, conn=conn)
            if not _apple_membership_matches(existing, provider_subscription_id):
                result = await _complete_ignored_event(
                    notification,
                    context=context,
                    ledger=ledger,
                    detail="apple_notification_membership_unmatched",
                    conn=conn,
                )
                await conn.commit()
                return result

            status, terminal_status, membership_active = _membership_status_target(
                notification,
                existing,
            )
            if status == "ignored":
                result = await _complete_ignored_event(
                    notification,
                    context=context,
                    ledger=ledger,
                    detail="apple_notification_membership_observational",
                    conn=conn,
                )
                await conn.commit()
                return result

            terminal_at = _terminal_time(notification)
            expires_at = _expires_at(notification) or existing.get("expires_at")
            membership = await memberships_repo.upsert_membership_record(
                context.user_id,
                status=status,
                effective_at=existing.get("effective_at"),
                expires_at=expires_at,
                canceled_at=terminal_at
                if status in {"canceled", "inactive"}
                else existing.get("canceled_at"),
                ended_at=terminal_at if status in {"expired", "inactive"} else None,
                source="purchase",
                provider=PurchaseProvider.apple_iap.value,
                provider_subscription_id=provider_subscription_id,
                conn=conn,
            )
            result_payload = {
                "status": terminal_status,
                "detail": f"apple_notification_membership_{terminal_status}",
                "membership_id": _optional_text(membership.get("membership_id")),
                "membership_active": membership_active,
            }
            await settlement_events_repo.mark_settlement_event_completed(
                ledger.idempotency_key,
                settlement_result=result_payload,
                status=terminal_status
                if terminal_status in {"expired", "revoked"}
                else "settled",
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return AppleAppStoreNotificationSettlementResult(
        status=terminal_status,
        detail=result_payload["detail"],
        entitlement_mutated=True,
        membership_id=result_payload["membership_id"],
    )


async def _settle_course_refund_or_revoke_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
) -> AppleAppStoreNotificationSettlementResult:
    if context.order_id is None:
        return await _mark_notification_ignored(
            notification,
            detail="apple_course_notification_order_unresolved",
        )
    event = _canonical_notification_event(
        notification,
        context=context,
        event_type=PurchaseEventType.revoke,
    )
    identity = settlement_events_repo.settlement_event_identity(
        event,
        provider_environment=notification.provider_environment,
    )
    claim = await _claim_notification_settlement(identity, notification)
    if claim.completed:
        return _replayed_result(claim.record, detail="apple_notification_replayed")
    if claim.processing:
        raise AppleAppStoreNotificationSettlementError(
            "apple_notification_processing",
            status_code=409,
        )

    ledger = claim.record
    try:
        if ledger is None:
            ledger = await settlement_events_repo.create_received_settlement_event(
                event,
                provider_environment=notification.provider_environment,
                provider_mapping_id=context.provider_mapping_id,
            )
        result = await _apply_course_refund_or_revoke(
            notification,
            context=context,
            ledger=ledger,
        )
        return result
    except Exception as exc:
        await _mark_ledger_failed_safely(identity.idempotency_key, exc)
        raise
    finally:
        await claim.release()


async def _apply_course_refund_or_revoke(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
) -> AppleAppStoreNotificationSettlementResult:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            refunded_order = await orders_repo.mark_order_refunded(
                context.order_id,
                conn=conn,
            )
            if refunded_order is None:
                result = await _complete_ignored_event(
                    notification,
                    context=context,
                    ledger=ledger,
                    detail="apple_course_notification_order_unresolved",
                    conn=conn,
                )
                await conn.commit()
                return result

            revoked_course_ids = (
                await stripe_webhook_course_service.revoke_paid_order_access(
                    order=refunded_order,
                    conn=conn,
                )
            )
            payment = await payments_repo.record_payment(
                order_id=refunded_order["id"],
                provider=PurchaseProvider.apple_iap.value,
                provider_reference=notification.transaction_id,
                status="refunded",
                amount_cents=int(refunded_order.get("amount_cents") or 0),
                currency=str(refunded_order.get("currency") or "sek").lower(),
                provider_environment=notification.provider_environment,
                provider_event_id=f"app_store_notification:{notification.notification_uuid}",
                product_key=context.product_key,
                provider_mapping_id=context.provider_mapping_id,
                purchase_settlement_event_id=ledger.id,
                metadata={
                    "notification_type": notification.notification_type,
                    "notification_uuid": notification.notification_uuid,
                    "revocation": True,
                },
                payload=notification.decoded_payload,
                conn=conn,
            )
            result_payload = {
                "status": "revoked",
                "detail": "apple_course_notification_revoked",
                "order_id": str(refunded_order["id"]),
                "payment_id": str(payment["id"]),
                "course_id": _optional_text(refunded_order.get("course_id")),
                "revoked_course_ids": revoked_course_ids,
            }
            await settlement_events_repo.mark_settlement_event_completed(
                ledger.idempotency_key,
                settlement_result=result_payload,
                status="revoked",
                order_id=str(refunded_order["id"]),
                payment_id=str(payment["id"]),
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    return AppleAppStoreNotificationSettlementResult(
        status="revoked",
        detail="apple_course_notification_revoked",
        entitlement_mutated=bool(revoked_course_ids),
        order_id=result_payload["order_id"],
        payment_id=result_payload["payment_id"],
        course_id=result_payload["course_id"],
    )


async def _claim_notification_settlement(
    identity: settlement_events_repo.PurchaseSettlementEventIdentity,
    notification: VerifiedAppStoreServerNotification,
) -> settlement_events_repo.PurchaseSettlementEventClaim:
    try:
        return await settlement_events_repo.claim_settlement_event(identity)
    except settlement_events_repo.PurchaseSettlementEventCollisionError as exc:
        error = await _fail_notification(
            notification,
            detail="apple_notification_settlement_fingerprint_mismatch",
        )
        raise error from exc


async def _complete_ignored_event(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    ledger: settlement_events_repo.PurchaseSettlementEventRecord,
    detail: str,
    conn: Any | None = None,
) -> AppleAppStoreNotificationSettlementResult:
    result_payload = {
        "status": "ignored",
        "detail": detail,
        "notification_uuid": notification.notification_uuid,
    }
    await settlement_events_repo.mark_settlement_event_completed(
        ledger.idempotency_key,
        settlement_result=result_payload,
        status="ignored_observational",
        conn=conn,
    )
    await apple_app_store_notifications.mark_notification_processing_status(
        provider_environment=notification.provider_environment,
        notification_uuid=notification.notification_uuid,
        processing_status="ignored",
        last_error=detail,
        product_key=context.product_key,
        provider_mapping_id=context.provider_mapping_id,
        conn=conn,
    )
    return AppleAppStoreNotificationSettlementResult(
        status="ignored",
        detail=detail,
    )


async def _mark_notification_ignored(
    notification: VerifiedAppStoreServerNotification,
    *,
    detail: str,
) -> AppleAppStoreNotificationSettlementResult:
    await apple_app_store_notifications.mark_notification_processing_status(
        provider_environment=notification.provider_environment,
        notification_uuid=notification.notification_uuid,
        processing_status="ignored",
        last_error=detail,
    )
    return AppleAppStoreNotificationSettlementResult(status="ignored", detail=detail)


async def _fail_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    detail: str,
    status_code: int = 409,
) -> AppleAppStoreNotificationSettlementError:
    await apple_app_store_notifications.mark_notification_processing_status(
        provider_environment=notification.provider_environment,
        notification_uuid=notification.notification_uuid,
        processing_status="failed",
        last_error=detail,
    )
    return AppleAppStoreNotificationSettlementError(detail, status_code=status_code)


async def _mark_ledger_failed_safely(idempotency_key: str, exc: Exception) -> None:
    try:
        await settlement_events_repo.mark_settlement_event_failed(
            idempotency_key,
            last_error=f"{type(exc).__name__}: {exc}",
        )
    except Exception:
        # Log any failure to mark settlement as failed while preserving the original exception.
        logger.warning(
            "apple notification ledger could not be marked failed "
            "idempotency_key=%s",
            idempotency_key,
            exc_info=True,
        )


def _verified_purchase_from_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    event_type: PurchaseEventType,
    active: bool,
) -> AppleStoreKitVerifiedPurchase:
    transaction = _required_transaction(notification)
    evidence_shape = NativeProviderEvidenceShape(
        provider=PurchaseProvider.apple_iap,
        platform=PurchasePlatform.ios,
        product_id=transaction.product_id,
        product_key=_required_context_text(context.product_key, "product_key"),
        provider_event_id=f"app_store_notification:{notification.notification_uuid}",
        provider_transaction_id=transaction.transaction_id,
        provider_original_transaction_id=transaction.original_transaction_id,
        event_type=event_type,
        raw_payload_reference=f"app-store-server-notification:{notification.notification_uuid}",
        settleable=active,
    )
    return AppleStoreKitVerifiedPurchase(
        evidence_shape=evidence_shape,
        transaction=AppleStoreKitTransaction(
            product_id=transaction.product_id,
            transaction_id=transaction.transaction_id,
            original_transaction_id=transaction.original_transaction_id,
            purchase_date=transaction.purchase_date or _event_timestamp(notification),
            expires_at=transaction.expires_at,
            cancellation_date=transaction.revocation_date,
        ),
        environment=transaction.provider_environment,
        bundle_id=transaction.bundle_id,
        receipt_status=APPLE_STOREKIT_RECEIPT_STATUS_OK
        if active
        else APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT,
        active=active,
        terminal_status=None if active else "revoked",
    )


def _purchase_evidence_from_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    event_type: PurchaseEventType,
) -> AppleIapPurchaseEvidence:
    transaction = _required_transaction(notification)
    return AppleIapPurchaseEvidence.model_validate(
        {
            "product_id": transaction.product_id,
            "transaction_id": transaction.transaction_id,
            "original_transaction_id": transaction.original_transaction_id,
            "app_account_token": (
                transaction.app_account_token
                or context.app_account_token
                or f"trusted-apple-notification:{context.user_id}"
            ),
            "signed_transaction_jws": "app-store-server-notification",
            "raw_payload_reference": (
                f"app-store-server-notification:{notification.notification_uuid}"
            ),
            "event_type": event_type.value,
        }
    )


def _product_mapping_from_context(
    notification: VerifiedAppStoreServerNotification,
    context: AppleNotificationSettlementContext,
) -> ProductMapping:
    return ProductMapping(
        product_key=_required_context_text(context.product_key, "product_key"),
        apple_product_id=_required_context_text(notification.product_id, "product_id"),
        amount_cents=context.amount_cents,
        currency=context.currency or "sek",
    )


def _canonical_notification_event(
    notification: VerifiedAppStoreServerNotification,
    *,
    context: AppleNotificationSettlementContext,
    event_type: PurchaseEventType,
) -> CanonicalPurchaseEvent:
    transaction = _required_transaction(notification)
    return CanonicalPurchaseEvent(
        provider=PurchaseProvider.apple_iap,
        provider_event_id=f"app_store_notification:{notification.notification_uuid}",
        provider_transaction_id=transaction.transaction_id,
        provider_original_transaction_id=transaction.original_transaction_id,
        product_key=_required_context_text(context.product_key, "product_key"),
        user_id=UUID(context.user_id),
        platform=PurchasePlatform.ios,
        event_type=event_type,
        event_timestamp=_event_timestamp(notification),
        raw_payload_reference=f"app-store-server-notification:{notification.notification_uuid}",
    )


def _replayed_result(
    record: settlement_events_repo.PurchaseSettlementEventRecord | None,
    *,
    detail: str,
) -> AppleAppStoreNotificationSettlementResult:
    payload = dict((record or object()).settlement_result or {}) if record else {}
    return AppleAppStoreNotificationSettlementResult(
        status="replayed",
        detail=str(payload.get("detail") or detail),
        replayed=True,
        order_id=_optional_text(payload.get("order_id")),
        payment_id=_optional_text(payload.get("payment_id")),
        membership_id=_optional_text(payload.get("membership_id")),
        course_id=_optional_text(payload.get("course_id")),
    )


def _membership_status_target(
    notification: VerifiedAppStoreServerNotification,
    existing: Mapping[str, Any],
) -> tuple[str, str, bool]:
    notification_type = _normalized_notification_type(notification)
    subtype = str(notification.subtype or "").strip().upper()
    expires_at = _expires_at(notification) or existing.get("expires_at")
    now = datetime.now(timezone.utc)

    if _is_revoke_or_refund(notification) or _has_revocation(notification):
        return "inactive", "revoked", False
    if notification_type == "EXPIRED":
        return "expired", "expired", False
    if notification_type == "DID_CHANGE_RENEWAL_STATUS":
        if subtype == "AUTO_RENEW_DISABLED":
            if expires_at is None:
                return "ignored", "ignored_observational", False
            return "canceled", "settled", bool(expires_at > now)
        if subtype == "AUTO_RENEW_ENABLED":
            if expires_at is not None and expires_at > now:
                return "active", "settled", True
            return "ignored", "ignored_observational", False
    if notification_type == "DID_FAIL_TO_RENEW":
        if expires_at is not None and expires_at > now:
            return "ignored", "ignored_observational", True
        return "past_due", "settled", False
    return "ignored", "ignored_observational", False


def _membership_status_event_type(
    notification: VerifiedAppStoreServerNotification,
) -> PurchaseEventType:
    notification_type = _normalized_notification_type(notification)
    if notification_type == "DID_FAIL_TO_RENEW":
        return PurchaseEventType.cancellation
    if notification_type == "DID_CHANGE_RENEWAL_STATUS":
        return PurchaseEventType.cancellation
    return PurchaseEventType.cancellation


def _apple_membership_matches(
    membership: Mapping[str, Any] | None,
    provider_subscription_id: str | None,
) -> bool:
    if membership is None or provider_subscription_id is None:
        return False
    if str(membership.get("provider") or "").strip() != PurchaseProvider.apple_iap.value:
        return False
    return (
        str(membership.get("provider_subscription_id") or "").strip()
        == str(provider_subscription_id).strip()
    )


def _notification_transaction_ids(
    notification: VerifiedAppStoreServerNotification,
) -> list[str]:
    values = [
        notification.transaction_id,
        notification.original_transaction_id,
    ]
    normalized: list[str] = []
    for value in values:
        text = _optional_text(value)
        if text is not None and text not in normalized:
            normalized.append(text)
    return normalized


def _required_transaction(
    notification: VerifiedAppStoreServerNotification,
) -> AppleVerifiedTransactionJWS:
    if notification.transaction is None:
        raise AppleAppStoreNotificationSettlementError(
            "apple_notification_transaction_missing",
            status_code=409,
        )
    return notification.transaction


def _normalized_notification_type(
    notification: VerifiedAppStoreServerNotification,
) -> str:
    return str(notification.notification_type or "").strip().upper()


def _is_terminal_membership_notification(
    notification: VerifiedAppStoreServerNotification,
) -> bool:
    return (
        _normalized_notification_type(notification) in TERMINAL_NOTIFICATION_TYPES
        or _has_revocation(notification)
    )


def _is_revoke_or_refund(notification: VerifiedAppStoreServerNotification) -> bool:
    return _normalized_notification_type(notification) in {"REFUND", "REVOKE"}


def _has_revocation(notification: VerifiedAppStoreServerNotification) -> bool:
    return (
        notification.transaction is not None
        and notification.transaction.revocation_date is not None
    )


def _expires_at(notification: VerifiedAppStoreServerNotification) -> datetime | None:
    return notification.transaction.expires_at if notification.transaction else None


def _terminal_time(notification: VerifiedAppStoreServerNotification) -> datetime:
    transaction = notification.transaction
    return (
        (transaction.revocation_date if transaction else None)
        or _expires_at(notification)
        or notification.signed_date
        or datetime.now(timezone.utc)
    )


def _provider_subscription_id(
    notification: VerifiedAppStoreServerNotification,
) -> str | None:
    transaction = notification.transaction
    if transaction is None:
        return None
    return transaction.original_transaction_id or transaction.transaction_id


def _event_timestamp(notification: VerifiedAppStoreServerNotification) -> datetime:
    transaction = notification.transaction
    return (
        (transaction.purchase_date if transaction else None)
        or notification.signed_date
        or datetime.now(timezone.utc)
    )


def _product_kind_from_key(product_key: str) -> ProductKind:
    normalized = str(product_key or "").strip()
    if normalized.startswith("membership:"):
        return "membership"
    parts = normalized.split(":")
    if len(parts) == 3 and parts[0] == "course" and parts[2] == "purchase":
        return "course"
    return "unsupported"


def _store_product_type_for_key(product_key: str) -> str:
    kind = _product_kind_from_key(product_key)
    if kind == "membership":
        return "auto_renewable_subscription"
    if kind == "course":
        return "non_consumable"
    return "unknown"


def _required_context_text(value: Any, field_name: str) -> str:
    normalized = _optional_text(value)
    if normalized is None:
        raise AppleAppStoreNotificationSettlementError(
            f"apple_notification_{field_name}_missing",
            status_code=409,
        )
    return normalized


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


__all__ = [
    "AppleAppStoreNotificationSettlementError",
    "AppleAppStoreNotificationSettlementResult",
    "AppleNotificationSettlementContext",
    "process_app_store_server_notification",
    "resolve_trusted_notification_context",
]
