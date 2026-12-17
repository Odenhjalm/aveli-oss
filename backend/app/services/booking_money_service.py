
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from psycopg import errors as pg_errors

from ..repositories import pro as repo
from .teacher_session_service import SessionError

logger = logging.getLogger(__name__)
BOOKING_MONEY_LIT = False

FREE_CANCEL_BEFORE = timedelta(hours=24)
RELEASE_TIMER = timedelta(hours=72)
WITHDRAWAL_PERIOD = timedelta(hours=14 * 24)
CASE_ESCALATION = timedelta(hours=14 * 24)
CASE_REFUND = timedelta(hours=21 * 24)
PAYMENT_REFUND_CAP = timedelta(hours=75 * 24)
REASONS = ("not_held", "cut_short", "other")
NOTE_MAX = 500
MAX_REFUND_ATTEMPTS = 8
MAX_TRANSFER_ATTEMPTS = 8
BLOCKED_AFTER = timedelta(hours=14 * 24)
OBJECTION_AFTER_TRANSFER = timedelta(hours=54 * 24)
MAX_REVERSAL_ATTEMPTS = 8
DEBT_RETRY = timedelta(hours=24)
PAYOUT_READ_EVERY = timedelta(hours=6)
REVERSAL_BASES = ("objection_upheld", "objection_auto_refund", "buyer_withdrew", "error_recovery")
ERROR_REASONS = ("duplicate_payment", "wrong_amount", "wrong_booking", "operator_error")
CASE_CLOSURES = ("objection_withdrawn", "objection_upheld", "objection_rejected", "objection_auto_refund", "objection_superseded")
REFUND_BASES = ("buyer_cancelled", "seller_cancelled", "seller_not_held", "buyer_withdrew", "objection_upheld", "objection_auto_refund",
                "blocked_case_decision", "error_recovery")
GRANT_READER = None     # async (conn, reviewer_id) -> grant row or None; tests may override
CIRCLE_READER = None    # async (conn, subject_id) -> set of teacher ids; tests may override
PROVIDER_FACTORY = None  # tests inject a fake refund provider
ESCALATION_READER = None  # async (conn, actor_id) -> bool; tests may override


_BOOKING_SQL = """
select b.id as booking_id, b.reservation_id, s.mode, s.buyer, s.seller, s.family_id, s.start_at, s.end_at, s.gross_ore,
       s.seller_ore, p.transfer_group, c.verified_at, c.charge_ref, ta.status_declaration as seller_status
from app.dpp_paid_booking b
join app.dpp_price_snapshot s using (reservation_id)
join app.dpp_verified_charge c using (reservation_id)
join app.dpp_session_payment p on p.reservation_id = b.reservation_id and p.mode = s.mode
left join app.dpp_seller_terms_acceptances ta on ta.id::text = s.terms_ref and ta.seller = s.seller
where b.reservation_id = %s
"""


async def _facts(conn, reservation_id, *, lock: bool = False) -> dict:
    try:
        rid = str(UUID(str(reservation_id)))
    except (ValueError, TypeError):
        raise SessionError("not_found", 404)
    row = await repo.one(conn, _BOOKING_SQL, (rid,))
    if row is None:
        raise SessionError("not_found", 404)
    if lock:
        await conn.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
        row = await repo.one(conn, _BOOKING_SQL + " for update of b", (rid,))
    booking = str(row["booking_id"])
    events = await repo.many(conn, "select * from app.dpp_booking_money_events where booking_id=%s order by recorded_at, id", (booking,))
    request = await repo.one(conn, "select * from app.dpp_refund_requests where booking_id=%s", (booking,))
    refund = await repo.one(conn, "select amount_ore, booked_on from app.dpp_booking_adjustment where booking_id=%s and event_kind='refund'", (booking,))
    attempt = await repo.one(conn, "select outcome, attempted_at from app.dpp_refund_attempts where booking_id=%s order by attempt_no desc limit 1", (booking,))
    transfer = await repo.one(conn, "select * from app.dpp_seller_transfers where booking_id=%s", (booking,))
    transferred = await repo.one(conn, "select provider_ref, attempted_at from app.dpp_transfer_attempts where booking_id=%s and outcome='created'", (booking,))
    reversal = await repo.one(conn, "select * from app.dpp_transfer_reversals where booking_id=%s", (booking,))
    reversal_attempt = await repo.one(conn, "select outcome, provider_ref, attempted_at from app.dpp_reversal_attempts where booking_id=%s "
                                      "order by (outcome='created') desc, attempt_no desc limit 1", (booking,))
    blocked = await repo.one(conn, "select c.*, x.kind as closure, x.closed_at from app.dpp_blocked_release_cases c "
                             "left join app.dpp_blocked_case_closures x on x.case_id=c.id where c.booking_id=%s "
                             "order by c.opened_at desc limit 1", (booking,))
    writeoff = await repo.one(conn, "select amount_ore, decided_at from app.dpp_seller_debt_writeoffs where booking_id=%s", (booking,))
    debt_request = await repo.one(conn, "select requested_at, due_at from app.dpp_seller_debt_requests where booking_id=%s", (booking,))
    dispute = await repo.one(conn, "select d.dispute_ref, d.amount_ore, d.opened_at, o.outcome, o.credited_ore, o.closed_at "
                             "from app.dpp_session_disputes d left join app.dpp_dispute_outcomes o using (dispute_ref) "
                             "where d.booking_id=%s", (booking,))
    payout = await repo.one(conn, "select status, amount_ore, arrived_on, read_at from app.dpp_seller_payout_observations "
                            "where seller=%s order by read_at desc limit 1", (row["seller"],))
    return {**dict(row), "booking_id": booking, "reservation_id": rid, "events": {e["kind"]: e for e in events},
            "request": request, "refund": refund, "attempt": attempt, "transfer": transfer, "transferred": transferred,
            "reversal": reversal, "reversal_attempt": reversal_attempt, "blocked": blocked, "payout": payout,
            "writeoff": writeoff, "debt_request": debt_request, "dispute": dispute}


def _case(f) -> dict | None:
    opened = f["events"].get("objection_opened")
    if opened is None:
        return None
    closure = next((f["events"][k] for k in CASE_CLOSURES if k in f["events"]), None)
    return {"opened": opened, "closure": closure, "open": closure is None,
            "escalated": "objection_escalated" in f["events"]}


def _dispute(f) -> dict | None:
    d = f.get("dispute")
    if d is None:
        return None
    return {"state": d["outcome"] or "open", "amount_ore": d["amount_ore"], "credited_ore": d["credited_ore"] or 0,
            "opened_at": d["opened_at"], "closed_at": d["closed_at"],
            "full": d["outcome"] == "lost" and (d["credited_ore"] or 0) >= f["gross_ore"]}


def case_refund_due(f) -> datetime:
    opened = f["events"]["objection_opened"]["recorded_at"]
    cap = f["verified_at"] + PAYMENT_REFUND_CAP
    return min(opened + CASE_REFUND, cap) if opened <= cap else opened + CASE_REFUND


def release_due_at(f) -> datetime | None:
    """When the release fell due: the buyer's confirmation or 72 hours after the planned end, and never before a
    closed objection case closed. None while a case is open or a refund is owed."""
    if f["request"] is not None or f["refund"] is not None:
        return None
    case = _case(f)
    if case and case["open"]:
        return None
    d = _dispute(f)
    if d and (d["state"] == "open" or d["full"]):
        return None
    confirmed = f["events"].get("buyer_confirmed")
    due = confirmed["recorded_at"] if confirmed else f["end_at"] + RELEASE_TIMER
    if case and case["closure"]:
        due = max(due, case["closure"]["recorded_at"])
    if d:
        due = max(due, d["closed_at"])  # a won dispute returns the funds; the release never comes earlier
    return due


def state(f, now) -> str:
    if f["refund"] is not None:
        return "refunded"
    d = _dispute(f)
    if d and d["full"]:
        return "dispute_lost"
    if f["request"] is not None:
        return {"objection_upheld": "refunding", "objection_auto_refund": "refunding", "buyer_withdrew": "withdrawn_refunding",
                "blocked_case_decision": "blocked_refunding", "error_recovery": "refunding"}.get(f["request"]["basis"], "cancelled_refunding")
    case = _case(f)
    if d and d["state"] == "open":
        return "disputed"
    if f.get("transfer") is not None:
        if f.get("transferred") is None:
            return "transfer_requested"
        return "objected_after_transfer" if case and case["open"] else "transferred"
    if case and case["open"]:
        return "objected"
    if now < f["end_at"]:
        return "paid"
    due = release_due_at(f)
    if due is not None and now >= due:
        return "release_blocked" if now >= due + BLOCKED_AFTER else "release_due"
    return "holding"


def _release_ground(f, now) -> str | None:
    if f.get("transfer") is not None:
        return f["transfer"]["release_ground"]
    if state(f, now) not in ("release_due", "release_blocked"):
        return None
    return "confirmation" if "buyer_confirmed" in f["events"] else "timer"


