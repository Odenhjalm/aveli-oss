
import logging
from datetime import datetime, timezone

from ..repositories import connect as repo
from ..repositories import pro as pro_repo
from . import swedish_time

logger = logging.getLogger(__name__)
DORMANT_AFTER_MONTHS = 6
REVIEW_AFTER_MONTHS = 24
# The sweep's clock. Proofs that need months to pass set this instead of rewriting the
# substrate's pinned timestamps; production never sets it.
CLOCK_OVERRIDE = None


def current_time():
    return CLOCK_OVERRIDE or datetime.now(timezone.utc)


class ActivitySourceUnreadable(RuntimeError):
    pass


def persisting_suspension(decisions):
    from .pro_service import persisting_suspension as _persisting

    return _persisting(decisions) is not None


async def in_population(conn, binding, *, latest_answer=None, suspension_persists=None):
    if binding["origin"] not in ("ja_fact", "teacher_request") or binding["closed_at"] is not None:
        return False
    user_id = str(binding["user_id"])
    subject = await repo.subject(conn, user_id)
    if subject and subject["role"] == "teacher" and subject["deletion_state"] == "active":
        return False

    if await repo.has_active_credential(conn, user_id):
        if latest_answer is None:
            choice = await pro_repo.latest_choice(conn, user_id)
            latest_answer = None if choice is None else ("yes" if choice["choice"] else "no")
        if suspension_persists is None:
            suspension_persists = (await pro_repo.stored_status(conn, user_id) == "suspended"
                                   or persisting_suspension(await pro_repo.decisions(conn, user_id)))
        return latest_answer == "no" and not suspension_persists
    return True


async def anchor(conn, binding):
    try:
        activity = await repo.last_activity(conn, str(binding["user_id"]))
    except Exception as exc:
        raise ActivitySourceUnreadable(type(exc).__name__) from None
    candidates = [binding["bound_at"]]
    if activity is not None:
        candidates.append(activity["last_activity_at"])
    anchor_at = max(candidates)
    # §5.3: for a subject whose diploma was revoked the anchor is never earlier than the
    # latest revocation, also when the account re-enters the population through (c).
    revoked_at = await repo.latest_revocation_at(conn, str(binding["user_id"]))
    if revoked_at is not None and revoked_at > anchor_at:
        anchor_at = revoked_at
    return anchor_at


def dormant_from(anchor_at: datetime) -> datetime:
    return swedish_time.swedish_midnight_after(swedish_time.add_swedish_calendar_months(anchor_at, DORMANT_AFTER_MONTHS))


def review_due_from(start_at: datetime) -> datetime:
    return swedish_time.swedish_midnight_after(swedish_time.add_swedish_calendar_months(start_at, REVIEW_AFTER_MONTHS))


async def review_start(conn, binding, anchor_at):
    reviews = await repo.reviews(conn, binding["id"])
    retains = [r["decided_at"] for r in reviews if r["outcome"] == "retain"]
    start = anchor_at
    if retains and max(retains) > start:
        start = max(retains)
    return start


async def state(conn, binding, *, now=None, latest_answer=None, suspension_persists=None):
    """Derived Q19 state for one binding: population, anchor, dormancy and review due.

    Returns a dict or raises ActivitySourceUnreadable. A review case exists exactly when
    the binding is in the population, 24 calendar months passed from the review start
    without activity, and no retain review was decided after that start (no table holds
    the case; C5A-A08 holds the decisions).
    """
    now = now or current_time()
    population = await in_population(conn, binding, latest_answer=latest_answer, suspension_persists=suspension_persists)
    anchor_at = await anchor(conn, binding)
    end = await repo.dormancy_end(conn, binding["id"])
    dormant = end is not None and end["action"] == "start"
    dormant_at = dormant_from(anchor_at)
    start = await review_start(conn, binding, anchor_at)
    due_at = review_due_from(start)
    review_due = population and now >= due_at
    return {
        "in_population": population,
        "anchor_at": anchor_at,
        "dormant": dormant,
        "dormant_from": dormant_at,
        "dormancy_event": end,
        "review_start": start,
        "review_due_at": due_at,
        "review_due": review_due,
    }


async def apply(conn, binding, *, now=None):
    """Book the Vilande transitions a sweep finds; returns the booked event or None."""
    now = now or current_time()
    await repo.lock(conn, [str(binding["user_id"])])
    current = await repo.binding(conn, binding["id"])
    if current is None or current["closed_at"] is not None:
        return None
    s = await state(conn, current, now=now)
    if s["dormant"]:
        event = s["dormancy_event"]
        if not s["in_population"]:
            return await repo.insert_dormancy_event(conn, current["id"], action="end", cause="population_exit", anchor_at=s["anchor_at"])
        if s["anchor_at"] > event["anchor_at"]:
            # Activity since the start, also a plain logged-in visit (C5A-N59).
            return await repo.insert_dormancy_event(conn, current["id"], action="end", cause="new_activity", anchor_at=s["anchor_at"])
        return None
    if s["in_population"] and now >= s["dormant_from"]:
        # A late job books the actual Vilande instant through the anchor, never "now" (AC08).
        return await repo.insert_dormancy_event(conn, current["id"], action="start", cause="inactivity", anchor_at=s["anchor_at"])
    return None


async def run_once(pool, *, limit=500):
    counts = {"checked": 0, "started": 0, "ended": 0, "unreadable": 0, "retry_pending": 0}
    async with pool.connection() as conn:
        bindings = await repo.open_bindings(conn, limit=limit)
    for binding in bindings:
        if binding["origin"] not in ("ja_fact", "teacher_request"):
            continue
        counts["checked"] += 1
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    event = await apply(conn, binding)
            if event is not None:
                counts["started" if event["action"] == "start" else "ended"] += 1
        except ActivitySourceUnreadable:
            counts["unreadable"] += 1
        except Exception as exc:
            counts["retry_pending"] += 1
            logger.warning("DPP P04 dormancy_retry_pending class=%s", type(exc).__name__)
    if counts["unreadable"]:
        logger.warning("DPP P04 activity_source_unreadable count=%d", counts["unreadable"])
    return counts
