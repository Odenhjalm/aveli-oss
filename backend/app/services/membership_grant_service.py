from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from ..repositories import membership_support as membership_support_repo
from ..repositories import memberships as memberships_repo
from .onboarding_state import sync_onboarding_state

_NON_PURCHASE_SOURCES = {"coupon", "referral"}
_DELIVERY_ID_FIELDS = ("referral_id", "idempotency_key", "trace_run_id", "operator_key")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _delivery_identity(
    audit_info: Mapping[str, Any],
    effective_at: datetime | None,
    expires_at: datetime | None,
) -> dict[str, str]:
    # Derive identity from the delivery because the membership row can change.
    for field in _DELIVERY_ID_FIELDS:
        value = str(audit_info.get(field) or "").strip()
        if value:
            return {field: value}
    if effective_at is None or expires_at is None:
        raise ValueError("membership duration requires an existing delivery identity or period")
    return {"effective_at": effective_at.isoformat(), "expires_at": expires_at.isoformat()}


def _has_deferrable_subscription(membership: Mapping[str, Any]) -> bool:
    from . import subscription_service

    return bool(
        subscription_service._canonical_membership_provider(membership) == "stripe"
        and str(membership.get("provider_subscription_id") or "").strip()
        and str(membership.get("status") or "").strip().lower() == "active"
        and membership.get("canceled_at") is None
        and membership.get("ended_at") is None
    )


@dataclass(frozen=True)
class MembershipTimeApplication:
    """Calculate how the granted period affects the current membership and its end date."""

    granted_end: datetime
    defer_billing: bool
    time_application: str
    previous_end: datetime | None


def resolve_membership_time_application(
    membership_before: Mapping[str, Any] | None,
    *,
    original_start: datetime,
    original_end: datetime,
    preserve_period: bool = False,
    now: datetime | None = None,
) -> MembershipTimeApplication:
    row = membership_before or {}
    current_end = memberships_repo._as_datetime(row.get("expires_at"))
    if current_end is not None:
        # Keep a one-day credit fixed across daylight saving transitions.
        current_end = current_end.astimezone(timezone.utc)
    if row and str(row.get("status") or "").lower() == "active" and current_end is None:
        raise ValueError("finite grant onto unlimited membership requires an explicit decision")
    defer_billing = _has_deferrable_subscription(row) and not preserve_period
    granted_end = original_end
    if not defer_billing and not preserve_period:
        moment = now or _utc_now()
        granted_end = max(moment, current_end or moment) + (original_end - original_start)
    return MembershipTimeApplication(
        granted_end=granted_end,
        defer_billing=defer_billing,
        time_application=(
            "fixed_period" if preserve_period
            else "billing_deferral" if defer_billing
            else "additive_duration"
        ),
        previous_end=current_end,
    )