def _withdrawal_open(f, now) -> bool:
    """KV 5: the statutory withdrawal within 14 x 24 hours of the payment, never refused by a transfer (slot 0212)."""
    d = _dispute(f)
    # KV 5.3: after an early start the buyer requested, a session that has ended takes no withdrawal (slot 0216).
    ended_early = "early_start_requested" in f["events"] and now >= f["end_at"]
    return (f["seller_status"] == "trader" and f["request"] is None and f["refund"] is None and not ended_early
            and (d is None or d["state"] == "won") and now < f["verified_at"] + WITHDRAWAL_PERIOD)


def _objection_after_transfer_open(f, now) -> bool:
    return (state(f, now) == "transferred" and _case(f) is None
            and now <= f["verified_at"] + OBJECTION_AFTER_TRANSFER)


def actions(f, now, actor) -> list[str]:
    s, out = state(f, now), []
    d = _dispute(f)
    if d and d["state"] == "lost":
        return []  # a lost dispute closes every command that would owe a further refund (slot 0216)
    is_buyer, is_seller = actor == str(f["buyer"]), actor == str(f["seller"])
    case = _case(f)
    if is_buyer:
        if s == "paid" and now < f["start_at"] - FREE_CANCEL_BEFORE:
            out.append("cancel")
        if s in ("holding", "release_due", "release_blocked") and "buyer_confirmed" not in f["events"]:
            out.append("confirm_held")
            if case is None:
                out.append("object")
        if _objection_after_transfer_open(f, now):
            out.append("object")
        if case and case["open"]:
            out.append("withdraw_objection")
        if _withdrawal_open(f, now):
            out.append("withdraw_contract")
            if now < f["start_at"] and "early_start_requested" not in f["events"]:
                out.append("request_early_start")
    if is_seller:
        if s == "paid" and now < f["start_at"]:
            out.append("cancel")
        if s in ("holding", "release_due", "release_blocked", "objected") and now >= f["end_at"]:
            out.append("report_not_held")
    return out


def _iso(value):
    """An instant or a day as text. The day a refund was booked is a date, and an answer must be writable as JSON."""
    return value.isoformat() if isinstance(value, date) else value


def projection(f, now, actor) -> dict:
    s, case = state(f, now), _case(f)
    withdrew = f["events"].get("buyer_withdrew")
    answer = {
        "reservation_id": f["reservation_id"], "state": s, "release": _release_ground(f, now),
        "viewer": "buyer" if actor == str(f["buyer"]) else "seller" if actor == str(f["seller"]) else "reviewer",
        "starts_at": _iso(f["start_at"]), "ends_at": _iso(f["end_at"]), "price_ore": f["gross_ore"], "currency": "SEK",
        "release_timer_at": _iso(f["end_at"] + RELEASE_TIMER),
        # The buyer's own deadlines; the seller cancels until start and has no statutory withdrawal.
        "free_cancel_until": _iso(f["start_at"] - FREE_CANCEL_BEFORE) if actor == str(f["buyer"]) else None,
        "withdrawal_until": (_iso(f["verified_at"] + WITHDRAWAL_PERIOD)
                             if f["seller_status"] == "trader" and actor == str(f["buyer"]) else None),
        "withdrawal_receipt_at": _iso(withdrew["recorded_at"]) if withdrew else None,
        "early_start_requested_at": (_iso(f["events"]["early_start_requested"]["recorded_at"])
                                     if "early_start_requested" in f["events"] else None),
        "refund": None, "case": None, "transfer": None, "compensation": None, "account_bank_payout": None,
        "dispute": ({"state": _dispute(f)["state"], "amount_ore": _dispute(f)["amount_ore"],
                     "credited_ore": _dispute(f)["credited_ore"], "opened_at": _iso(_dispute(f)["opened_at"])}
                    if f.get("dispute") else None),
        "actions": actions(f, now, actor),
    }
    if actor == str(f["seller"]):
        answer["compensation"] = _compensation(f)
        if f.get("transferred") is not None:
            p = f.get("payout")
            answer["account_bank_payout"] = (
                {"status": p["status"], "amount_ore": p["amount_ore"], "arrived_on": _iso(p["arrived_on"]),
                 "read_at": _iso(p["read_at"])} if p else {"status": "none", "amount_ore": None, "arrived_on": None, "read_at": None})
    if f.get("transfer") is not None:
        # The buyer never sees the seller's share (C5B-S03a); the seller sees the amount of the own transfer.
        answer["transfer"] = {"state": "verified" if f.get("transferred") else "requested",
                              "requested_at": _iso(f["transfer"]["requested_at"]),
                              "transferred_at": _iso(f["transferred"]["attempted_at"]) if f.get("transferred") else None,
                              "amount_ore": f["transfer"]["amount_ore"] if actor == str(f["seller"]) else None}
    if f["request"] is not None:
        attempt = f["attempt"]
        answer["refund"] = {"basis": f["request"]["basis"], "amount_ore": f["request"]["amount_ore"],
                            "requested_at": _iso(f["request"]["requested_at"]),
                            "provider_state": "booked" if f["refund"] else (attempt["outcome"] if attempt else "not_yet_sent"),
                            "booked_on": _iso(f["refund"]["booked_on"]) if f["refund"] else None}
    if case is not None:
        answer["case"] = {"reason": case["opened"]["reason"], "opened_at": _iso(case["opened"]["recorded_at"]),
                          "open": case["open"], "escalated": case["escalated"],
                          "outcome": case["closure"]["kind"].removeprefix("objection_") if case["closure"] else None,
                          "refund_due_at": _iso(case_refund_due(f)) if case["open"] else None}
    return answer


def _compensation(f) -> dict | None:
    if f.get("reversal") is None:
        if f.get("transferred") is not None and f["request"] is not None and f["request"]["basis"] in REVERSAL_BASES:
            return {"state": "compensation_open", "amount_ore": f["transfer"]["amount_ore"], "reversed_at": None}
        return None
    a = f.get("reversal_attempt")
    if f.get("writeoff") is not None:
        return {"state": "debt_written_off", "amount_ore": f["reversal"]["amount_ore"], "reversed_at": None}
    if a and a["outcome"] == "created":
        leg = "reversed"
    elif a and a["outcome"] == "insufficient_funds":
        leg = "seller_debt"
    else:
        leg = "compensation_open"
    out = {"state": leg, "amount_ore": f["reversal"]["amount_ore"],
           "reversed_at": _iso(a["attempted_at"]) if leg == "reversed" else None}
    q = f.get("debt_request")
    if leg == "seller_debt" and q is not None:
        # SV 12.2: pay within 30 days of the request by funding the Stripe account; overdue stops new bookings (12.3).
        out["debt_due_at"] = _iso(q["due_at"])
    return out


async def _replay(conn, command_id, actor, kind, reservation_id):
    prior = await repo.one(conn, "select e.*, b.reservation_id from app.dpp_booking_money_events e "
                           "join app.dpp_paid_booking b on b.id=e.booking_id where e.command_id=%s", (str(command_id),))
    if prior is None:
        return None
    if str(prior["actor"]) != actor or prior["kind"] not in kind or str(prior["reservation_id"]) != reservation_id:
        raise SessionError("command_conflict", 409)
    return prior


async def _record(conn, f, kind, actor, command_id, *, at, reason=None):
    """Journal one event at the instant the command was decided on (the server's clock, or a test's ``at``)."""
    try:
        async with conn.transaction():
            return await repo.one(
                conn, "insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id,recorded_at) "
                "values(%s,%s,%s,%s,%s,%s) returning *",
                (f["booking_id"], kind, actor, reason, str(command_id) if command_id else None, at))
    except (pg_errors.UniqueViolation, pg_errors.RaiseException) as exc:
        raise SessionError("state_conflict", 409) from exc


async def _close_case_superseded(conn, f, now):
    case = _case(f)
    if case and case["open"]:
        await _record(conn, f, "objection_superseded", None, None, at=now)
        await conn.execute("delete from app.dpp_objection_notes where booking_id=%s", (f["booking_id"],))


async def _release_time(conn, f, now):
    if now < f["start_at"]:
        await conn.execute(
            "update app.dpp_reservations set state='released', terminal_at=clock_timestamp() where id=%s and state='active'",
            (f["reservation_id"],))


async def _owe_refund(conn, f, event):
    await repo.one(
        conn, "insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) "
        "values(%s,%s,%s,%s,%s) returning booking_id",
        (f["booking_id"], event["kind"], event["id"], f["gross_ore"], "dpp-refund-" + f["booking_id"]))


async def _command(conn, actor_id, reservation_id, command_id, kinds, decide, *, at=None):
    """Lock, replay an identical command, else derive the state now and let ``decide`` act."""
    actor = str(actor_id)
    reservation_id = str(reservation_id)
    try:
        command_id = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    if await _replay(conn, command_id, actor, kinds, reservation_id) is not None:
        f = await _facts(conn, reservation_id)
        return projection(f, at or await repo.now(conn), actor)
    f = await _facts(conn, reservation_id, lock=True)
    if f["mode"] != "test":
        raise SessionError("not_found", 404)
    if actor not in (str(f["buyer"]), str(f["seller"])):
        raise SessionError("not_found", 404)
    now = at or await repo.now(conn)
    await decide(f, now, actor, command_id)
    return projection(await _facts(conn, reservation_id), now, actor)


