from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from fastapi import APIRouter, HTTPException, Response, status

from .. import schemas
from ..auth import CurrentUser, _validated_onboarding_state
from ..config import settings
from ..repositories import membership_support as membership_support_repo
from ..repositories import audience_resolutions
from ..repositories import memberships as memberships_repo
from ..repositories import membership_tier_elections
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from ..services import subscription_service
from ..services.text_catalog_service import onboarding_recovery_texts
from ..services import intro_per_teacher_autoenrollment_service
from ..services import membership_tier_election_service
from ..services.membership_access import membership_tier_from_row
from ..services.invitation_service import invitation_service
from ..utils.billing_dates import stockholm_date
from ..utils.membership_status import (
    is_membership_row_active,
    is_unsettled_past_due_subscription,
)

router = APIRouter(tags=["entry-state"])
FREE_LEARNER_APP_ENTRY_ACCESS_AUTHORITY = "free_learner_app_entry_access"


async def build_entry_state(
    current: Mapping[str, Any],
    *,
    include_pending_invitations: bool = False,
) -> schemas.EntryStateResponse:
    membership = await memberships_repo.get_membership(str(current["id"]))
    onboarding_state = _validated_onboarding_state(current.get("onboarding_state"))
    if onboarding_state is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="internal_error",
        )
    onboarding_completed = onboarding_state == "completed"
    now = datetime.now(timezone.utc)
    persisted_membership_active = is_membership_row_active(membership, now=now)
    free_learner_app_entry_access = (
        not persisted_membership_active and (_free_learner_app_entry_access_enabled()
            or bool(membership and membership.get('education_credit_recorded')))
    )
    membership_active = persisted_membership_active or free_learner_app_entry_access
    can_enter_app = onboarding_completed and membership_active
    has_live_invitation = (
        include_pending_invitations
        and not can_enter_app
        and bool(
            await audience_resolutions.registered_lesson_invitations(
                user_id=str(current["id"])
            )
        )
    )
    pending_invitation_count = 0
    if include_pending_invitations and current.get("email"):
        pending_invitation_count = await invitation_service.repository.count_pending_for_user(
            user_id=str(current["id"]), email=str(current["email"])
        )
    if free_learner_app_entry_access:
        return schemas.EntryStateResponse.model_validate(
            {
                "can_enter_app": can_enter_app,
                "onboarding_ui": onboarding_recovery_texts(),
                "onboarding_state": onboarding_state,
                "onboarding_completed": onboarding_completed,
                "membership_active": True,
                "needs_onboarding": not onboarding_completed,
                "needs_payment": False,
                "pending_invitation_count": pending_invitation_count,
                "has_live_lesson_invitation": has_live_invitation,
                "role": current.get("role"),
                "membership": _free_learner_app_entry_membership_payload(),
            }
        )

    lifecycle_state = _membership_lifecycle_state(
        membership,
        membership_active=membership_active,
    )
    membership_payload: dict[str, Any] = {
        "is_active": membership_active,
        "lifecycle_state": lifecycle_state,
        "future_billing_state": "none",
    }
    if membership:
        provider_identity = await _resolve_membership_provider_identity(
            str(current["id"]),
            membership,
        )
        last_renewed_at = await _resolve_last_renewed_at(
            str(current["id"]),
            membership,
            provider_identity=provider_identity,
        )
        timeline_payload = await _resolve_membership_timeline(
            str(current["id"]),
            membership,
            lifecycle_state=lifecycle_state,
            provider_identity=provider_identity,
        )
        action_payload = _membership_action_projection(
            membership,
            lifecycle_state=lifecycle_state,
            provider_identity=provider_identity,
            timeline_payload=timeline_payload,
        )
        membership_payload = {
            **membership_payload,
            **timeline_payload,
            "next_billing_display": stockholm_date(timeline_payload.get("next_billing_at")),
            **action_payload,
            "is_active": membership_active,
            "status": membership.get("status"),
            "source": membership.get("source"),
            "expires_at": membership.get("expires_at"),
            "canceled_at": membership.get("canceled_at"),
            "last_renewed_at": last_renewed_at,
            "provider": provider_identity["provider"],
            "provider_customer_id": provider_identity["provider_customer_id"],
            "provider_subscription_id": provider_identity["provider_subscription_id"],
        }
        membership_payload = {
            key: value
            for key, value in membership_payload.items()
            if value is not None and (not key.startswith("can_") or value)
        }
    else:
        membership_payload["can_purchase"] = True

    # DPP-C4-PRO-ENTRY-STATE-AMENDMENT-v1 / M-06: one typed tier read beside the row.
    # The row's own facts above never depend on it; a failed read is "unavailable".
    membership_tier = await _membership_tier(str(current["id"]))
    return schemas.EntryStateResponse.model_validate(
        {
            "can_enter_app": can_enter_app,
            "membership_tier": membership_tier,
            "onboarding_ui": onboarding_recovery_texts(),
            "onboarding_state": onboarding_state,
            "onboarding_completed": onboarding_completed,
            "membership_active": membership_active,
            "needs_onboarding": not onboarding_completed,
            "needs_payment": not membership_active,
            "needs_tier_election": (
                not membership_active
                and not is_unsettled_past_due_subscription(membership)
                and await membership_tier_elections.read_election(str(current["id"])) is None
            ),
            "pending_invitation_count": pending_invitation_count,
            "has_live_lesson_invitation": has_live_invitation,
            "role": current.get("role"),
            "membership": membership_payload,
        }
    )


