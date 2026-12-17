
import asyncio
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from ..db import pool
from ..repositories import connect as repo
from . import connect_account_service as service
from . import connect_provider_adapter as adapter

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=10), timedelta(hours=1), timedelta(hours=6))
CREATE_TIMEOUT_SECONDS = 30
CRASH_DETECTION_SECONDS = CREATE_TIMEOUT_SECONDS + 90
# Stripe may prune a key after 24 hours. Leave time for the create call to finish.
SAFE_REPLAY_WINDOW = timedelta(hours=24, seconds=-CRASH_DETECTION_SECONDS)


def _svc(conn):
    return service.ConnectService(conn)


async def creation_allowed(f, creation):
    if creation["mode"] != f["mode"] or not f["cleared"]:
        return False
    if creation["origin"] == "teacher_request":
        return service.TEACHER_GROUPS_LIT and f["active"] and f["teacher"] and not f["suspension_persists"]
    if creation["origin"] == "probe":
        from ..routes import pro as pro_routes

        base = f["active"] and not f["teacher"] and not f["suspension_persists"]
        other_creation = f["creation"] is not None and str(f["creation"]["id"]) != str(creation["id"])
        return (base and creation["probe_operation_ref"] is not None and not pro_routes.MEMBER_GROUPS_LIT
                and f["open_binding"] is None and not other_creation)
    return service.member_lit() and f["pro_seller"]


def _in_flight(rows):
    """The last row is a create booked as started with no outcome row after it."""
    return bool(rows) and rows[-1]["operation"] == "create" and rows[-1]["status_class"] == "started"


def _crashed(rows, now):
    """In flight past the call's own timeout and margin: a crash, reconcile before anything else."""
    return _in_flight(rows) and now >= rows[-1]["occurred_at"] + timedelta(seconds=CRASH_DETECTION_SECONDS)


def _nothing_created(rows):
    if _in_flight(rows) or any(r["status_class"] in ("found", "completed") for r in rows):
        return False
    for index, row in enumerate(rows):
        if row["status_class"] == "unknown" and not any(
                later["operation"] in ("reconcile", "restart") and later["status_class"] == "absent" for later in rows[index + 1:]):
            return False
    return True


async def cancel_if_nothing_created(conn, creation):
    if creation is None or creation["state"] in ("completed", "cancelled"):
        return False
    if creation["sent_at"] is not None:
        rows = await repo.attempts(conn, creation["id"])
        if _unsettled_prefill(rows) or not _nothing_created(rows):
            return False
    await repo.set_creation_state(conn, creation["id"], "cancelled")
    return True


def _since_restart(rows):
    """The attempts after the latest C5A-S03g restart row; a restart resets the schedule."""
    for index in range(len(rows) - 1, -1, -1):
        if rows[index]["operation"] == "restart":
            return rows[index + 1:]
    return rows


def _failed_count(rows):
    """Create calls since the latest restart that made no account: refused ones and unknown
    ones settled absent alike, so the schedule and the ceiling count every fruitless call."""
    return sum(1 for a in _since_restart(rows) if a["operation"] == "create" and a["status_class"] in ("failed", "unknown"))


async def _due(conn, creation):
    rows = await repo.attempts(conn, creation["id"])
    if _in_flight(rows):
        return _crashed(rows, await repo.now(conn)), rows
    recent = _since_restart(rows)
    failed = _failed_count(rows)
    if not recent or failed == 0:
        return True, rows
    delay = RETRY_DELAYS[min(failed, len(RETRY_DELAYS)) - 1]
    return await repo.now(conn) >= recent[-1]["occurred_at"] + delay, rows


async def _bind(conn, creation, account_id, account, *, read_started_at, user_active):
    choice = await repo.one(conn, "select occurred_at from app.pro_choice_events where id=%s", (creation["yes_event_id"],))
    binding = await repo.insert_binding(conn, user_id=creation["user_id"], provider_account_id=account_id, mode=creation["mode"],
                                        configuration_version=creation["configuration_version"], origin=creation["origin"],
                                        creation_id=creation["id"], yes_event_id=creation["yes_event_id"],
                                        yes_occurred_at=choice["occurred_at"] if choice else None)
    await repo.set_creation_state(conn, creation["id"], "completed")
    read = adapter.ReadOutcome("found" if account is not None else "unknown", account=account, read_started_at=read_started_at)
    await service.record_observation(conn, binding, read, source="creation")
    if not user_active:
        await service.open_or_complement_case(conn, binding["id"], cause="account_closure", source_ref=str(creation["user_id"]))
    return binding


