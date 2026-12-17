"""C6 A01/A07 lifecycle, private own export and isolated restore admission.

Native slot 231 owns retention deadlines, exact preservation, immutable receipt
exceptions and restore reconciliation. This module never broadens those rules.
A current journal is an operationally trusted input outside the backup boundary;
a digest alone cannot establish that it is current. Every opening/restore attempt
uses a new independently supplied UUID. Missing trusted evidence keeps it closed.
"""

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import secrets
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..config import settings
from ..repositories import pro as repo
from . import teacher_session_service as sessions

EXPORT_PAGE_SIZE = 100
EXPORT_AAD = b"aveli-marketplace-listing-own-export-v1"
JOURNAL_FORMAT = "aveli.marketplace-listing.lifecycle.v1"
_SHA = re.compile(r"[0-9a-f]{64}")
_EXPORT_FIELDS = frozenset({
    "actor", "export_ref", "exported_at", "file_name", "through", "after",
    "digest", "total", "delivered",
})


def enabled():
    from ..routes import seller_directory
    return any((
        seller_directory.MEMBER_READ_LIT,
        seller_directory.MEMBER_WRITE_LIT,
        seller_directory.PRIVACY_WITHDRAW_LIT,
    ))


async def acquire_fence(conn):
    """Acquire the common shared fence before every canonical subject lock."""
    await conn.execute("select app.marketplace_listing_lock()")


def _expected():
    attempt = getattr(settings, "seller_listing_restore_attempt_id", None)
    digest = getattr(settings, "seller_listing_restore_checkpoint_sha256", None)
    try:
        if not isinstance(attempt, str) or str(UUID(attempt)) != attempt:
            raise ValueError()
        if not isinstance(digest, str) or _SHA.fullmatch(digest) is None:
            raise ValueError()
        return UUID(attempt), digest
    except (ValueError, TypeError, AttributeError):
        raise RuntimeError("seller_listing_lifecycle_not_ready") from None


async def require_opening_ready(conn):
    """Read-only admission; never repairs or trusts a backup-local ready row."""
    attempt, digest = _expected()
    try:
        await acquire_fence(conn)
        result = await repo.one(
            conn, "select app.marketplace_listing_restore_ready(%s,%s) as ready",
            (attempt, digest),
        )
    except Exception:
        raise RuntimeError("seller_listing_lifecycle_state_unknown") from None
    if not result or result["ready"] is not True:
        raise RuntimeError("seller_listing_lifecycle_not_ready")


async def require_runtime_ready(conn):
    try:
        await require_opening_ready(conn)
    except RuntimeError:
        raise sessions.SessionError("lifecycle_unavailable", 503) from None


async def sync_subject(conn, seller):
    await conn.execute("select app.marketplace_listing_sync(%s)", (str(seller),))


async def purge_subject(conn, seller):
    result = await repo.one(
        conn, "select * from app.marketplace_listing_purge(%s)", (str(seller),),
    )
    return {key: int(result[key]) for key in ("removed_choices", "removed_commands", "held")}


async def discover_subjects(conn, *, after=None, limit=100):
    if not 1 <= limit <= 500:
        raise ValueError("invalid_worker_bounds")
    return await repo.many(
        conn, """select seller_user_id from (
          select seller_user_id from app.marketplace_listing_lifecycle_state
          union select seller_user_id from app.marketplace_listing_choices
          union select actor_subject_id from app.dpp_commands where domain='marketplace_listing'
        ) s where (%s::uuid is null or seller_user_id>%s::uuid)
        order by seller_user_id limit %s""", (after, after, limit),
    )


async def retention_status(conn):
    """Scalar observations only; an observation failure is never reported as zero."""
    return await repo.one(
        conn, """select
          (select count(*) from app.marketplace_listing_choices c
           join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
           join app.marketplace_listing_lifecycle_state s on s.seller_user_id=c.seller_user_id
           where least(f.superseded_at,s.account_closed_at)+interval '720 hours'<=clock_timestamp()
             and not exists(select 1 from app.marketplace_listing_legal_holds h
                            where h.choice_id=c.id and h.released_at is null)) as overdue_choices,
          (select count(*) from app.marketplace_listing_legal_holds
           where released_at is null and review_at<=clock_timestamp()) as hold_reviews_due,
          (select count(*) from app.marketplace_listing_choices c
           left join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
           where f.choice_id is null) as unsynchronized_choices""",
    )


@dataclass(frozen=True, repr=False)
class RestoreJournal:
    """Exact private bytes; never use this record as the public own export."""
    text: str
    attempt_id: UUID
    sha256: str


def _isolated(*, isolated, application_access_enabled, downstream_jobs_enabled):
    if isolated is not True or application_access_enabled is not False or downstream_jobs_enabled is not False:
        raise ValueError("seller_listing_restore_requires_isolation")