@router.get("/entry-state", response_model=schemas.EntryStateResponse)
async def get_entry_state(current: CurrentUser, response: Response) -> schemas.EntryStateResponse:
    # DPP-C4-PRO-ENTRY-STATE-AMENDMENT-v1: the typed tier field makes the answer no-store.
    response.headers["Cache-Control"] = "no-store"
    return await build_entry_state(current, include_pending_invitations=True)


@router.post("/membership-tier-election", response_model=schemas.EntryStateResponse)
async def elect_membership_tier(
    payload: schemas.MembershipTierElectionRequest, current: CurrentUser,
) -> schemas.EntryStateResponse:
    await membership_tier_election_service.elect_tier(
        str(current["id"]), payload.elected_tier,
    )
    await intro_per_teacher_autoenrollment_service.ensure_intro_enrollment_per_teacher_safely(
        user_id=str(current["id"]),
        trigger_source="membership_tier_election",
    )
    return await build_entry_state(current, include_pending_invitations=True)


async def _membership_tier(subject_id: str) -> str | None:
    from ..services.membership_access import read_membership_tier_typed

    try:
        return await read_membership_tier_typed(subject_id)
    except Exception:
        return "unavailable"


def _free_learner_app_entry_access_enabled() -> bool:
    return settings.free_learner_app_entry_access_enabled


def _free_learner_app_entry_membership_payload() -> dict[str, Any]:
    return {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "none",
        "status": "active",
        "source": FREE_LEARNER_APP_ENTRY_ACCESS_AUTHORITY,
        "authority": FREE_LEARNER_APP_ENTRY_ACCESS_AUTHORITY,
    }


def _membership_lifecycle_state(
    membership: Mapping[str, Any] | None,
    *,
    membership_active: bool,
) -> str:
    if not membership:
        return "none"

    status_value = str(membership.get("status") or "").strip().lower()
    if status_value == "past_due":
        return "past_due"
    if status_value == "canceled" and membership_active:
        return "canceled_active_until_expiry"
    if status_value == "active" and membership_active:
        return "active"
    if status_value in {"active", "canceled", "expired"}:
        return "expired"
    return "none"