async def read(conn, actor_id, reservation_id, *, at=None) -> dict:
    actor = str(actor_id)
    f = await _facts(conn, reservation_id)
    if actor not in (str(f["buyer"]), str(f["seller"])) or f["mode"] != "test":
        raise SessionError("not_found", 404)
    return projection(f, at or await repo.now(conn), actor)


async def confirm(conn, buyer_id, reservation_id, command_id, *, at=None) -> dict:
    async def decide(f, now, actor, cid):
        if actor != str(f["buyer"]) or "confirm_held" not in actions(f, now, actor):
            raise SessionError("not_offered", 409)
        await _record(conn, f, "buyer_confirmed", actor, cid, at=now)
    return await _command(conn, buyer_id, reservation_id, command_id, ("buyer_confirmed",), decide, at=at)


async def cancel(conn, actor_id, reservation_id, command_id, *, at=None) -> dict:
    """S03f: the server decides which party cancels and which rule applies."""
    async def decide(f, now, actor, cid):
        s = state(f, now)
        if actor == str(f["buyer"]):
            if s != "paid" or now >= f["start_at"]:
                raise SessionError("not_offered", 409)
            if now >= f["start_at"] - FREE_CANCEL_BEFORE:
                raise SessionError("cancellation_too_late", 409)
            kind = "buyer_cancelled"
        else:
            if s != "paid" or now >= f["start_at"]:
                raise SessionError("not_offered", 409)
            kind = "seller_cancelled"
        await _owe_refund(conn, f, await _record(conn, f, kind, actor, cid, at=now))
        await _release_time(conn, f, now)
    return await _command(conn, actor_id, reservation_id, command_id, ("buyer_cancelled", "seller_cancelled"), decide, at=at)


async def report_not_held(conn, seller_id, reservation_id, command_id, *, at=None) -> dict:
    async def decide(f, now, actor, cid):
        if actor != str(f["seller"]) or "report_not_held" not in actions(f, now, actor):
            raise SessionError("not_offered", 409)
        await _close_case_superseded(conn, f, now)
        await _owe_refund(conn, f, await _record(conn, f, "seller_not_held", actor, cid, at=now))
    return await _command(conn, seller_id, reservation_id, command_id, ("seller_not_held",), decide, at=at)


async def withdraw_contract(conn, buyer_id, reservation_id, command_id, *, at=None) -> dict:
    """KV 5: the statutory withdrawal. Never refused by the 24 hour rule; the event instant is the receipt."""
    async def decide(f, now, actor, cid):
        if actor != str(f["buyer"]) or not _withdrawal_open(f, now):
            raise SessionError("not_offered", 409)
        await _close_case_superseded(conn, f, now)
        await _owe_refund(conn, f, await _record(conn, f, "buyer_withdrew", actor, cid, at=now))
        await _release_time(conn, f, now)
    return await _command(conn, buyer_id, reservation_id, command_id, ("buyer_withdrew",), decide, at=at)


async def object_to(conn, buyer_id, reservation_id, command_id, *, reason: str, note: str | None = None, at=None) -> dict:
    if reason not in REASONS or (note is not None and not (1 <= len(note.strip()) <= NOTE_MAX)):
        raise SessionError("request_invalid", 422)

    async def decide(f, now, actor, cid):
        if actor != str(f["buyer"]):
            raise SessionError("not_offered", 409)
        s = state(f, now)
        if _case(f) is not None:
            raise SessionError("objection_window_closed", 409)
        if s == "transferred":
            if now > f["verified_at"] + OBJECTION_AFTER_TRANSFER:
                raise SessionError("objection_window_closed", 409)
        elif s not in ("holding", "release_due", "release_blocked") or "buyer_confirmed" in f["events"]:
            raise SessionError("not_offered", 409)
        await _record(conn, f, "objection_opened", actor, cid, at=now, reason=reason)
        if note:
            await conn.execute("insert into app.dpp_objection_notes(booking_id,body) values(%s,%s)", (f["booking_id"], note.strip()))
    return await _command(conn, buyer_id, reservation_id, command_id, ("objection_opened",), decide, at=at)


async def withdraw_objection(conn, buyer_id, reservation_id, command_id, *, at=None) -> dict:
    async def decide(f, now, actor, cid):
        case = _case(f)
        if actor != str(f["buyer"]) or not case or not case["open"]:
            raise SessionError("not_offered", 409)
        await _record(conn, f, "objection_withdrawn", actor, cid, at=now)
        await conn.execute("delete from app.dpp_objection_notes where booking_id=%s", (f["booking_id"],))
    return await _command(conn, buyer_id, reservation_id, command_id, ("objection_withdrawn",), decide, at=at)



async def _grant(conn, reviewer_id):
    if GRANT_READER is not None:
        return await GRANT_READER(conn, reviewer_id)
    from . import pro_review_authority_service

    return await pro_review_authority_service.current_grant(conn, reviewer_id)


async def _circle(conn, subject_id) -> set[str]:
    if CIRCLE_READER is not None:
        return await CIRCLE_READER(conn, subject_id)
    return {str(r["teacher_id"]) for r in await repo.teacher_relations(conn, str(subject_id)) if r["teacher_id"]}


async def is_escalation_holder(conn, actor) -> bool:
    if ESCALATION_READER is not None:
        return bool(await ESCALATION_READER(conn, str(actor)))
    from . import diploma_owner_authority as owner

    try:
        binding = owner._approved_binding()
    except Exception:
        return False
    if str(actor) != str(binding.subject_user_id):
        return False
    row = await repo.one(conn, "select role::text as role, deletion_state::text as state from app.auth_subjects where user_id=%s",
                         (str(actor),))
    return bool(row and row["role"] == "admin" and row["state"] == "active")


async def _admit_reviewer(conn, reviewer: str, f) -> None:
    case = _case(f)
    if case and case["escalated"] and await is_escalation_holder(conn, reviewer):
        return
    try:
        grant = await _grant(conn, reviewer)
    except Exception as exc:
        raise SessionError("decision_not_authorized", 403) from exc
    if grant is None:
        raise SessionError("decision_not_authorized", 403)
    if reviewer in (str(f["buyer"]), str(f["seller"])):
        raise SessionError("reviewer_conflict", 403)
    try:
        circle = await _circle(conn, f["buyer"]) | await _circle(conn, f["seller"])
    except Exception as exc:
        raise SessionError("decision_not_authorized", 403) from exc
    if reviewer in circle:
        raise SessionError("reviewer_conflict", 403)


async def decide_case(conn, reviewer_id, reservation_id, command_id, *, outcome: str, at=None) -> dict:
    if outcome == "refund_buyer":
        return await decide_blocked(conn, reviewer_id, reservation_id, command_id, at=at)
    if outcome not in ("uphold", "reject"):
        raise SessionError("request_invalid", 422)
    reviewer = str(reviewer_id)
    kind = "objection_upheld" if outcome == "uphold" else "objection_rejected"
    try:
        cid = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    f = await _facts(conn, reservation_id, lock=True)
    await _admit_reviewer(conn, reviewer, f)
    now = at or await repo.now(conn)
    if await _replay(conn, cid, reviewer, ("objection_upheld", "objection_rejected"), f["reservation_id"]) is None:
        case = _case(f)
        if not case or not case["open"]:
            raise SessionError("state_conflict", 409)
        event = await _record(conn, f, kind, reviewer, cid, at=now)
        await conn.execute("delete from app.dpp_objection_notes where booking_id=%s", (f["booking_id"],))
        if outcome == "uphold":
            await _owe_refund(conn, f, event)
        f = await _facts(conn, f["reservation_id"])
    return {**projection(f, now, reviewer), "actions": []}


async def case_queue(conn, reviewer_id, *, at=None) -> dict:
    """S03k: open cases the reviewer may decide; a booking where the reviewer is party or conflicted is left out.
    The escalation holder reads with that authority and also sees the blocked cases and the exhausted operations."""
    reviewer = str(reviewer_id)
    holder = await is_escalation_holder(conn, reviewer)
    try:
        grant = await _grant(conn, reviewer)
    except Exception as exc:
        if not holder:
            raise SessionError("decision_not_authorized", 403) from exc
        grant = None
    if grant is None and not holder:
        raise SessionError("decision_not_authorized", 403)
    rows = await repo.many(
        conn, "select b.reservation_id from app.dpp_booking_money_events e join app.dpp_paid_booking b on b.id=e.booking_id "
        "where e.kind='objection_opened' and not exists(select from app.dpp_booking_money_events x where x.booking_id=e.booking_id "
        "and x.kind = any(%s)) order by e.recorded_at", (list(CASE_CLOSURES),))
    now = at or await repo.now(conn)
    cases = []
    for row in rows:
        f = await _facts(conn, row["reservation_id"])
        try:
            await _admit_reviewer(conn, reviewer, f)
        except SessionError:
            continue
        note = await repo.one(conn, "select body from app.dpp_objection_notes where booking_id=%s", (f["booking_id"],))
        cases.append({**projection(f, now, reviewer), "kind": "objection", "actions": ["uphold", "reject"],
                      "note": note["body"] if note else None})
    if holder:
        cases += await _blocked_queue(conn, now, reviewer)
        cases += await _debt_queue(conn, now, reviewer)
        return {"cases": cases, "exhausted": await exhausted_operations(conn)}
    return {"cases": cases}


