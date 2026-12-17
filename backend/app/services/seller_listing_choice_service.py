"""C6 A01/A07: an explicit versioned directory choice, never selling authority.

The caller owns the transaction. Privacy withdrawal needs current identity only;
no membership, qualification or prior member read is required. Native lifecycle
admission and the common maintenance fence precede every read or subject lock.
"""

import hashlib
import hmac
import json
from uuid import UUID, uuid5

from ..config import settings
from ..repositories import practice_bookings as commands
from ..repositories import pro as repo
from ..utils.membership_status import is_membership_row_active
from . import teacher_session_service as sessions
from . import seller_listing_lifecycle as lifecycle

NOTICE_VERSION = "dpp.seller-listing.v1"
DOMAIN = "marketplace_listing"


def refuse(code, status=409):
    raise sessions.SessionError(code, status)


def initial_revision(actor):
    return uuid5(UUID(str(actor)), "marketplace-listing/initial-v1")


def secret(purpose):
    value = settings.jwt_secret
    if not isinstance(value, str) or len(value.encode()) < 32 or value == "change-me":
        refuse("unavailable", 503)
    return hmac.new(value.encode(), purpose, hashlib.sha256).digest()


async def require_active(conn, actor):
    row = await repo.subject(conn, str(actor))
    if row is None or row["deletion_state"] != "active":
        refuse("not_available", 404)
    current = await repo.one(conn, "select app.marketplace_listing_subject_open(%s) as open", (str(actor),))
    if not current or current["open"] is not True:
        refuse("not_available", 404)
    return row


async def require_member(conn, actor, *, now=None):
    await require_active(conn, actor)
    current = now or await repo.now(conn)
    if not is_membership_row_active(await repo.membership(conn, str(actor)), now=current):
        refuse("membership_required", 403)


async def head(conn, actor):
    return await repo.one(
        conn, "select * from app.marketplace_listing_choices where seller_user_id=%s order by sequence desc limit 1",
        (str(actor),),
    )


async def read_choice(conn, actor, *, can_write=False, can_withdraw=False):
    await lifecycle.require_runtime_ready(conn)
    actor = str(actor)
    await require_member(conn, actor)
    row = await head(conn, actor)
    rights = await sessions.seller_families(conn, actor)
    actions = []
    if can_write and rights["basis"] is not None:
        actions.append("choose_listing")
    if can_withdraw:
        actions.append("withdraw")
    await lifecycle.require_runtime_ready(conn)
    await require_member(conn, actor)
    return {
        "choice": "unset" if row is None else "yes" if row["choice"] else "no",
        "revision": str(row["id"] if row else initial_revision(actor)),
        "notice_version": NOTICE_VERSION,
        "notice_is_current": row is not None and row["notice_version"] == NOTICE_VERSION,
        "actions": actions,
    }


def _binding(operation, actor, payload):
    body = payload.model_dump(mode="json", exclude={"command_id"})
    encoded = json.dumps(
        {"operation": operation, "target": str(actor), "body": body},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()
    return hmac.new(secret(b"marketplace-listing-command-v1"), encoded, hashlib.sha256).digest()


async def _previous_command(conn, actor, operation, payload):
    binding = _binding(operation, actor, payload)
    previous = await commands.command(conn, actor, payload.command_id)
    if previous and (
        previous["domain"] != DOMAIN or previous["operation"] != operation
        or str(previous["target_ref"]) != actor or previous["family_id"] is not None
        or not hmac.compare_digest(bytes(previous["protected_binding"] or b""), binding)
    ):
        refuse("conflict")
    return previous, binding


async def _append(conn, actor, payload, operation, binding, current, decision):
    revision = uuid5(UUID(actor), "marketplace-listing/" + str(payload.command_id))
    await conn.execute(
        """insert into app.marketplace_listing_choices
          (id,seller_user_id,previous_choice_id,choice,notice_version,command_id)
          values(%s,%s,%s,%s,%s,%s)""",
        (revision, actor, current["id"] if current else None, decision, NOTICE_VERSION, payload.command_id),
    )
    outcome = "saved" if operation == "listing_choice_save" else "withdrawn"
    await conn.execute(
        """insert into app.dpp_commands
         (actor_subject_id,command_id,domain,operation,family_id,target_ref,binding_kind,
          protected_binding,outcome_code,result_ref)
         values(%s,%s,'marketplace_listing',%s,null,%s,'keyed_hmac_sha256',%s,%s,%s)""",
        (actor, payload.command_id, operation, actor, binding, outcome, revision),
    )
    return revision


async def save_choice(conn, actor, payload):
    await lifecycle.require_runtime_ready(conn)
    actor = str(actor)
    await repo.lock(conn, [actor])
    await require_member(conn, actor)
    if payload.notice_version != NOTICE_VERSION:
        refuse("notice_changed")
    if payload.choice == "yes" and (await sessions.seller_families(conn, actor))["basis"] is None:
        refuse("not_available", 404)
    previous, binding = await _previous_command(conn, actor, "listing_choice_save", payload)
    if previous:
        return {"command_id": str(payload.command_id), "revision": str(previous["result_ref"]), "result": "saved"}
    current = await head(conn, actor)
    expected = current["id"] if current else initial_revision(actor)
    if str(payload.expected_revision) != str(expected):
        refuse("conflict")
    revision = await _append(conn, actor, payload, "listing_choice_save", binding, current, payload.choice == "yes")
    return {"command_id": str(payload.command_id), "revision": str(revision), "result": "saved"}


async def withdraw(conn, actor, payload):
    await lifecycle.require_runtime_ready(conn)
    actor = str(actor)
    await repo.lock(conn, [actor])
    await require_active(conn, actor)
    previous, binding = await _previous_command(conn, actor, "listing_choice_withdraw", payload)
    if previous is None:
        await _append(conn, actor, payload, "listing_choice_withdraw", binding, await head(conn, actor), False)
    return {"command_id": str(payload.command_id), "result": "withdrawn"}