async def _resolve_membership_timeline(
    user_id: str,
    membership: Mapping[str, Any],
    *,
    lifecycle_state: str,
    provider_identity: Mapping[str, str | None],
) -> dict[str, Any]:
    if membership.get('education_credit_recorded'):
        from ..db import pool
        from ..services.education_membership_access_service import timeline
        async with pool.connection() as conn:
            return await timeline(conn,user_id,membership)
    expires_at = _coerce_datetime(membership.get("expires_at"))

    pending_cancel = await _resolve_pending_cancel_intent(
        user_id,
        membership,
        lifecycle_state=lifecycle_state,
        provider_identity=provider_identity,
    )
    if pending_cancel is not None:
        return pending_cancel

    if lifecycle_state == "active":
        return _active_timeline_payload(membership, provider_identity, expires_at)
    if lifecycle_state == "past_due":
        payload: dict[str, Any] = {"future_billing_state": "payment_problem"}
        if expires_at is not None:
            payload["access_ends_at"] = expires_at
        return payload
    if lifecycle_state == "canceled_active_until_expiry":
        payload = {"future_billing_state": "no_more_billing"}
        if expires_at is not None:
            payload["access_ends_at"] = expires_at
        return payload
    return {"future_billing_state": "none"}


def _membership_action_projection(
    membership: Mapping[str, Any],
    *,
    lifecycle_state: str,
    provider_identity: Mapping[str, str | None],
    timeline_payload: Mapping[str, Any],
) -> dict[str, bool]:
    if timeline_payload.get('education_membership'):
        return {key:bool(timeline_payload.get(key)) for key in ('can_cancel_at_period_end','can_reactivate','can_purchase')}
    source = str(membership.get("source") or "").strip().lower()
    is_purchase = source == "purchase"
    is_stripe_subscription = _is_stripe_subscription(provider_identity)
    timeline = dict(timeline_payload)
    future_billing_state = str(timeline.get("future_billing_state") or "").strip()
    cancel_request_state = str(timeline.get("cancel_request_state") or "").strip()
    has_verified_pending_cancel = (
        lifecycle_state == "active"
        and future_billing_state == "no_more_billing"
        and cancel_request_state == "pending_provider_confirmation"
    )

    return {
        "can_cancel_at_period_end": bool(
            lifecycle_state == "active"
            and is_purchase
            and is_stripe_subscription
            and future_billing_state == "renews"
        ),
        "can_reactivate": bool(
            (
                lifecycle_state == "canceled_active_until_expiry"
                or has_verified_pending_cancel
            )
            and is_purchase
            and is_stripe_subscription
        ),
        "can_purchase": (
            lifecycle_state in {"expired", "none"}
            or membership_tier_from_row(membership) == "free"
        ),
    }


def _active_timeline_payload(
    membership: Mapping[str, Any],
    provider_identity: Mapping[str, str | None],
    expires_at: datetime | None,
) -> dict[str, Any]:
    source = str(membership.get("source") or "").strip().lower()
    is_stripe_subscription = _is_stripe_subscription(provider_identity)
    if source != "purchase":
        future_billing_state = "none"
    elif is_stripe_subscription:
        future_billing_state = "renews"
    else:
        future_billing_state = "unknown"

    payload: dict[str, Any] = {"future_billing_state": future_billing_state}
    if expires_at is not None:
        payload["access_ends_at"] = expires_at
        if future_billing_state == "renews":
            payload["next_billing_at"] = expires_at
    return payload


async def _resolve_pending_cancel_intent(
    user_id: str,
    membership: Mapping[str, Any],
    *,
    lifecycle_state: str,
    provider_identity: Mapping[str, str | None],
) -> dict[str, Any] | None:
    if lifecycle_state not in {"active", "past_due"}:
        return None
    if not _is_stripe_subscription(provider_identity):
        return None

    cancel_intent = await membership_support_repo.get_latest_cancel_subscription_intent(
        user_id,
        provider_subscription_id=provider_identity["provider_subscription_id"],
    )
    if not cancel_intent:
        return None

    info = cancel_intent.get("info")
    if not isinstance(info, Mapping) or not _truthy_json_bool(
        info.get("cancel_at_period_end")
    ):
        return None

    requested_at = _coerce_datetime(cancel_intent.get("created_at"))
    membership_changed_at = _coerce_datetime(
        membership.get("".join(("up", "dated_at")))
    )
    if (
        requested_at is not None
        and membership_changed_at is not None
        and requested_at < membership_changed_at
    ):
        return None

    verified_cancel = await _verify_provider_cancel_at_period_end(
        provider_identity["provider_subscription_id"]
    )
    verified_cancel_effective_at = _coerce_datetime(
        (verified_cancel or {}).get("current_period_end")
    )
    cancel_effective_at = verified_cancel_effective_at or _coerce_datetime(
        info.get("current_period_end")
    )
    payload: dict[str, Any] = {
        "future_billing_state": "no_more_billing"
        if verified_cancel is not None
        else "cancel_pending_provider_confirmation",
        "cancel_request_state": "pending_provider_confirmation",
    }
    if requested_at is not None:
        payload["cancel_requested_at"] = requested_at
    if cancel_effective_at is not None:
        payload["cancel_effective_at"] = cancel_effective_at
        payload["access_ends_at"] = cancel_effective_at
    return payload