# --- deadlines and the refund worker ----------------------------------------------------------------------

async def run_deadlines(conn, *, at=None) -> dict:
    """Escalate undecided cases at day 14 and owe the full refund at day 21 (or the 75 day cap)."""
    now = at or await repo.now(conn)
    rows = await repo.many(
        conn, "select b.reservation_id from app.dpp_booking_money_events e join app.dpp_paid_booking b on b.id=e.booking_id "
        "where e.kind='objection_opened' and not exists(select from app.dpp_booking_money_events x where x.booking_id=e.booking_id "
        "and x.kind = any(%s))", (list(CASE_CLOSURES),))
    done = {"escalated": 0, "refund_owed": 0}
    for row in rows:
        f = await _facts(conn, row["reservation_id"], lock=True)
        case = _case(f)
        if not case or not case["open"] or f["request"] is not None:
            continue
        if now >= case_refund_due(f):
            await _owe_refund(conn, f, await _record(conn, f, "objection_auto_refund", None, None, at=now))
            await conn.execute("delete from app.dpp_objection_notes where booking_id=%s", (f["booking_id"],))
            done["refund_owed"] += 1
        elif not case["escalated"] and now >= case["opened"]["recorded_at"] + CASE_ESCALATION:
            await _record(conn, f, "objection_escalated", None, None, at=now)
            done["escalated"] += 1
    return done


def _refund_provider():
    if PROVIDER_FACTORY is not None:
        return PROVIDER_FACTORY()
    from .teacher_checkout_service import StripeCheckoutProvider

    return StripeCheckoutProvider()


def _unbooked_refund_matches(refund, request, *, statuses=("pending", "succeeded", "requires_action")):
    """An acknowledgement is correlated evidence, never verified money received."""
    if not isinstance(refund, dict):
        return False
    ref = refund.get("id")
    metadata = refund.get("metadata") or {}
    return (isinstance(ref, str) and ref.startswith("re_") and ref[3:].isascii() and ref[3:].isalnum()
            and refund.get("object") == "refund" and refund.get("livemode", False) is False
            and refund.get("charge") == request["charge_ref"]
            and refund.get("payment_intent") == request["intent_ref"]
            and refund.get("amount") == request["amount_ore"] and refund.get("currency") == "sek"
            and refund.get("status") in statuses
            and metadata.get("aveli_reservation") == str(request["reservation_id"])
            and metadata.get("aveli_purpose") == "dpp_unbooked_refund")


async def _drain_unbooked_refunds(conn, *, limit=8):
    import psycopg
    from psycopg.rows import dict_row

    result = {"created": 0, "adopted": 0, "failed": 0, "unknown": 0, "exhausted": 0}
    # No settings/environment lookup and no commit of the caller's transaction.
    # Only already committed requests can be dispatched by this connection.
    connection_options = conn.info.get_parameters()
    connection_options.update(
        host=conn.info.host, port=conn.info.port, dbname=conn.info.dbname,
        user=conn.info.user, password=conn.info.password, connect_timeout=5,
        options=connection_options.get("options", "") + " -c statement_timeout=15000 -c lock_timeout=5000",
    )
    async with await psycopg.AsyncConnection.connect(
        autocommit=True, row_factory=dict_row, **connection_options,
    ) as worker:
        rows = await repo.many(worker,
            "select q.reservation_id from app.dpp_unbooked_refund_requests q where q.mode='test' "
            "and not exists(select from app.dpp_unbooked_refund_receipts v where v.reservation_id=q.reservation_id) "
            "and not exists(select from app.dpp_unbooked_refund_attempts a where a.reservation_id=q.reservation_id and a.outcome='created') "
            "and (select count(*) from app.dpp_unbooked_refund_attempts a where a.reservation_id=q.reservation_id and a.phase='result')<%s "
            "and not exists(select from app.dpp_money_event_receipt e where e.reservation_id=q.reservation_id "
            "and e.outcome='accepted' and e.event_type in ('charge.dispute.created','charge.dispute.funds_withdrawn','charge.dispute.closed')) "
            "order by q.requested_at,q.reservation_id limit %s", (MAX_REFUND_ATTEMPTS, limit))
        for candidate in rows:
            rid = candidate["reservation_id"]
            mutex = "dpp-unbooked-refund/" + str(rid)
            locked = await repo.one(worker, "select pg_try_advisory_lock(hashtextextended(%s,0)) as acquired", (mutex,))
            if not locked["acquired"]:
                continue
            try:
                async with worker.transaction():
                    await worker.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
                    request = await repo.one(worker,
                        "select q.*,p.intent_ref from app.dpp_unbooked_refund_requests q "
                        "join app.dpp_session_payment p using(reservation_id,mode) where q.reservation_id=%s", (rid,))
                    if await repo.one(worker, "select 1 from app.dpp_unbooked_refund_receipts where reservation_id=%s", (rid,)):
                        continue
                    # An unbooked dispute cannot be put into a fictitious booking's
                    # dispute ledger. Its authenticated receipt requires review;
                    # conservatively withhold every automatic refund create/read.
                    if await repo.one(worker,
                        "select 1 from app.dpp_money_event_receipt where reservation_id=%s and outcome='accepted' "
                        "and event_type = any(%s) limit 1",
                        (rid, ["charge.dispute.created", "charge.dispute.funds_withdrawn", "charge.dispute.closed"])):
                        result["unknown"] += 1
                        continue
                    observations = await repo.many(worker,
                        "select phase,attempt_no,outcome from app.dpp_unbooked_refund_attempts "
                        "where reservation_id=%s order by attempted_at,id", (rid,))
                    if any(o["outcome"] == "created" for o in observations):
                        continue  # wait for the signed receipt, never label it verified
                    prior_results = [o for o in observations if o["phase"] == "result"]
                    if len(prior_results) >= MAX_REFUND_ATTEMPTS:
                        result["exhausted"] += 1
                        continue
                    first_create = not any(o["phase"] == "intent" for o in observations)
                    next_observation = max((o["attempt_no"] for o in prior_results), default=0) + 1
                    if first_create:
                        await worker.execute(
                            "insert into app.dpp_unbooked_refund_attempts(reservation_id,attempt_no,phase,outcome) "
                            "values(%s,1,'intent','sent')", (rid,))
                # This I/O is deliberately outside the transaction above. Its
                # intent is durable and this connection still owns the mutex.
                outcome, provider_ref, adopted = "unknown", None, False
                try:
                    provider = _refund_provider()
                    if first_create:
                        response = await asyncio.to_thread(provider.create_refund,
                            {"charge": request["charge_ref"], "amount": request["amount_ore"],
                             "metadata": {"aveli_reservation": str(rid), "aveli_purpose": "dpp_unbooked_refund"}},
                            request["idempotency_key"])
                        if _unbooked_refund_matches(response, request):
                            outcome, provider_ref = "created", response["id"]
                        elif _unbooked_refund_matches(response, request, statuses=("failed", "canceled")):
                            outcome = "failed"
                    else:
                        listed = await asyncio.to_thread(provider.list_refunds, request["charge_ref"])
                        matches = [r for r in listed if _unbooked_refund_matches(r, request)]
                        if len(matches) == 1:
                            outcome, provider_ref, adopted = "created", matches[0]["id"], True
                        elif not matches and any(_unbooked_refund_matches(r, request, statuses=("failed", "canceled")) for r in listed):
                            outcome = "failed"
                except Exception as exc:
                    # Even a provider refusal is not permission to create a new
                    # sequence. A transport interruption remains reconciliation.
                    outcome = "failed" if getattr(exc, "http_status", None) else "unknown"
                    logger.warning("DPP unbooked refund outcome remains open: %s", type(exc).__name__)
                async with worker.transaction():
                    await worker.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
                    if await repo.one(worker, "select 1 from app.dpp_unbooked_refund_receipts where reservation_id=%s", (rid,)):
                        continue  # the signed event may have arrived during I/O
                    await worker.execute(
                        "insert into app.dpp_unbooked_refund_attempts(reservation_id,attempt_no,phase,outcome,provider_ref) "
                        "values(%s,%s,'result',%s,%s)", (rid, next_observation, outcome, provider_ref))
                result["adopted" if adopted else outcome] += 1
            finally:
                await worker.execute("select pg_advisory_unlock(hashtextextended(%s,0))", (mutex,))
    return result


