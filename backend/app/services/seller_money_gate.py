
from datetime import datetime, timezone

from ..repositories import pro as repo
from ..utils.membership_status import is_membership_row_active

OPERATIONS = ("paid_booking", "charge", "transfer", "payout")
PRO_REASONS = ("account_inactive", "teacher_excluded", "pro_suspended", "family_credential_revoked",
               "pro_not_active", "no_family_right", "membership_inactive", "unknown")
SELLER_TERMS_RATIFIED = False
MONEY_DELIVERY_OPEN = False
READINESS_READER = None
TAX_STATUS_READER = None  # async (conn, binding) -> status, source_ref and observed_at
SELLER_TERMS_READER = None  # async (conn, subject_id, mode, at) -> "accepted" | "not_accepted" | "unavailable"


async def _default_readiness_reader(conn, binding):
    from . import connect_account_service

    return await connect_account_service.gate_readiness_term(conn, binding)


async def _default_seller_terms_reader(conn, subject_id, mode, at):
    from . import terms_facts_service

    state, _ = await terms_facts_service.seller_terms_term(conn, subject_id, mode, at)
    return state


async def _default_tax_status_reader(conn, binding):
    from . import connect_account_service

    return await connect_account_service.gate_tax_status_term(conn, binding)


def _check(condition, reason):
    if not condition:
        return {"result": "denied", "owner": "pro", "reason": reason}
    return None


async def pro_seller_right_gate(conn, subject_id, course_family_id, at, operation):
    if operation not in OPERATIONS:
        raise ValueError("unknown_operation")
    if not isinstance(at, datetime) or at.tzinfo is None:
        raise ValueError("gate_instant_required")
    subject_id, course_family_id = str(subject_id), str(course_family_id)
    try:
        subject = await repo.subject(conn, subject_id)
        if denial := _check(subject is not None and subject["deletion_state"] == "active", "account_inactive"):
            return denial
        stored = await repo.stored_status(conn, subject_id)
        if subject["role"] == "teacher":
            from .pro_service import persisting_suspension
            if stored == "suspended" or persisting_suspension(await repo.decisions(conn, subject_id)) is not None:
                return {"result": "denied", "owner": "pro", "reason": "pro_suspended"}
            return {"result": "allowed"}

        if denial := _check(stored != "suspended", "pro_suspended"):
            return denial
        latest = await repo.latest_family_credential(conn, subject_id, course_family_id)
        active_credential = latest is not None and latest["status"] == "active"
        if denial := _check(active_credential or latest is None or latest["status"] != "revoked", "family_credential_revoked"):
            return denial
        if denial := _check(stored == "active", "pro_not_active"):
            return denial
        right = await repo.live_right(conn, subject_id, course_family_id)
        grounded = right is not None and active_credential and str(right["credential_id"]) == str(latest["id"])
        if denial := _check(active_credential and grounded, "no_family_right"):
            return denial
        membership = await repo.membership(conn, subject_id)
        if denial := _check(is_membership_row_active(membership, now=at), "membership_inactive"):
            return denial
        return {"result": "allowed"}
    except Exception:
        # Deny access when the required fact cannot be read.
        return {"result": "denied", "owner": "pro", "reason": "unknown"}


async def seller_money_gate(conn, subject_id, course_family_id, at, operation, *, booking_id=None):
    decision = await _operation_gate(conn, subject_id, course_family_id, at, operation, booking_id)
    if decision["result"] == "allowed" and operation in ("paid_booking", "transfer"):
        return await _operation_gate(conn, subject_id, course_family_id, at, "payout", booking_id)
    return decision


async def _operation_gate(conn, subject_id, course_family_id, at, operation, booking_id=None):
    decision = await pro_seller_right_gate(conn, subject_id, course_family_id, at, operation)
    if decision["result"] != "allowed":
        return decision
    try:
        from . import connect_provider_adapter
        binding = await repo.latest_seller_binding(conn, subject_id, mode=connect_provider_adapter.server_mode())
    except Exception:
        return {"result": "denied", "owner": "connect", "reason": "account_readiness_unknown"}
    if binding is None:
        return {"result": "denied", "owner": "connect", "reason": "account_missing"}
    if binding["closed_at"] is not None:
        return {"result": "denied", "owner": "connect", "reason": "account_closed"}
    readiness = "unknown"
    try:
        readiness = await (READINESS_READER or _default_readiness_reader)(conn, binding)
    except Exception:
        readiness = "unknown"
    if readiness == "unknown":
        return {"result": "denied", "owner": "connect", "reason": "account_readiness_unknown"}
    if readiness != "ready":
        return {"result": "denied", "owner": "connect", "reason": "account_not_ready"}
    if booking_id is not None and operation in ("transfer", "payout") and binding["mode"] == "test":
        try:
            receipt = await repo.one(conn, """
                select a.id from app.dpp_paid_booking b
                join app.dpp_price_snapshot s using (reservation_id)
                join app.dpp_seller_terms_acceptances a
                  on a.id::text=s.terms_ref and a.seller=s.seller and a.mode=s.mode
                 and a.id::text=s.seller_status_ref and a.accepted_at<=s.frozen_at
                where b.id=%s and s.seller=%s and s.family_id is not distinct from %s::uuid and s.mode=%s
                """, (booking_id, subject_id, None if course_family_id is None else str(course_family_id), binding["mode"]))
        except Exception:
            receipt = None
        if receipt is None:
            return {"result": "denied", "owner": "connect", "reason": "seller_terms_unknown"}
    elif not SELLER_TERMS_RATIFIED:
        return {"result": "denied", "owner": "connect", "reason": "seller_terms_unavailable"}
    else:
        try:
            terms = await (SELLER_TERMS_READER or _default_seller_terms_reader)(conn, subject_id, binding["mode"], at)
        except Exception:
            terms = "unknown"
        if terms == "unavailable":
            return {"result": "denied", "owner": "connect", "reason": "seller_terms_unavailable"}
        if terms == "not_accepted":
            return {"result": "denied", "owner": "connect", "reason": "seller_terms_not_accepted"}
        if terms != "accepted":
            return {"result": "denied", "owner": "connect", "reason": "seller_terms_unknown"}
    if not MONEY_DELIVERY_OPEN:
        return {"result": "denied", "owner": "money", "reason": "money_delivery_not_open"}
    if operation == "payout":
        # Require the source's observation from this read, even on retries of old jobs.
        read_started = datetime.now(timezone.utc)
        try:
            observation = await (TAX_STATUS_READER or _default_tax_status_reader)(conn, binding)
            tax = observation["value"]
            observed_at = observation["observed_at"]
            if not observation["source_ref"] or not read_started <= observed_at <= datetime.now(timezone.utc):
                tax = "unknown"
        except Exception:
            tax = "unknown"
        if tax == "unknown":
            return {"result": "denied", "owner": "money", "reason": "tax_id_unknown"}
        if tax != "verified":
            return {"result": "denied", "owner": "money", "reason": "tax_id_not_verified"}
    return {"result": "allowed"}


async def run_money_operation(conn, subject_id, course_family_id, operation, create_call, *, at=None, booking_id=None):
    decision = await seller_money_gate(conn, subject_id, course_family_id, at or datetime.now(timezone.utc), operation, booking_id=booking_id)
    if decision["result"] != "allowed":
        return decision, None
    return decision, await create_call()