def read_journal(text, *, attempt_id, expected_sha256):
    """Verify exact supplied bytes without silently canonicalizing an old file."""
    attempt = UUID(str(attempt_id))
    if (not isinstance(text, str) or not isinstance(expected_sha256, str)
            or _SHA.fullmatch(expected_sha256) is None
            or not hmac.compare_digest(hashlib.sha256(text.encode("utf-8")).hexdigest(), expected_sha256)):
        raise ValueError("seller_listing_checkpoint_mismatch")
    try:
        parsed = json.loads(text)
        if (not isinstance(parsed, dict) or set(parsed) != {
            "format", "attempt_id", "captured_at", "states", "facts", "holds", "choices", "commands"
        } or parsed["format"] != JOURNAL_FORMAT or parsed["attempt_id"] != str(attempt)):
            raise ValueError()
        if any(not isinstance(parsed[key], list) for key in ("states", "facts", "holds", "choices", "commands")):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise ValueError("seller_listing_journal_invalid") from None
    return RestoreJournal(text, attempt, expected_sha256)


async def capture_journal(conn, attempt_id, *, isolated, application_access_enabled,
                          downstream_jobs_enabled, authoritative_current_source):
    _isolated(isolated=isolated, application_access_enabled=application_access_enabled,
              downstream_jobs_enabled=downstream_jobs_enabled)
    if authoritative_current_source is not True:
        raise ValueError("seller_listing_current_evidence_required")
    attempt = UUID(str(attempt_id))
    result = await repo.one(
        conn, "select app.marketplace_listing_capture_journal(%s) as journal", (attempt,),
    )
    text = json.dumps(result["journal"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return read_journal(text, attempt_id=attempt, expected_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())


async def reapply_journal(conn, journal, *, isolated, application_access_enabled, downstream_jobs_enabled):
    _isolated(isolated=isolated, application_access_enabled=application_access_enabled,
              downstream_jobs_enabled=downstream_jobs_enabled)
    if not isinstance(journal, RestoreJournal):
        raise ValueError("seller_listing_journal_invalid")
    # Revalidate typed values too; dataclass construction is not an authority.
    checked = read_journal(journal.text, attempt_id=journal.attempt_id, expected_sha256=journal.sha256)
    keys = ("app.marketplace_listing_restore_isolated", "app.marketplace_listing_restore_app",
            "app.marketplace_listing_restore_jobs")
    previous = []
    for key in keys:
        row = await repo.one(conn, "select coalesce(current_setting(%s,true),'') as value", (key,))
        previous.append(row["value"])
    try:
        for key, value in zip(keys, ("on", "off", "off")):
            await conn.execute("select set_config(%s,%s,true)", (key, value))
        row = await repo.one(
            conn, "select app.marketplace_listing_apply_restore(%s,%s,%s) as reconciled",
            (checked.text, checked.attempt_id, checked.sha256),
        )
        return {"result": "restore_reapplied_access_still_closed", "reconciled": int(row["reconciled"])}
    finally:
        # A failed SQL statement leaves the transaction aborted; its rollback
        # clears tx-local context. Do not mask that failure with another query.
        from psycopg.pq import TransactionStatus
        if conn.info.transaction_status != TransactionStatus.INERROR:
            for key, value in zip(keys, previous):
                await conn.execute("select set_config(%s,%s,true)", (key, value))


def _encode_cursor(state):
    from . import seller_listing_choice_service as listing
    nonce = secrets.token_bytes(12)
    text = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    encrypted = AESGCM(listing.secret(EXPORT_AAD)).encrypt(nonce, text, EXPORT_AAD)
    return base64.urlsafe_b64encode(nonce + encrypted).decode().rstrip("=")


def _decode_cursor(value, actor):
    from . import seller_listing_choice_service as listing
    try:
        if not isinstance(value, str) or not 24 <= len(value) <= 4096:
            raise ValueError()
        blob = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        state = json.loads(AESGCM(listing.secret(EXPORT_AAD)).decrypt(blob[:12], blob[12:], EXPORT_AAD))
        if (set(state) != _EXPORT_FIELDS or state["actor"] != actor
                or str(UUID(state["export_ref"])) != state["export_ref"]
                or not isinstance(state["digest"], str) or _SHA.fullmatch(state["digest"]) is None
                or type(state["total"]) is not int or type(state["delivered"]) is not int
                or not 0 < state["delivered"] < state["total"]
                or not re.fullmatch(r"aveli-saljarlista-\d{4}-\d{2}-\d{2}\.json", state["file_name"])):
            raise ValueError()
        for key in ("through", "after"):
            if not isinstance(state[key], list) or len(state[key]) != 2:
                raise ValueError()
            instant, command = state[key]
            if datetime.fromisoformat(instant).tzinfo is None or str(UUID(command)) != command:
                raise ValueError()
        if datetime.fromisoformat(state["exported_at"]).tzinfo is None:
            raise ValueError()
        return state
    except sessions.SessionError:
        raise
    except Exception:
        raise sessions.SessionError("export_changed", 409) from None


_EXPORT_FROM = """from app.dpp_commands c
    left join app.marketplace_listing_choices q
      on q.seller_user_id=c.actor_subject_id and q.command_id=c.command_id and q.id=c.result_ref
    where c.actor_subject_id=%s and c.domain='marketplace_listing'
      and (c.recorded_at,c.command_id)<=(%s::timestamptz,%s::uuid)"""


async def _export_fingerprint(conn, actor, through):
    row = await repo.one(
        conn, """select
          coalesce((select highest_sequence from app.marketplace_listing_lifecycle_state
                    where seller_user_id=%s),0) as highest_sequence,
          (select account_closed_at from app.marketplace_listing_lifecycle_state
           where seller_user_id=%s) as account_closed_at,
          (select count(*) from app.marketplace_listing_lifecycle_facts
           where seller_user_id=%s and purged_at is not null) as purged_count,
          (select count(*) from app.dpp_commands where actor_subject_id=%s
           and domain='marketplace_listing' and %s::timestamptz is not null
           and (recorded_at,command_id)<=(%s::timestamptz,%s::uuid)) as receipt_count""",
        (actor, actor, actor, actor, through[0] if through else None,
         through[0] if through else None, through[1] if through else None),
    )
    values = [
        int(row["highest_sequence"]), int(row["purged_count"]),
        row["account_closed_at"].isoformat() if row["account_closed_at"] else None,
        int(row["receipt_count"]),
    ]
    digest = hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()
    return digest, int(row["receipt_count"])


def _receipt(row):
    retained = row["choice_id"] is not None
    if (row["operation"] not in ("listing_choice_save", "listing_choice_withdraw")
            or row["outcome_code"] != ("saved" if row["operation"] == "listing_choice_save" else "withdrawn")
            or row["result_ref"] is None
            or retained and (row["notice_version"] is None or row["decided_at"] is None)
            or retained and row["operation"] == "listing_choice_withdraw" and row["choice"] is not False):
        raise sessions.SessionError("lifecycle_unavailable", 503)
    return {
        "command_id": str(row["command_id"]), "operation": row["operation"],
        "result": row["outcome_code"], "recorded_at": row["recorded_at"].isoformat(),
        "revision": str(row["result_ref"]), "content_retained": retained,
        "choice": ("yes" if row["choice"] else "no") if retained else None,
        "notice_version": row["notice_version"] if retained else None,
        "decided_at": row["decided_at"].isoformat() if retained else None,
    }


async def export_own(conn, actor, *, cursor=None):
    """Bounded read-only own pages; retention changes invalidate the whole export."""
    from . import seller_listing_choice_service as listing
    actor = str(actor)
    await conn.execute("set local statement_timeout='15s'")
    await require_runtime_ready(conn)
    await listing.require_active(conn, actor)
    if cursor is None:
        watermark = await repo.one(
            conn, """select recorded_at,command_id from app.dpp_commands
            where actor_subject_id=%s and domain='marketplace_listing'
            order by recorded_at desc,command_id desc limit 1""", (actor,),
        )
        through = [watermark["recorded_at"].isoformat(), str(watermark["command_id"])] if watermark else None
        digest, total = await _export_fingerprint(conn, actor, through)
        now = await repo.now(conn)
        state = {
            "actor": actor, "export_ref": str(uuid4()), "exported_at": now.isoformat(),
            "file_name": "aveli-saljarlista-" + now.date().isoformat() + ".json",
            "through": through, "after": None, "digest": digest, "total": total, "delivered": 0,
        }
    else:
        state = _decode_cursor(cursor, actor)
        if await _export_fingerprint(conn, actor, state["through"]) != (state["digest"], state["total"]):
            raise sessions.SessionError("export_changed", 409)
    rows = []
    if state["through"] is not None:
        after = state["after"]
        rows = await repo.many(
            conn, """select c.command_id,c.operation,c.outcome_code,c.recorded_at,c.result_ref,
                     q.id as choice_id,q.choice,q.notice_version,q.decided_at """
            + _EXPORT_FROM + """ and (%s::timestamptz is null or
              (c.recorded_at,c.command_id)>(%s::timestamptz,%s::uuid))
            order by c.recorded_at,c.command_id limit %s""",
            (actor, *state["through"], after[0] if after else None,
             after[0] if after else None, after[1] if after else None, EXPORT_PAGE_SIZE + 1),
        )
    page = rows[:EXPORT_PAGE_SIZE]
    delivered = state["delivered"] + len(page)
    if delivered > state["total"] or (len(rows) <= EXPORT_PAGE_SIZE and delivered != state["total"]):
        raise sessions.SessionError("export_changed", 409)
    items = [_receipt(row) for row in page]
    # READ COMMITTED intentionally sees erasure/closure that committed during
    # composition. The cursor carries only a fingerprint, never erased content.
    await require_runtime_ready(conn)
    await listing.require_active(conn, actor)
    if await _export_fingerprint(conn, actor, state["through"]) != (state["digest"], state["total"]):
        raise sessions.SessionError("export_changed", 409)
    following = None
    if len(rows) > EXPORT_PAGE_SIZE:
        last = page[-1]
        following = _encode_cursor({
            **state, "after": [last["recorded_at"].isoformat(), str(last["command_id"])],
            "delivered": delivered,
        })
    return {
        key: state[key] for key in ("export_ref", "exported_at", "file_name")
    } | {"items": items, "next_cursor": following}