async def drain_refunds(conn, *, limit: int = 8) -> dict:
    """Ask Stripe once per due request for the full refund, with the booking's own idempotency key.

    A created refund is not money received: the receipt path books it from Stripe's signed evidence. A failed
    or unknown attempt is retried with the same key, which Stripe answers with the first result.
    """
    rows = await repo.many(
        conn, """select q.booking_id, q.amount_ore, q.idempotency_key, c.charge_ref, s.mode,
                        coalesce((select max(attempt_no) from app.dpp_refund_attempts a where a.booking_id=q.booking_id),0) as attempts,
                        (select count(*) from app.dpp_refund_attempts a where a.booking_id=q.booking_id
                           and a.attempted_at > coalesce((select max(r.recorded_at) from app.dpp_money_rerun_signals r
                             where r.booking_id=q.booking_id and r.operation='refund'), '-infinity')) as window
                   from app.dpp_refund_requests q join app.dpp_paid_booking b on b.id=q.booking_id
                   join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                   join app.dpp_verified_charge c on c.reservation_id=b.reservation_id
                  where s.mode='test'
                    and not exists(select from app.dpp_session_disputes d where d.booking_id=q.booking_id
                                   and not exists(select from app.dpp_dispute_outcomes o where o.dispute_ref=d.dispute_ref and o.outcome='won'))
                    and not exists(select from app.dpp_refund_attempts a where a.booking_id=q.booking_id and a.outcome='created')
                    and not exists(select from app.dpp_booking_adjustment j where j.booking_id=q.booking_id and j.event_kind='refund')
                  order by q.requested_at limit %s""", (limit,))
    result = {"created": 0, "adopted": 0, "failed": 0, "unknown": 0, "exhausted": 0}
    for row in rows:
        if row["window"] >= MAX_REFUND_ATTEMPTS:
            result["exhausted"] += 1
            continue
        if row["attempts"] > 0:
            try:
                listed = await asyncio.to_thread(_refund_provider().list_refunds, row["charge_ref"])
            except Exception as exc:
                logger.warning("DPP refund reconciliation could not list: %s", type(exc).__name__)
                result["unknown"] += 1
                continue
            match = next((r for r in listed if str(r.get("id", "")).startswith("re_") and r.get("amount") == row["amount_ore"]
                          and (r.get("metadata") or {}).get("aveli_booking") == str(row["booking_id"])
                          and r.get("status") not in ("failed", "canceled")), None)
            if match is not None:
                await conn.execute(
                    "insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,%s,'created',%s)",
                    (row["booking_id"], row["attempts"] + 1, match["id"]))
                result["adopted"] += 1
                continue
        params = {"charge": row["charge_ref"], "amount": row["amount_ore"],
                  "metadata": {"aveli_booking": str(row["booking_id"]), "aveli_purpose": "dpp_session_refund"}}
        outcome, ref = "unknown", None
        try:
            refund = await asyncio.to_thread(_refund_provider().create_refund, params, row["idempotency_key"])
            if refund.get("id", "").startswith("re_") and refund.get("amount") == row["amount_ore"]:
                outcome, ref = "created", refund["id"]
        except SessionError:
            outcome = "unknown"
        except Exception as exc:  # a provider refusal with an answer is a failure; transport errors stay unknown
            outcome = "failed" if getattr(exc, "http_status", None) else "unknown"
            logger.warning("DPP session refund attempt did not create a refund: %s", type(exc).__name__)
        await conn.execute(
            "insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,%s,%s,%s)",
            (row["booking_id"], row["attempts"] + 1, outcome, ref))
        result[outcome] += 1
    unbooked = await _drain_unbooked_refunds(conn, limit=limit)
    return {key: value + unbooked[key] for key, value in result.items()}



def _transfer_matches(t: dict, row: dict) -> bool:
    """Stripe's transfer is this booking's: the frozen share in SEK to the recorded account, linked to the booking's
    group and charge, test mode, tagged with the booking and not reversed."""
    return (str(t.get("id") or "").startswith("tr_") and t.get("object") == "transfer" and t.get("livemode") is False
            and t.get("amount") == row["amount_ore"] and t.get("currency") == "sek"
            and t.get("destination") == row["destination"] and t.get("transfer_group") == row["transfer_group"]
            and t.get("source_transaction") == row["source_transaction"]
            and (t.get("metadata") or {}).get("aveli_booking") == str(row["booking_id"])
            and not t.get("reversed") and (t.get("amount_reversed") or 0) == 0)


async def _transfer_gate(conn, f, now) -> dict:
    from . import seller_money_gate as gate

    try:
        return await gate.seller_money_gate(conn, f["seller"], f["family_id"], now, "transfer", booking_id=f["booking_id"])
    except Exception:
        return {"result": "denied", "owner": "money", "reason": "unknown"}


async def request_due_transfers(conn, *, at=None, limit: int = 8) -> dict:
    """Record one transfer request per booking whose release is due and whose gate allows it now.

    The amount is the frozen seller share, the destination the seller's open binding in the booking's mode read now,
    the group and the source transaction the booking's own. A denied gate records nothing: the booking waits, and
    after 14 x 24 hours it reads ``release_blocked``.
    """
    now = at or await repo.now(conn)
    rows = await repo.many(
        conn, """select b.reservation_id from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
                  where s.mode='test' and s.end_at <= %s
                    and not exists(select from app.dpp_seller_transfers t where t.booking_id=b.id)
                    and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id)
                  order by s.end_at""", (now,))
    result: dict = {"requested": 0, "waiting": 0, "denied": {}}
    for row in rows:
        if result["requested"] >= limit:
            break
        async with conn.transaction():
            f = await _facts(conn, row["reservation_id"], lock=True)
            if f["transfer"] is not None or state(f, now) not in ("release_due", "release_blocked"):
                result["waiting"] += 1
                continue
            decision = await _transfer_gate(conn, f, now)
            binding = await repo.latest_seller_binding(conn, str(f["seller"]), mode=f["mode"])
            if decision["result"] == "allowed" and (binding is None or binding["closed_at"] is not None):
                decision = {"result": "denied", "owner": "connect", "reason": "account_closed"}
            if decision["result"] != "allowed":
                reason = decision.get("reason", "unknown")
                result["denied"][reason] = result["denied"].get(reason, 0) + 1
                continue
            d = _dispute(f)
            share = f["seller_ore"] - (int(d["credited_ore"] * 4 // 5) if d and d["state"] == "lost" else 0)  # S - T(R)
            await conn.execute(
                """insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,
                     transfer_group,source_transaction,release_ground,idempotency_key,requested_at)
                   values(%s,%s,%s,%s,%s,'sek',%s,%s,%s,%s,%s)""",
                (f["booking_id"], f["seller"], binding["id"], binding["provider_account_id"], share,
                 f["transfer_group"], f["charge_ref"], _release_ground(f, now), "dpp-transfer-" + f["booking_id"], now))
            result["requested"] += 1
    return result


async def send_transfers(conn, *, at=None, limit: int = 8) -> dict:
    rows = await repo.many(
        conn, """select t.*, b.reservation_id,
                        coalesce((select max(attempt_no) from app.dpp_transfer_attempts a where a.booking_id=t.booking_id),0) as attempts,
                        (select count(*) from app.dpp_transfer_attempts a where a.booking_id=t.booking_id
                           and a.attempted_at > coalesce((select max(r.recorded_at) from app.dpp_money_rerun_signals r
                             where r.booking_id=t.booking_id and r.operation='transfer'), '-infinity')) as window,
                        (exists(select from app.dpp_refund_requests q where q.booking_id=t.booking_id)
                         or exists(select from app.dpp_session_disputes d where d.booking_id=t.booking_id
                                   and not exists(select from app.dpp_dispute_outcomes o where o.dispute_ref=d.dispute_ref and o.outcome='won')))
                          as refund_owed
                   from app.dpp_seller_transfers t join app.dpp_paid_booking b on b.id=t.booking_id
                  where not exists(select from app.dpp_transfer_attempts a where a.booking_id=t.booking_id and a.outcome='created')
                  order by t.requested_at limit %s""", (limit,))
    result = {"created": 0, "adopted": 0, "failed": 0, "unknown": 0, "exhausted": 0, "denied": 0}
    for row in rows:
        if row["window"] >= MAX_TRANSFER_ATTEMPTS:
            result["exhausted"] += 1
            continue
        if row["refund_owed"] and row["attempts"] == 0:
            continue  # withdrawn before any attempt: nothing was sent, and nothing is
        now = at or await repo.now(conn)
        provider = _refund_provider()
        if row["attempts"] > 0:
            try:
                listed = await asyncio.to_thread(provider.list_transfers, row["transfer_group"])
            except Exception as exc:
                logger.warning("DPP transfer reconciliation could not list: %s", type(exc).__name__)
                result["unknown"] += 1
                continue
            match = next((t for t in listed if _transfer_matches(t, row)), None)
            if match is not None:
                async with conn.transaction():
                    await conn.execute(
                        "insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref,attempted_at) values(%s,%s,'created',%s,%s)",
                        (row["booking_id"], row["attempts"] + 1, match["id"], now))
                result["adopted"] += 1
                continue
        if row["refund_owed"]:
            continue  # the buyer withdrew meanwhile: reconcile only, never a new create
        async with conn.transaction():
            f = await _facts(conn, row["reservation_id"], lock=True)
            decision = await _transfer_gate(conn, f, now)
        if decision["result"] != "allowed":
            result["denied"] += 1
            continue
        params = {"amount": row["amount_ore"], "currency": "sek", "destination": row["destination"],
                  "transfer_group": row["transfer_group"], "source_transaction": row["source_transaction"],
                  "metadata": {"aveli_booking": str(row["booking_id"]), "aveli_purpose": "dpp_session_transfer"}}
        outcome, ref = "unknown", None
        try:
            answer = await asyncio.to_thread(provider.create_transfer, params, row["idempotency_key"])
            if _transfer_matches(answer, row):
                outcome, ref = "created", answer["id"]
            else:
                logger.warning("DPP transfer answer did not match the request")
        except SessionError:
            outcome = "unknown"
        except Exception as exc:  # a provider refusal with an answer is a failure; transport errors stay unknown
            outcome = "failed" if getattr(exc, "http_status", None) else "unknown"
            logger.warning("DPP transfer attempt did not create a transfer: %s", type(exc).__name__)
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref,attempted_at) values(%s,%s,%s,%s,%s)",
                (row["booking_id"], row["attempts"] + 1, outcome, ref, now))
        result[outcome] += 1
    return result