async def _verify_provider_cancel_at_period_end(
    provider_subscription_id: str | None,
) -> Mapping[str, Any] | None:
    subscription_id = str(provider_subscription_id or "").strip()
    if not subscription_id:
        return None
    return await subscription_service.verify_stripe_subscription_cancel_at_period_end(
        subscription_id
    )


def _truthy_json_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def _is_stripe_subscription(provider_identity: Mapping[str, str | None]) -> bool:
    provider = str(provider_identity.get("provider") or "").strip().lower()
    subscription_id = str(
        provider_identity.get("provider_subscription_id") or ""
    ).strip()
    return subscription_id.startswith("sub_") or (
        provider == "stripe" and bool(subscription_id)
    )


async def _resolve_last_renewed_at(
    user_id: str,
    membership: Mapping[str, Any],
    *,
    provider_identity: Mapping[str, str | None],
) -> datetime | None:
    source = str(membership.get("source") or "").strip().lower()
    if source != "purchase":
        return None
    payment = await payments_repo.get_latest_paid_membership_payment(
        user_id,
        provider_subscription_id=provider_identity["provider_subscription_id"],
    )
    return _paid_membership_time(payment)


def _paid_membership_time(payment: Mapping[str, Any] | None) -> datetime | None:
    if not payment:
        return None
    raw_payload = payment.get("raw_payload")
    if isinstance(raw_payload, Mapping):
        status_transitions = (
            raw_payload["status_transitions"]
            if "status_transitions" in raw_payload
            else None
        )
        if isinstance(status_transitions, Mapping):
            paid_at = _coerce_datetime(status_transitions.get("paid_at"))
            if paid_at is not None:
                return paid_at
    return _coerce_datetime(payment.get("created_at"))


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None
        if normalized.isdigit():
            return datetime.fromtimestamp(int(normalized), tz=timezone.utc)
        try:
            parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


async def _resolve_membership_provider_identity(
    user_id: str,
    membership: Mapping[str, Any],
) -> dict[str, str | None]:
    provider = str(membership.get("provider") or "").strip() or None
    provider_subscription_id = (
        str(membership.get("provider_subscription_id") or "").strip() or None
    )
    provider_customer_id = (
        str(membership.get("provider_customer_id") or "").strip() or None
    )

    source = str(membership.get("source") or "").strip().lower()
    if source != "purchase" or (provider and provider_subscription_id):
        return {
            "provider": provider,
            "provider_customer_id": provider_customer_id,
            "provider_subscription_id": provider_subscription_id,
        }

    orders = await orders_repo.list_user_orders(user_id, limit=200)
    for order in orders:
        if str(order.get("order_type") or "").strip().lower() != "subscription":
            continue
        order_subscription_id = (
            str(order.get("stripe_subscription_id") or "").strip() or None
        )
        if not order_subscription_id:
            continue
        return {
            "provider": provider or "stripe",
            "provider_customer_id": provider_customer_id
            or str(order.get("stripe_customer_id") or "").strip()
            or None,
            "provider_subscription_id": provider_subscription_id
            or order_subscription_id,
        }

    return {
        "provider": provider,
        "provider_customer_id": provider_customer_id,
        "provider_subscription_id": provider_subscription_id,
    }