async def _escalate(conn, creation, attempt_no):
    ref = uuid4()
    await repo.insert_attempt(conn, creation["id"], attempt_no=attempt_no, operation="create", status_class="escalated", escalation_ref=ref)
    await repo.set_creation_state(conn, creation["id"], "escalated", escalation_ref=ref)
    logger.warning("DPP P04 creation_escalated")


async def reconcile(conn, creation, *, attempt_no, operation="reconcile"):
    kind, account_id = await adapter.PROVIDER.find_by_creation_ref(str(creation["metadata_ref"]))
    if kind == "found" and account_id and await repo.binding_by_account(conn, account_id, creation["mode"]) is not None:
        # AC03: a provider account lives in at most one binding; a cross-bound hit is not a result.
        logger.warning("DPP P04 reconcile_cross_bound_account")
        kind, account_id = "undetermined", None
    status = {"found": "found", "absent": "absent"}.get(kind, "unknown")
    attempt = await repo.insert_attempt(conn, creation["id"], attempt_no=attempt_no, operation=operation, status_class=status)
    if kind == "found" and account_id:
        subject = await repo.subject(conn, str(creation["user_id"]))
        await _bind(conn, creation, account_id, None, read_started_at=datetime.now(timezone.utc),
                    user_active=bool(subject and subject["deletion_state"] == "active"))
    return status, attempt


def _attempt_witness(svc, provider_key, number):
    # UUIDv8 distinguishes a checked request from older randomly named attempt rows.
    raw = bytearray(svc.mac("connect-create-attempt-v1", [str(provider_key), number])[:16])
    raw[6] = (raw[6] & 0x0f) | 0x80
    raw[8] = (raw[8] & 0x3f) | 0x80
    return UUID(bytes=bytes(raw))


def _dispatches(rows):
    """Associate each committed start with its immediate provider result, if received."""
    results = []
    for index, row in enumerate(rows):
        if (row["operation"], row["status_class"]) == ("create", "started"):
            following = rows[index + 1] if index + 1 < len(rows) else None
            status = following["status_class"] if following and following["operation"] == "create" else None
            results.append((row, status))
    return results


def _unsettled_prefill(rows):
    # Empty inventory cannot settle a lost/in-flight POST for a new key,
    # including after No -> Yes, deletion, or an operator restart.
    dispatches = _dispatches(rows)
    protected = adapter.EMAIL_PREFILL_LEG.enabled or any(r["id"].version == 8 for r, _ in dispatches)
    return protected and any(status != "failed" for _, status in dispatches)


async def _prepare_create(conn, creation, rows, attempt_no):
    """Bind a provider key to the complete request within this subject's locked reservation."""
    dispatches = _dispatches(rows)
    sent = [row for row, _ in dispatches]
    metadata = str(creation["metadata_ref"])
    if not adapter.EMAIL_PREFILL_LEG.enabled:
        if any(r["id"].version == 8 for r in sent):
            return None
        return adapter.create_account_payload(creation_metadata_ref=metadata), str(creation["request_ref"]), None
    if not (adapter.PROVIDER_IDEMPOTENCY_LEG.enabled and adapter.METADATA_REF_LEG.enabled):
        return None
    email = await repo.prefill_email(conn, creation["user_id"])
    if not isinstance(email, str) or not email.strip():
        return None
    payload = adapter.create_account_payload(creation_metadata_ref=metadata, email=email)
    svc = _svc(conn)
    # A keyed verifier depends on personal data. Neither address nor payload is
    # recoverable from the stored attempt UUID or the opaque key sent to Stripe.
    key = UUID(bytes=svc.mac("connect-create-wire-v1", [str(creation["request_ref"]), payload])[:16], version=4)
    if creation["sent_at"] is not None and not (dispatches and all(status == "failed" for _, status in dispatches)):
        if any(status not in ("failed", "unknown") for _, status in dispatches):
            return None
        if not sent or _attempt_witness(svc, key, sent[-1]["attempt_no"]) != sent[-1]["id"]:
            return None
        if await repo.now(conn) >= creation["sent_at"] + SAFE_REPLAY_WINDOW:
            return None
    return payload, str(key), _attempt_witness(svc, key, attempt_no)