async def sweep(pool) -> dict | None:
    """The worker's turn: deadlines first, then due refund requests, then due transfers. Nothing runs until the act
    lights this module."""
    import os

    if not BOOKING_MONEY_LIT:
        return None
    async with pool.connection() as conn:
        async with conn.transaction():
            done = await run_deadlines(conn)
            done.update(await run_blocked_cases(conn))
        if os.environ.get("DPP_STRIPE_TEST_SECRET_KEY", "").startswith("sk_test_") or PROVIDER_FACTORY is not None:
            async with conn.transaction():
                done["refunds"] = await drain_refunds(conn)
            done["transfers_requested"] = await request_due_transfers(conn)
            done["transfers"] = await send_transfers(conn)
            async with conn.transaction():
                done["reversals_requested"] = await request_due_reversals(conn)
            done["reversals"] = await send_reversals(conn)
            async with conn.transaction():
                done["debt_requests"] = await issue_debt_requests(conn)
            async with conn.transaction():
                done["disputes"] = await settle_disputes(conn)
            async with conn.transaction():
                from . import session_ledger_bridge

                done["ledger"] = await session_ledger_bridge.book_transfer_credits(conn)
            done["payouts"] = await observe_payouts(conn)
            async with conn.transaction():
                from . import fee_invoice_service

                done["fee_invoices"] = await fee_invoice_service.issue_fee_invoices(conn)
    return done



def _blocked_open(f) -> bool:
    b = f.get("blocked")
    return b is not None and b["closure"] is None


async def run_blocked_cases(conn, *, at=None) -> dict:
    now = at or await repo.now(conn)
    rows = await repo.many(
        conn, """select b.reservation_id from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
                  where s.mode='test' and s.end_at + interval '14 days' <= %s
                    and ((not exists(select from app.dpp_seller_transfers t where t.booking_id=b.id)
                          and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id))
                         or exists(select from app.dpp_blocked_release_cases c where c.booking_id=b.id
                                   and not exists(select from app.dpp_blocked_case_closures x where x.case_id=c.id)))
                  order by s.end_at""", (now,))
    done = {"blocked_opened": 0, "blocked_superseded": 0}
    for row in rows:
        f = await _facts(conn, row["reservation_id"], lock=True)
        waiting = state(f, now) == "release_blocked"
        if _blocked_open(f) and not waiting:
            await conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind,closed_at) values(%s,'superseded',%s)",
                               (f["blocked"]["id"], now))
            done["blocked_superseded"] += 1
        elif waiting and not _blocked_open(f) and not (f.get("blocked") and f["blocked"]["closure"] == "decided"):
            await conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground,opened_at) values(%s,'blocked_release',%s)",
                               (f["booking_id"], now))
            done["blocked_opened"] += 1
    return done


async def _blocked_queue(conn, now, actor) -> list[dict]:
    rows = await repo.many(
        conn, """select b.reservation_id from app.dpp_blocked_release_cases c join app.dpp_paid_booking b on b.id=c.booking_id
                  where not exists(select from app.dpp_blocked_case_closures x where x.case_id=c.id) order by c.opened_at""")
    out = []
    for row in rows:
        f = await _facts(conn, row["reservation_id"])
        out.append({**projection(f, now, actor), "kind": "blocked_release",
                    "blocked_opened_at": _iso(f["blocked"]["opened_at"]),
                    "actions": ["refund_buyer"] if state(f, now) == "release_blocked" else []})
    return out


async def decide_blocked(conn, actor_id, reservation_id, command_id, *, at=None) -> dict:
    actor = str(actor_id)
    try:
        cid = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    if not await is_escalation_holder(conn, actor):
        raise SessionError("decision_not_authorized", 403)
    f = await _facts(conn, reservation_id, lock=True)
    now = at or await repo.now(conn)
    if await _replay(conn, cid, actor, ("blocked_case_decision",), f["reservation_id"]) is None:
        if not _blocked_open(f):
            raise SessionError("decision_unavailable", 409)
        if state(f, now) != "release_blocked":
            raise SessionError("state_conflict", 409)
        event = await _record(conn, f, "blocked_case_decision", actor, cid, at=now)
        await conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind,decision_event_id,closed_at) values(%s,'decided',%s,%s)",
                           (f["blocked"]["id"], event["id"], now))
        await _owe_refund(conn, f, event)
        f = await _facts(conn, f["reservation_id"])
    return {**projection(f, now, actor), "actions": []}



_EXHAUSTED_SQL = {
    "transfer": ("""select b.reservation_id, t.booking_id from app.dpp_seller_transfers t join app.dpp_paid_booking b on b.id=t.booking_id
                    where not exists(select from app.dpp_transfer_attempts a where a.booking_id=t.booking_id and a.outcome='created')""",
                 "dpp_transfer_attempts", MAX_TRANSFER_ATTEMPTS, "blocked_release"),
    "refund": ("""select b.reservation_id, q.booking_id from app.dpp_refund_requests q join app.dpp_paid_booking b on b.id=q.booking_id
                  where not exists(select from app.dpp_refund_attempts a where a.booking_id=q.booking_id and a.outcome='created')
                    and not exists(select from app.dpp_booking_adjustment j where j.booking_id=q.booking_id and j.event_kind='refund')""",
               "dpp_refund_attempts", MAX_REFUND_ATTEMPTS, "refund_due"),
    "reversal": ("""select b.reservation_id, v.booking_id from app.dpp_transfer_reversals v join app.dpp_paid_booking b on b.id=v.booking_id
                    where not exists(select from app.dpp_reversal_attempts a where a.booking_id=v.booking_id and a.outcome='created')
                      and not exists(select from app.dpp_seller_debt_writeoffs w where w.booking_id=v.booking_id)""",
                 "dpp_reversal_attempts", MAX_REVERSAL_ATTEMPTS, "compensation_open"),
}


async def _window(conn, table, booking_id, operation) -> int:
    """Attempts since the operation's latest re-run signal. A reversal refused for the balance is the seller's debt and
    is tried again daily; it never exhausts the window."""
    debt = " and outcome <> 'insufficient_funds'" if table == "dpp_reversal_attempts" else ""
    row = await repo.one(
        conn, f"""select count(*) as n from app.{table} a where a.booking_id=%s{debt}
                  and a.attempted_at > coalesce((select max(recorded_at) from app.dpp_money_rerun_signals r
                    where r.booking_id=%s and r.operation=%s), '-infinity')""", (booking_id, booking_id, operation))
    return int(row["n"])


async def exhausted_operations(conn) -> list[dict]:
    out = []
    for operation, (sql, table, cap, queue) in _EXHAUSTED_SQL.items():
        for row in await repo.many(conn, sql):
            n = await _window(conn, table, str(row["booking_id"]), operation)
            if n >= cap:
                last = await repo.one(conn, f"select outcome, attempted_at from app.{table} where booking_id=%s order by attempt_no desc limit 1",
                                      (str(row["booking_id"]),))
                out.append({"reservation_id": str(row["reservation_id"]), "operation": operation, "queue": queue, "attempts": n,
                            "last_outcome": last["outcome"], "last_attempt_at": _iso(last["attempted_at"]), "actions": ["rerun"]})
    return out


async def rerun(conn, actor_id, reservation_id, command_id, *, operation: str, action_ref: str, at=None) -> dict:
    if operation not in _EXHAUSTED_SQL or not (1 <= len((action_ref or "").strip()) <= 200):
        raise SessionError("request_invalid", 422)
    actor = str(actor_id)
    try:
        cid = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    if not await is_escalation_holder(conn, actor):
        raise SessionError("decision_not_authorized", 403)
    f = await _facts(conn, reservation_id, lock=True)
    prior = await repo.one(conn, "select * from app.dpp_money_rerun_signals where command_id=%s", (str(cid),))
    if prior is not None:
        if (str(prior["actor"]) != actor or prior["booking_id"] != UUID(f["booking_id"]) or prior["operation"] != operation
                or prior["action_ref"] != action_ref.strip()):
            raise SessionError("command_conflict", 409)
    else:
        sql, table, cap, _ = _EXHAUSTED_SQL[operation]
        pending = await repo.one(conn, f"select 1 as x from ({sql}) o where o.booking_id=%s", (f["booking_id"],))
        if pending is None or await _window(conn, table, f["booking_id"], operation) < cap:
            raise SessionError("not_offered", 409)
        prior = await repo.one(
            conn, "insert into app.dpp_money_rerun_signals(booking_id,operation,action_ref,actor,command_id,recorded_at) "
            "values(%s,%s,%s,%s,%s,%s) returning *", (f["booking_id"], operation, action_ref.strip(), actor, str(cid), at or await repo.now(conn)))
    return {"reservation_id": f["reservation_id"], "operation": operation, "action_ref": prior["action_ref"],
            "recorded_at": _iso(prior["recorded_at"])}



