"""Version-bound M11 retention; no private text enters work records or receipts."""

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid5

from ..repositories import practice_report_retention as repo
from ..repositories import practice_reports as reports

HI_POLICY = "DPP-A12-RETENTION-2026-10-29-v1"
_NAMESPACE = UUID("43016496-3358-5507-a1ac-5fbc5c773e41")


@dataclass(frozen=True)
class PurgeResult:
    status: str
    erased: int = 0
    overdue: bool = False
    suppression_incidents: int = 0


def _scope_value(value):
    # A timestamptz instant must render identically in every process: psycopg
    # returns it in the session's TimeZone, so normalise to UTC explicitly.
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("naive_cutoff")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    return "" if value is None else str(value)


def operation_id(category, target, policy_ref, scopes):
    """Only opaque scope/time/policy identity; never a digest of answer content."""
    value = "|".join(
        [category, str(target), policy_ref]
        + sorted(
            ":".join(_scope_value(s.get(k)) for k in ("kind", "revision_id", "field_id", "cutoff"))
            for s in scopes
        )
    )
    return uuid5(_NAMESPACE, value)


def admitted_clock(row, category):
    return bool(row and row["category"] == category and row["retention_months"]
                and row["anchor_code"] == "first_saved_at")


async def purge_report(conn, report_id):
    row = await repo.report_policy(conn, report_id)
    if row is None:
        return PurgeResult("absent")
    pending = await repo.pending_review(conn, report_id)
    if not pending:
        # Lock-free fast path: a target whose due scopes are already receipted,
        # or with nothing due, is neither locked nor rewritten by a sweep.
        scopes = await repo.due_scopes(conn, report_id)
        if not scopes:
            return PurgeResult("not_due" if admitted_clock(row, "A12") else "no_clock_not_due")
        op = operation_id("A12", report_id, row["policy_ref"], scopes)
        if await repo.one(conn, "select id from app.dpp_body_purge_events where operation_id=%s", (op,)):
            return PurgeResult("already_purged")
    await conn.execute("select app.dpp_report_lock(%s,%s)", (report_id, row["learner_subject_id"]))
    row = await repo.report_policy(conn, report_id)
    if row["category"] != "A12" or (row["retention_months"] is not None and not admitted_clock(row,"A12")):
        return PurgeResult("blocked_policy")
    if row["expires_at"] != row["policy_expiry"]:
        return PurgeResult("blocked_policy")
    if row["exact_hi"] != (row["policy_ref"] == HI_POLICY) or (row["exact_hi"] and row["retention_months"] != 12):
        return PurgeResult("blocked_policy")
    scopes = await repo.due_scopes(conn, report_id)
    if not admitted_clock(row,"A12") and not scopes:
        # An older definition without its own admitted clock and nothing due
        # is expected, not a policy blocker; blocked_policy stays for deviations.
        if not pending:
            return PurgeResult("no_clock_not_due")
    erased = 0
    status = "not_due" if admitted_clock(row, "A12") else "no_clock_not_due"
    overdue = False
    if scopes:
        op = operation_id("A12", report_id, row["policy_ref"], scopes)
        event = await repo.one(conn, "select id from app.dpp_body_purge_events where operation_id=%s", (op,))
        instant = await reports.now(conn)
        overdue = any((instant - s["cutoff"]).total_seconds() > 86400 for s in scopes)
        if event:
            status = "already_purged"
            overdue = False
        elif row["exact_hi"]:
            erased = (await repo.one(conn, "select app.dpp_purge_report(%s,%s) as n", (report_id, op)))["n"]
            # A partial scope can already be physically absent (e.g. a later
            # accepted field order after an earlier whole-revision purge).
            # Native SQL then has no deletion to receipt; retain one truthful
            # operation receipt without manufacturing a second body mutation.
            await conn.execute(
                """insert into app.dpp_body_purge_events(category,target_ref,policy_ref,operation_id,reason_code,outcome)
                values('A12',%s,%s,%s,'accepted_scope_or_retention','already_absent')
                on conflict(operation_id) do nothing""",
                (report_id,row["policy_ref"],op),
            )
            status = "purged"
        else:
            # Earlier definitions consume only their own explicit admitted clock.
            # In particular, no HI 90-day suppression lifetime is copied here.
            erased = await repo.purge_bodies(conn, report_id)
            await conn.execute(
                """insert into app.dpp_body_purge_events(category,target_ref,policy_ref,operation_id,reason_code,outcome)
                values('A12',%s,%s,%s,'admitted_scope_or_retention',%s)""",
                (report_id, row["policy_ref"], op, "purged" if erased else "already_absent"),
            )
            status = "purged"
    _, incidents = await repo.clean_suppressions(conn, report_id) if row["exact_hi"] else (0, 0)
    if status == "purged" or pending:
        # The dependency registry is rewritten only when this transaction
        # changed something or a review was due, never on an idle sweep.
        await repo.refresh_dependencies(conn, report_id)
    return PurgeResult(status, erased, overdue, incidents)