async def attempt_creation(creation_id, *, counts):
    """One create attempt in three steps: admit under the lock, call outside it, book under it."""
    async with pool.connection() as conn:
        async with conn.transaction():
            creation = await repo.creation(conn, creation_id)
            if creation is None or creation["state"] != "pending":
                counts["skipped"] += 1
                return
            await repo.lock(conn, [str(creation["user_id"])])
            creation = await repo.creation(conn, creation_id)
            if creation["state"] != "pending":
                counts["skipped"] += 1
                return
            f = await _svc(conn).facts(str(creation["user_id"]))
            due, rows = await _due(conn, creation)
            if not due:
                counts["waiting"] += 1
                return
            attempt_no = len(rows) + 1
            if _in_flight(rows):
                status, _ = await reconcile(conn, creation, attempt_no=attempt_no)
                if status == "unknown":
                    await repo.set_creation_state(conn, creation["id"], "escalated", escalation_ref=uuid4())
                    logger.warning("DPP P04 creation_escalated")
                counts["reconciled_" + status] += 1
                return
            if not (await creation_allowed(f, creation) and not f["probe_binding_open"]):
                if await cancel_if_nothing_created(conn, creation):
                    counts["cancelled"] += 1
                elif _unsettled_prefill(rows):
                    status, _ = await reconcile(conn, creation, attempt_no=attempt_no)
                    if status != "found":
                        await _escalate(conn, creation, attempt_no + 1)
                    counts["reconciled_" + status] += 1
                else:
                    counts["blocked"] += 1
                return
            if _failed_count(rows) >= MAX_ATTEMPTS:
                await _escalate(conn, creation, attempt_no)
                counts["escalated"] += 1
                return
            prepared = await _prepare_create(conn, creation, rows, attempt_no)
            if prepared is None:
                if creation["sent_at"] is not None:
                    result, _ = await reconcile(conn, creation, attempt_no=attempt_no)
                    if result == "found":
                        counts["reconciled_found"] += 1
                        return
                    attempt_no += 1
                await _escalate(conn, creation, attempt_no)
                counts["escalated"] += 1
                return
            payload, request_ref, witness = prepared
            await repo.insert_attempt(conn, creation["id"], attempt_no=attempt_no, operation="create",
                                      status_class="started", attempt_id=witness)
            await repo.mark_creation_sent(conn, creation["id"])
    started = datetime.now(timezone.utc)
    try:
        outcome = await asyncio.wait_for(adapter.PROVIDER.create_account(payload, idempotency_key=request_ref), timeout=CREATE_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        outcome = adapter.CreateOutcome("unknown", error_class=type(exc).__name__)
    async with pool.connection() as conn:
        async with conn.transaction():
            await repo.lock(conn, [str(creation["user_id"])])
            creation = await repo.creation(conn, creation_id)
            if creation["state"] == "completed":
                # Another worker recovered the account while this response was in transit.
                counts["already_bound"] += 1
                return
            next_no = len(await repo.attempts(conn, creation["id"])) + 1
            subject = await repo.subject(conn, str(creation["user_id"]))
            user_active = bool(subject and subject["deletion_state"] == "active")
            if outcome.kind == "created":
                await repo.insert_attempt(conn, creation["id"], attempt_no=next_no, operation="create", status_class="completed")
                await _bind(conn, creation, outcome.account_id, outcome.account, read_started_at=started, user_active=user_active)
                counts["created"] += 1
            elif outcome.kind == "failed":
                await repo.insert_attempt(conn, creation["id"], attempt_no=next_no, operation="create", status_class="failed")
                counts["failed"] += 1
                counts["failed_class:" + (outcome.error_class or "unknown")] += 1
                # another machine may already have escalated this reservation past the
                # detection window; the failed outcome is booked, never escalated twice
                if creation["state"] == "pending" and _failed_count(await repo.attempts(conn, creation["id"])) >= MAX_ATTEMPTS:
                    await _escalate(conn, creation, next_no + 1)
                    counts["escalated"] += 1
            else:
                await repo.insert_attempt(conn, creation["id"], attempt_no=next_no, operation="create", status_class="unknown")
                status, _ = await reconcile(conn, creation, attempt_no=next_no + 1)
                if status == "unknown":
                    await repo.set_creation_state(conn, creation["id"], "escalated", escalation_ref=uuid4())
                    logger.warning("DPP P04 creation_escalated")
                    counts["escalated"] += 1
                else:
                    counts["reconciled_" + status] += 1


async def restart(conn, creation, f):
    """C5A-S03g under the operator's lock: reconciliation first, a new create only when
    the account is confirmed absent and the creation conditions hold; never otherwise."""
    rows = await repo.attempts(conn, creation["id"])
    attempt_no = len(rows) + 1
    allowed = await creation_allowed(f, creation) and not f["probe_binding_open"] and f["active"]
    if creation["sent_at"] is None:
        if allowed:
            await repo.set_creation_state(conn, creation["id"], "pending")
            return await repo.insert_attempt(conn, creation["id"], attempt_no=attempt_no, operation="restart", status_class="started")
        await repo.set_creation_state(conn, creation["id"], "cancelled")
        return await repo.insert_attempt(conn, creation["id"], attempt_no=attempt_no, operation="restart", status_class="absent")
    status, attempt = await reconcile(conn, creation, attempt_no=attempt_no, operation="restart")
    if status == "absent":
        if allowed:
            await repo.set_creation_state(conn, creation["id"], "pending")
        elif not _unsettled_prefill(rows):
            await repo.set_creation_state(conn, creation["id"], "cancelled")
    return attempt


async def _cancel_taken_back(conn, f, event, *, origins):
    """Cancel what this fact took back, an account asked for before it, and what may no longer be
    created. An account asked for after the fact stands, however late the fact is read."""
    creation = f["creation"]
    if creation is None:
        return False
    taken_back = creation["origin"] in origins and creation["reserved_at"] <= event["occurred_at"]
    if not taken_back and await creation_allowed(f, creation):
        return False
    return await cancel_if_nothing_created(conn, creation)


async def consume_choice(conn, event, counts):
    user_id = str(event["user_id"])
    await repo.lock(conn, [user_id])
    if await repo.position(conn, "pro_choice", event["id"]):
        return
    f = await _svc(conn).facts(user_id)
    if event["choice"]:
        await service.lapse_member_requests_on_yes(conn, user_id, f["mode"])
        counts["yes_recorded"] += 1
    elif await _cancel_taken_back(conn, f, event, origins=("ja_fact",)):  # a teacher's own request rests on no answer
        counts["no_cancelled"] += 1
    await repo.insert_position(conn, "pro_choice", event["id"])


async def consume_suspension(conn, event, counts):
    """A suspension cancels an unsent creation; a lifted one starts nothing (the member asks again)."""
    user_id = str(event["user_id"])
    await repo.lock(conn, [user_id])
    if await repo.position(conn, "pro_status", event["id"]):
        return
    if event["to_status"] == "suspended" and await _cancel_taken_back(
            conn, await _svc(conn).facts(user_id), event, origins=("ja_fact", "teacher_request")):
        counts["suspension_cancelled"] += 1
    await repo.insert_position(conn, "pro_status", event["id"])


async def consume_awaiting(conn, creation, counts):
    await repo.lock(conn, [str(creation["user_id"])])
    creation = await repo.creation(conn, creation["id"])
    if creation["state"] != "awaiting_probe_closure":
        return
    f = await _svc(conn).facts(str(creation["user_id"]))
    if f["probe_binding_open"]:
        return
    if await creation_allowed(f, creation) and f["open_ja_binding"] is None:
        await repo.set_creation_state(conn, creation["id"], "pending")
        counts["probe_released"] += 1
    else:
        await repo.set_creation_state(conn, creation["id"], "cancelled")
        counts["probe_cancelled"] += 1


async def run_once(*, batch_size=100):
    counts = Counter()
    async with pool.connection() as conn:
        choices = await repo.unprocessed_choice_events(conn, limit=batch_size)
        statuses = await repo.unprocessed_suspension_events(conn, limit=batch_size)
        awaiting = await repo.awaiting_probe_closure_creations(conn, limit=batch_size)
    for consume, event in [(consume_choice, e) for e in choices] + [(consume_suspension, e) for e in statuses]:
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    await consume(conn, event, counts)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
    for creation in awaiting:
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    await consume_awaiting(conn, creation, counts)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
    async with pool.connection() as conn:
        pending = await repo.pending_creations(conn, limit=batch_size)
    for creation in pending:
        try:
            await attempt_creation(creation["id"], counts=counts)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
    return dict(counts)


async def create_probe_account(conn, *, user_id, probe_operation_ref):
    from ..routes import pro as pro_routes

    if pro_routes.MEMBER_GROUPS_LIT:
        raise service.ConnectError("state_conflict")
    user_id = str(user_id)
    await repo.lock(conn, [user_id])
    f = await _svc(conn).facts(user_id)
    if not f["cleared"] or not f["active"] or f["teacher"] or f["suspension_persists"]:
        raise service.ConnectError("state_conflict")
    if f["open_binding"] is not None or f["creation"] is not None:
        raise service.ConnectError("state_conflict")
    return await repo.insert_creation(conn, user_id, origin="probe", mode=f["mode"],
                                      configuration_version=adapter.CONFIGURATION_VERSION, state="pending",
                                      probe_operation_ref=str(probe_operation_ref))