def _reversal_matches(r: dict, row: dict) -> bool:
    return (str(r.get("id") or "").startswith("trr_") and r.get("amount") == row["amount_ore"]
            and r.get("transfer") == row["transfer_ref"] and (r.get("metadata") or {}).get("aveli_booking") == str(row["booking_id"]))


async def request_due_reversals(conn, *, at=None, limit: int = 8) -> dict:
    """Record the reversal of the whole transferred amount beside the buyer's full refund on a ground that may take
    money back: an upheld case, the day 21 refund or the statutory withdrawal (Q11, KV 5, KV 9.4)."""
    rows = await repo.many(
        conn, """select t.booking_id, t.amount_ore, a.provider_ref, q.basis
                   from app.dpp_seller_transfers t
                   join app.dpp_transfer_attempts a on a.booking_id=t.booking_id and a.outcome='created'
                   join app.dpp_refund_requests q on q.booking_id=t.booking_id and q.basis = any(%s)
                  where not exists(select from app.dpp_transfer_reversals v where v.booking_id=t.booking_id)
                  order by q.requested_at limit %s""", (list(REVERSAL_BASES), limit))
    rows = list(rows) + list(await repo.many(
        conn, """select t.booking_id, least(t.amount_ore, floor(0.8 * o.credited_ore)::bigint) as amount_ore, a.provider_ref,
                        'dispute_lost' as basis
                   from app.dpp_seller_transfers t
                   join app.dpp_transfer_attempts a on a.booking_id=t.booking_id and a.outcome='created'
                   join app.dpp_session_disputes d on d.booking_id=t.booking_id
                   join app.dpp_dispute_outcomes o on o.dispute_ref=d.dispute_ref and o.outcome='lost'
                  where o.credited_ore > 0
                    and not exists(select from app.dpp_transfer_reversals v where v.booking_id=t.booking_id)
                  limit %s""", (limit,)))
    for row in rows:
        await conn.execute(
            "insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key,requested_at) "
            "values(%s,%s,%s,%s,%s,%s)", (row["booking_id"], row["provider_ref"], row["amount_ore"], row["basis"],
                                         "dpp-reversal-" + str(row["booking_id"]), at or await repo.now(conn)))
    return {"requested": len(rows)}


async def send_reversals(conn, *, at=None, limit: int = 8) -> dict:
    rows = await repo.many(
        conn, """select v.*, coalesce((select max(attempt_no) from app.dpp_reversal_attempts a where a.booking_id=v.booking_id),0) as attempts,
                        (select outcome from app.dpp_reversal_attempts a where a.booking_id=v.booking_id order by attempt_no desc limit 1) as last_outcome,
                        (select attempted_at from app.dpp_reversal_attempts a where a.booking_id=v.booking_id order by attempt_no desc limit 1) as last_at
                   from app.dpp_transfer_reversals v
                  where not exists(select from app.dpp_reversal_attempts a where a.booking_id=v.booking_id and a.outcome='created')
                    and not exists(select from app.dpp_seller_debt_writeoffs w where w.booking_id=v.booking_id)
                  order by v.requested_at limit %s""", (limit,))
    now = at or await repo.now(conn)
    result = {"created": 0, "adopted": 0, "failed": 0, "unknown": 0, "insufficient_funds": 0, "exhausted": 0, "waiting": 0}
    for row in rows:
        booking = str(row["booking_id"])
        if await _window(conn, "dpp_reversal_attempts", booking, "reversal") >= MAX_REVERSAL_ATTEMPTS:
            result["exhausted"] += 1
            continue
        if row["last_outcome"] == "insufficient_funds" and now < row["last_at"] + DEBT_RETRY:
            result["waiting"] += 1
            continue
        provider = _refund_provider()
        if row["attempts"] > 0:
            try:
                listed = await asyncio.to_thread(provider.list_reversals, row["transfer_ref"])
            except Exception as exc:
                logger.warning("DPP reversal reconciliation could not list: %s", type(exc).__name__)
                result["unknown"] += 1
                continue
            match = next((r for r in listed if _reversal_matches(r, row)), None)
            if match is not None:
                async with conn.transaction():
                    await conn.execute(
                        "insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref,attempted_at) values(%s,%s,'created',%s,%s)",
                        (booking, row["attempts"] + 1, match["id"], now))
                result["adopted"] += 1
                continue
        params = {"amount": row["amount_ore"], "metadata": {"aveli_booking": booking, "aveli_purpose": "dpp_session_reversal"}}
        outcome, ref = "unknown", None
        try:
            answer = await asyncio.to_thread(provider.create_reversal, row["transfer_ref"], params, row["idempotency_key"])
            if _reversal_matches(answer, row):
                outcome, ref = "created", answer["id"]
            else:
                logger.warning("DPP reversal answer did not match the request")
        except SessionError:
            outcome = "unknown"
        except Exception as exc:  # the account's balance refuses: the seller's debt; another answer: a failure
            code = getattr(exc, "code", None)
            if code in ("balance_insufficient", "insufficient_funds"):
                outcome = "insufficient_funds"
            else:
                outcome = "failed" if getattr(exc, "http_status", None) else "unknown"
            logger.warning("DPP reversal attempt did not reverse: %s", type(exc).__name__)
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref,attempted_at) values(%s,%s,%s,%s,%s)",
                (booking, row["attempts"] + 1, outcome, ref, now))
        result[outcome] += 1
    return result



def _payout_reading(payouts: list[dict]) -> dict:
    latest = max(payouts, key=lambda p: p.get("created") or 0) if payouts else None
    if latest is None or latest.get("status") not in ("paid", "failed", "canceled"):
        return {"status": "none", "payout_ref": None, "amount_ore": None, "arrived_on": None}
    if not str(latest.get("id") or "").startswith("po_") or latest.get("livemode") is not False or not latest.get("amount"):
        return {"status": "unknown", "payout_ref": None, "amount_ore": None, "arrived_on": None}
    paid = latest["status"] == "paid"
    arrived = (datetime.fromtimestamp(latest["arrival_date"], tz=timezone.utc).date() if paid and latest.get("arrival_date") else None)
    return {"status": "paid" if paid else "failed", "payout_ref": latest["id"], "amount_ore": latest["amount"], "arrived_on": arrived}


async def observe_payouts(conn, *, at=None, limit: int = 8) -> dict:
    """Read the latest payout of each seller account that received a verified transfer since its last ``paid``
    reading, at most every six hours, and store it. No surface calls Stripe; no connected-account event is taken."""
    now = at or await repo.now(conn)
    rows = await repo.many(
        conn, """select distinct on (t.seller) t.seller, t.binding_id
                   from app.dpp_seller_transfers t join app.dpp_transfer_attempts a on a.booking_id=t.booking_id and a.outcome='created'
                  where not exists(select from app.dpp_seller_payout_observations o where o.seller=t.seller
                                    and (o.read_at > %s or (o.status='paid' and o.read_at >= a.attempted_at)))
                  order by t.seller, a.attempted_at desc limit %s""", (now - PAYOUT_READ_EVERY, limit))
    done = {"read": 0, "unknown": 0}
    for row in rows:
        binding = await repo.latest_seller_binding(conn, str(row["seller"]), mode="test")
        if binding is None or binding["closed_at"] is not None:
            continue
        try:
            reading = _payout_reading(await asyncio.to_thread(_refund_provider().list_payouts, dict(binding)))
        except Exception as exc:
            logger.warning("DPP payout observation could not read: %s", type(exc).__name__)
            reading = {"status": "unknown", "payout_ref": None, "amount_ore": None, "arrived_on": None}
        await conn.execute(
            "insert into app.dpp_seller_payout_observations(binding_id,seller,status,payout_ref,amount_ore,arrived_on,read_at) "
            "values(%s,%s,%s,%s,%s,%s,%s)", (binding["id"], row["seller"], reading["status"], reading["payout_ref"],
                                             reading["amount_ore"], reading["arrived_on"], now))
        done["unknown" if reading["status"] == "unknown" else "read"] += 1
    return done



_OPEN_DEBTS_SQL = """select b.reservation_id, v.booking_id from app.dpp_transfer_reversals v join app.dpp_paid_booking b on b.id=v.booking_id
                      where not exists(select from app.dpp_reversal_attempts a where a.booking_id=v.booking_id and a.outcome='created')
                        and not exists(select from app.dpp_seller_debt_writeoffs w where w.booking_id=v.booking_id)
                        and (select outcome from app.dpp_reversal_attempts a where a.booking_id=v.booking_id
                              order by attempt_no desc limit 1) = 'insufficient_funds'"""