async def grant_non_purchase_membership(
    *,
    user_id: str,
    source: str,
    effective_at: datetime | None,
    expires_at: datetime | None,
    audit_step: str,
    audit_info: dict[str, Any] | None = None,
    preserve_period: bool = False,
) -> dict[str, Any]:
    normalized_source = str(source or "").strip().lower()
    if normalized_source not in _NON_PURCHASE_SOURCES:
        raise ValueError("grant_non_purchase_membership requires canonical non-purchase source")
    if normalized_source == "referral" and expires_at is None:
        raise ValueError("referral membership grants require expires_at")
    original_start = memberships_repo._as_datetime(effective_at)
    original_end = memberships_repo._as_datetime(expires_at)
    if original_start is not None:
        original_start = original_start.astimezone(timezone.utc)
    if original_end is not None:
        original_end = original_end.astimezone(timezone.utc)
    info = dict(audit_info or {})
    identity = _delivery_identity(info, original_start, original_end)
    applied = False
    defer_billing_until: datetime | None = None

    # Lock the user, check delivery, update membership and log the grant atomically.
    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        membership_before_grant = await memberships_repo.get_membership(user_id, conn=conn)
        before = membership_before_grant or {}
        duplicate = await membership_support_repo.has_membership_grant(
            user_id=user_id, source=normalized_source, identity=identity, conn=conn,
        )
        if duplicate:
            if not membership_before_grant:
                raise RuntimeError("recorded membership delivery has no current membership row")
            membership = dict(membership_before_grant)
        else:
            if original_start is None or original_end is None or original_end <= original_start:
                raise ValueError("membership duration requires a positive finite period")
            application = resolve_membership_time_application(
                before,
                original_start=original_start,
                original_end=original_end,
                preserve_period=preserve_period,
            )
            current_end = application.previous_end
            if application.defer_billing:
                defer_billing_until = original_end
            granted_end = application.granted_end

            # Preserve cancellation of recurring payments when applying a gift.
            from . import subscription_service

            stripe_reference = bool(
                before
                and subscription_service._canonical_membership_provider(before) == "stripe"
                and before.get("provider_subscription_id")
            )
            stopped_subscription = bool(
                stripe_reference
                and (
                    str(before.get("status") or "").lower() == "canceled"
                    or before.get("canceled_at") is not None
                    or before.get("ended_at") is not None
                )
            )
            if stripe_reference and not _has_deferrable_subscription(before) and not stopped_subscription:
                raise ValueError("unclear subscription lifecycle requires an explicit decision")
            granted_status = (
                "canceled"
                if str(before.get("status") or "").lower() == "canceled" or stopped_subscription
                else "active"
            )
            membership = await memberships_repo.upsert_membership_record(
                user_id, status=granted_status, effective_at=original_start,
                expires_at=granted_end, canceled_at=before.get("canceled_at"),
                ended_at=before.get("ended_at"), source=normalized_source, conn=conn,
            )
            resulting_end = memberships_repo._as_datetime(membership.get("expires_at"))
            await membership_support_repo.insert_billing_log(
                user_id=user_id, step=audit_step,
                info={
                    **info, **identity,
                    "source": normalized_source,
                    "membership_id": str(membership.get("membership_id") or ""),
                    "effective_at": original_start.isoformat(),
                    "expires_at": original_end.isoformat(),
                    "granted_expires_at": resulting_end.isoformat() if resulting_end else None,
                    "previous_expires_at": current_end.isoformat() if current_end else None,
                    "time_application": application.time_application,
                },
                conn=conn,
            )
            applied = True

    # Choose the outcome from the previous row. A Stripe failure cannot also extend the membership.
    if applied and defer_billing_until is not None:
        from . import subscription_service

        await subscription_service.defer_membership_billing_until(
            user_id, defer_billing_until, membership_before_grant=membership_before_grant,
        )
    await sync_onboarding_state(user_id)
    return membership


async def expire_membership_for_trace_cleanup(
    *,
    user_id: str,
    membership_id: str,
    audit_step: str,
    audit_info: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    existing = await memberships_repo.get_membership(user_id)
    if existing is None:
        return None
    existing_membership_id = str(existing.get("membership_id") or "")
    if existing_membership_id != str(membership_id):
        raise ValueError("trace membership cleanup refused membership identity mismatch")

    cleanup_time = now or datetime.now(timezone.utc)
    membership = await memberships_repo.upsert_membership_record(
        user_id,
        # Allow the membership to end when the gift itself expires.
        allow_downgrade=True,
        status="expired",
        effective_at=existing.get("effective_at"),
        expires_at=cleanup_time,
        canceled_at=cleanup_time,
        ended_at=cleanup_time,
        source=str(existing.get("source") or ""),
    )
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step=audit_step,
        info={
            "membership_id": existing_membership_id,
            "expired_at": cleanup_time.isoformat(),
            **(audit_info or {}),
        },
    )
    await sync_onboarding_state(user_id)
    return membership


__all__ = [
    "MembershipTimeApplication",
    "grant_non_purchase_membership",
    "expire_membership_for_trace_cleanup",
    "resolve_membership_time_application",
]