async def purge_note(conn, revision_id):
    row = await repo.note_policy(conn, revision_id)
    if row is None:
        return PurgeResult("absent")
    booking = await reports.booking(conn, row["booking_id"])
    await reports.lock_booking(conn, row["author_subject_id"], booking)
    row = await repo.note_policy(conn, revision_id)
    if row["category"] != "A13" or (row["retention_months"] is not None and not admitted_clock(row,"A13")):
        return PurgeResult("blocked_policy")
    instant = await reports.now(conn)
    if row["accepted_purge_at"] is not None:
        removed = await conn.execute("delete from app.dpp_response_note_bodies where revision_id=%s",(revision_id,))
        return PurgeResult("already_purged",removed.rowcount)
    if row["deadline"] is None:
        return PurgeResult("blocked_policy")
    if row["deadline"] > instant:
        return PurgeResult("not_due")
    op = operation_id("A13", revision_id, row["policy_ref"], [{"cutoff": row["deadline"]}])
    if await repo.one(conn, "select id from app.dpp_body_purge_events where operation_id=%s", (op,)):
        return PurgeResult("already_purged")
    exists = await repo.one(conn, "select revision_id from app.dpp_response_note_bodies where revision_id=%s", (revision_id,))
    await conn.execute(
        """insert into app.dpp_body_purge_events(category,target_ref,revision_ref,policy_ref,operation_id,reason_code,outcome)
        values('A13',%s,%s,%s,%s,'admitted_retention',%s)""",
        (row["response_event_id"], revision_id, row["policy_ref"], op, "purged" if exists else "already_absent"),
    )
    removed = await conn.execute("delete from app.dpp_response_note_bodies where revision_id=%s", (revision_id,))
    return PurgeResult("purged", removed.rowcount, (instant-row["deadline"]).total_seconds()>86400)


@dataclass(frozen=True, repr=False)
class RestoreJournal:
    """Trusted current database evidence, kept in memory in the isolated tool.

    This is not a user-provided JSON API, and contains neither bodies nor variants.
    Cutoffs/orders are replayed before bodies are removed and before admission.
    """
    account_cutoffs: tuple
    erasures: tuple
    note_purges: tuple
    suppressions: tuple = ()
    practice_terms_erasures: tuple = ()


async def export_restore_journal(conn):
    return RestoreJournal(
        tuple(await repo.many(conn, "select subject_id,cutoff_at,source_state from app.dpp_report_account_cutoffs")),
        tuple(await repo.many(conn, """select id,report_id,revision_id,field_id,actor_subject_id,decision_ref,
          command_id,effective_at from app.dpp_report_erasure_orders""")),
        # Every receipt (A12 and A13) travels; A12 receipts carry the original
        # purge instants so restored suppressions keep their 90-day window.
        tuple(await repo.many(conn, """select id,category,target_ref,revision_ref,field_key,policy_ref,
          operation_id,occurred_at,reason_code,outcome from app.dpp_body_purge_events""")),
        tuple(await repo.many(conn, """select s.id,s.report_id,s.revision_id,s.field_id,e.operation_id,s.policy_ref,
          s.purged_at,s.expires_at,s.backup_horizon_verified_at,s.pending_restore,s.incident_ref,s.next_review_at
          from app.dpp_report_restore_suppressions s join app.dpp_body_purge_events e on e.id=s.purge_event_id""")),
        tuple(await repo.practice_terms_erasure_journal(conn)),
    )