async def _debt_queue(conn, now, actor) -> list[dict]:
    out = []
    for row in await repo.many(conn, _OPEN_DEBTS_SQL + " order by v.requested_at"):
        f = await _facts(conn, row["reservation_id"])
        out.append({**projection(f, now, actor), "kind": "seller_debt", "compensation": _compensation(f),
                    "actions": ["write_off_debt"]})
    return out


async def write_off_debt(conn, actor_id, reservation_id, command_id, *, note: str | None = None, at=None) -> dict:
    actor = str(actor_id)
    try:
        cid = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    if note is not None and not (1 <= len(note.strip()) <= 500):
        raise SessionError("request_invalid", 422)
    if not await is_escalation_holder(conn, actor):
        raise SessionError("decision_not_authorized", 403)
    f = await _facts(conn, reservation_id, lock=True)
    now = at or await repo.now(conn)
    prior = await repo.one(conn, "select * from app.dpp_seller_debt_writeoffs where command_id=%s", (str(cid),))
    if prior is not None:
        if str(prior["actor"]) != actor or str(prior["booking_id"]) != f["booking_id"]:
            raise SessionError("command_conflict", 409)
    else:
        if f.get("writeoff") is not None or not (_compensation(f) or {}).get("state") == "seller_debt":
            raise SessionError("state_conflict", 409)
        if actor in (str(f["buyer"]), str(f["seller"])):
            raise SessionError("reviewer_conflict", 403)
        await conn.execute(
            "insert into app.dpp_seller_debt_writeoffs(booking_id,amount_ore,actor,command_id,note,decided_at) values(%s,%s,%s,%s,%s,%s)",
            (f["booking_id"], f["reversal"]["amount_ore"], actor, str(cid), note.strip() if note else None, now))
        f = await _facts(conn, f["reservation_id"])
    return {**projection(f, now, actor), "compensation": _compensation(f), "actions": []}


# --- the payment request for an open seller debt (SV 12.2, slot 0214) -------------------------------------------

async def issue_debt_requests(conn, *, at=None, limit: int = 20) -> dict:
    """Request payment once per open seller debt: the reversal's amount, due 30 days after the request. The seller pays
    by funding the Stripe account; the daily reversal then closes the debt. Past the due date an open debt stops new
    paid bookings of the seller's sessions (SV 12.3), until it is reversed or written off."""
    now = at or await repo.now(conn)
    rows = await repo.many(conn, _OPEN_DEBTS_SQL + """ and not exists(select from app.dpp_seller_debt_requests q where q.booking_id=v.booking_id)
                                                       order by v.requested_at limit %s""", (limit,))
    for row in rows:
        await conn.execute(
            """insert into app.dpp_seller_debt_requests(booking_id,seller,amount_ore,requested_at,due_at)
               select v.booking_id, t.seller, v.amount_ore, %s, %s + interval '30 days'
                 from app.dpp_transfer_reversals v join app.dpp_seller_transfers t on t.booking_id=v.booking_id where v.booking_id=%s""",
            (now, now, row["booking_id"]))
    return {"requested": len(rows)}


async def seller_debts(conn, seller_id, *, at=None) -> list[dict]:
    """The seller's own requested debts that are still open, with the due date and whether bookings are stopped."""
    now = at or await repo.now(conn)
    rows = await repo.many(
        conn, """select b.reservation_id, q.amount_ore, q.requested_at, q.due_at
                   from app.dpp_seller_debt_requests q join app.dpp_paid_booking b on b.id=q.booking_id
                  where q.seller=%s
                    and not exists(select from app.dpp_reversal_attempts a where a.booking_id=q.booking_id and a.outcome='created')
                    and not exists(select from app.dpp_seller_debt_writeoffs w where w.booking_id=q.booking_id)
                  order by q.due_at""", (str(seller_id),))
    return [{"reservation_id": str(r["reservation_id"]), "amount_ore": r["amount_ore"], "requested_at": _iso(r["requested_at"]),
             "due_at": _iso(r["due_at"]), "overdue": now >= r["due_at"]} for r in rows]



async def settle_disputes(conn, *, at=None) -> dict:
    now = at or await repo.now(conn)
    done = {"cases_superseded": 0}
    rows = await repo.many(
        conn, """select b.reservation_id from app.dpp_session_disputes d join app.dpp_paid_booking b on b.id=d.booking_id
                  where not exists(select from app.dpp_dispute_outcomes o where o.dispute_ref=d.dispute_ref)
                    and exists(select from app.dpp_booking_money_events e where e.booking_id=d.booking_id and e.kind='objection_opened')
                    and not exists(select from app.dpp_booking_money_events x where x.booking_id=d.booking_id and x.kind = any(%s))""",
        (list(CASE_CLOSURES),))
    for row in rows:
        f = await _facts(conn, row["reservation_id"], lock=True)
        case = _case(f)
        if case and case["open"] and f["request"] is None:
            await _close_case_superseded(conn, f, now)
            done["cases_superseded"] += 1
    lost = await repo.many(
        conn, """select b.reservation_id from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
                   join app.dpp_paid_booking b on b.id=d.booking_id join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                   join app.dpp_reservations r on r.id=b.reservation_id
                  where o.outcome='lost' and o.credited_ore>=s.gross_ore and r.state='active' and r.starts_at > %s""", (now,))
    done["times_released"] = 0
    for row in lost:
        f = await _facts(conn, row["reservation_id"], lock=True)
        if f.get("transfer") is None:
            await _release_time(conn, f, now)
            done["times_released"] += 1
    return done


async def _dispute_queue(conn, now, actor) -> list[dict]:
    out = []
    rows = await repo.many(
        conn, """select b.reservation_id from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
                   join app.dpp_paid_booking b on b.id=d.booking_id join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                  where o.outcome='lost' and o.credited_ore < s.gross_ore order by o.closed_at""")
    for row in rows:
        f = await _facts(conn, row["reservation_id"])
        out.append({**projection(f, now, actor), "kind": "dispute_reconciliation", "actions": []})
    return out


# --- the buyer's early start (KV 5.3) and error recovery (S03n), slot 0216 -----------------------------------------

async def request_early_start(conn, buyer_id, reservation_id, command_id, *, at=None) -> dict:
    """KV 5.3: the buyer explicitly requests that the session starts within the withdrawal period and accepts that the
    right of withdrawal ends once the session has been performed in full."""
    async def decide(f, now, actor, cid):
        if actor != str(f["buyer"]) or "request_early_start" not in actions(f, now, actor):
            raise SessionError("not_offered", 409)
        await _record(conn, f, "early_start_requested", actor, cid, at=now)
    return await _command(conn, buyer_id, reservation_id, command_id, ("early_start_requested",), decide, at=at)


def _error_recovery_open(f) -> bool:
    d = _dispute(f)
    if f["request"] is not None or f["refund"] is not None or (d and d["state"] != "won") or "error_recovery" in f["events"]:
        return False
    return not (f.get("transfer") is not None and f.get("transferred") is None)


async def review_booking(conn, reviewer_id, reservation_id, *, at=None) -> dict:
    """S03n's lookup: a reviewer outside the parties' circle reads one booking by its ref before deciding; the only
    action offered is the error recovery, and only while its preconditions hold."""
    reviewer = str(reviewer_id)
    try:  # the grant first, so a ref reveals nothing to someone without it
        grant = await _grant(conn, reviewer)
    except Exception as exc:
        raise SessionError("decision_not_authorized", 403) from exc
    if grant is None:
        raise SessionError("decision_not_authorized", 403)
    f = await _facts(conn, reservation_id)
    if f["mode"] != "test":
        raise SessionError("not_found", 404)
    await _admit_reviewer(conn, reviewer, {**f, "events": {k: v for k, v in f["events"].items() if k != "objection_escalated"}})
    now = at or await repo.now(conn)
    return {**projection(f, now, reviewer), "actions": ["recover_error"] if _error_recovery_open(f) else []}


async def recover_error(conn, reviewer_id, reservation_id, command_id, *, reason: str, at=None) -> dict:
    """Record a single verified error cause and the corresponding refund for the buyer."""
    if reason not in ERROR_REASONS:
        raise SessionError("request_invalid", 422)
    reviewer = str(reviewer_id)
    try:
        cid = UUID(str(command_id))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    f = await _facts(conn, reservation_id, lock=True)
    await _admit_reviewer(conn, reviewer, {**f, "events": {k: v for k, v in f["events"].items() if k != "objection_escalated"}})
    now = at or await repo.now(conn)
    if await _replay(conn, cid, reviewer, ("error_recovery",), f["reservation_id"]) is None:
        if not _error_recovery_open(f):
            raise SessionError("state_conflict", 409)
        await _close_case_superseded(conn, f, now)
        event = await _record(conn, f, "error_recovery", reviewer, cid, at=now)
        await conn.execute("insert into app.dpp_error_recoveries(booking_id,event_id,reason,decided_at) values(%s,%s,%s,%s)",
                           (f["booking_id"], event["id"], reason, now))
        await _owe_refund(conn, f, event)
        await _release_time(conn, f, now)
        f = await _facts(conn, f["reservation_id"])
    return {**projection(f, now, reviewer), "actions": []}