async def reapply_restore_journal(conn, journal, *, isolated, application_access_enabled, downstream_jobs_enabled):
    if not isinstance(journal, RestoreJournal) or not isolated or application_access_enabled or downstream_jobs_enabled:
        raise ValueError("restore_isolation_required")
    if journal.practice_terms_erasures:
        # The trusted current journal is separate from the stale backup. The
        # marker has no receipt id, booking id, terms version or acceptance time.
        # A savepoint restores the context on failure without masking the
        # original SQL error with a statement in an aborted transaction.
        async with conn.transaction():
            previous = await repo.one(conn, """select coalesce(
              current_setting('app.dpp_practice_terms_restore',true),'') as value""")
            await conn.execute("select set_config('app.dpp_practice_terms_restore','on',true)")
            for item in journal.practice_terms_erasures:
                # Missing canonical account evidence stops restore; never drop
                # a current erasure marker merely because the backup is older.
                await conn.execute(
                    "select app.dpp_erase_practice_terms_receipts(%s,%s)",
                    (item["receipt_owner_user_id"], item["account_closed_at"]),
                )
            await conn.execute("select set_config('app.dpp_practice_terms_restore',%s,true)",
                               (previous["value"],))
    for item in journal.account_cutoffs:
        await conn.execute(
            """insert into app.dpp_report_account_cutoffs(subject_id,cutoff_at,source_state)
            select %s,%s,%s where exists(select 1 from app.auth_subjects where user_id=%s)
            on conflict(subject_id) do nothing""",
            (item["subject_id"], item["cutoff_at"], item["source_state"], item["subject_id"]),
        )
    for item in journal.erasures:
        # A revision the backup never had has no bodies to purge; its order is
        # skipped instead of failing the whole replay on the revision FK.
        await conn.execute(
            """insert into app.dpp_report_erasure_orders(id,report_id,revision_id,field_id,actor_subject_id,
              decision_ref,command_id,effective_at) select %s,%s,%s,%s,%s,%s,%s,%s
              where exists(select 1 from app.dpp_practice_reports where id=%s)
              and (%s::uuid is null or exists(select 1 from app.dpp_report_revisions where id=%s and report_id=%s))
              on conflict(command_id) do nothing""",
            tuple(item[k] for k in ("id","report_id","revision_id","field_id","actor_subject_id","decision_ref","command_id","effective_at"))+(item["report_id"],item["revision_id"],item["revision_id"],item["report_id"]),
        )
    for item in journal.note_purges:
        target_table = "app.dpp_response_events" if item["category"] == "A13" else "app.dpp_practice_reports"
        if item["category"] not in ("A12", "A13"):
            continue
        await conn.execute(
            f"""insert into app.dpp_body_purge_events(id,category,target_ref,revision_ref,field_key,policy_ref,
              operation_id,occurred_at,reason_code,outcome) select %s,%s,%s,%s,%s,%s,%s,%s,%s,%s
              where exists(select 1 from {target_table} where id=%s)
              on conflict do nothing""",
            tuple(item[k] for k in ("id","category","target_ref","revision_ref","field_key","policy_ref","operation_id","occurred_at","reason_code","outcome"))+(item["target_ref"],),
        )
    for item in journal.suppressions:
        # The marker keeps its original purge instant; its receipt is resolved by
        # operation id because the backup may hold the same receipt under another id.
        await conn.execute(
            """insert into app.dpp_report_restore_suppressions(id,report_id,revision_id,field_id,purge_event_id,policy_ref,
              purged_at,expires_at,backup_horizon_verified_at,pending_restore,incident_ref,next_review_at)
              select %s,%s,%s,%s,e.id,%s,%s,%s,%s,%s,%s,%s from app.dpp_body_purge_events e
              where e.operation_id=%s and exists(select 1 from app.dpp_practice_reports where id=%s)
              and (%s::uuid is null or exists(select 1 from app.dpp_report_revisions where id=%s and report_id=%s))
              on conflict do nothing""",
            (item["id"],item["report_id"],item["revision_id"],item["field_id"],item["policy_ref"],item["purged_at"],item["expires_at"],
             item["backup_horizon_verified_at"],item["pending_restore"],item["incident_ref"],item["next_review_at"],
             item["operation_id"],item["report_id"],item["revision_id"],item["revision_id"],item["report_id"]),
        )
    removed = 0
    for row in await repo.many(conn, "select id,learner_subject_id from app.dpp_practice_reports order by id"):
        await conn.execute("select app.dpp_report_lock(%s,%s)", (row["id"],row["learner_subject_id"]))
        removed += await repo.purge_bodies(conn,row["id"])
        # A stop that fell after the backup but was never receipted gets its
        # truthful receipt and 90-day marker now; receipted scopes are no-ops.
        await purge_report(conn, row["id"])
    deleted = await conn.execute(
        """delete from app.dpp_response_note_bodies b using app.dpp_response_note_revisions n
        where n.id=b.revision_id and exists(select 1 from app.dpp_body_purge_events p
          where p.category='A13' and p.target_ref=n.response_event_id and p.policy_ref=n.policy_ref
          and (p.revision_ref is null or p.revision_ref=n.id))"""
    )
    await require_practice_terms_erasure_ready(conn)
    return PurgeResult("restore_reapplied_access_still_closed", removed+deleted.rowcount)


async def require_practice_terms_erasure_ready(conn):
    """No mutation: old receipts must be reconciled before app/jobs can open."""
    try:
        row = await repo.pending_practice_terms_receipts(conn)
    except Exception:
        raise RuntimeError("practice_terms_receipt_erasure_state_unknown") from None
    count = row.get("pending_count") if isinstance(row, dict) else None
    if type(count) is not int or count < 0:
        raise RuntimeError("practice_terms_receipt_erasure_state_unknown")
    if count:
        raise RuntimeError("practice_terms_receipt_erasure_pending")
