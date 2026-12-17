"""DPC01 information evidence on the existing notification substrate.

Lock order is subject -> notification -> delivery. No function here sends mail.
See PROFILE_NOTICE_PROTOCOL.md for the durable, fail-closed encoding.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from ..services import profile_notice_presentation_service as texts

TYPE = "profile_window_information"
PROTOCOL = "profile_notice.v1"
MARKER = "profile_notice:v1:"
EXCEPTION_REASONS = {"account_not_active", "no_deliverable_address"}


class NoticeEvidenceConflict(RuntimeError):
    """Stored identity/evidence cannot be reinterpreted as this notice."""


def now() -> datetime:
    return datetime.now(timezone.utc)


def timestamp(value: Any) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def subject_id(value: str) -> str:
    return str(UUID(str(value)))


def valid_uuid(value: Any) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (TypeError, ValueError):
        return False


def dedup_key(user_id: str, version: int | None = None) -> str:
    return (
        f"profile-window-information:v{version if version is not None else texts.NOTICE_VERSION}:{subject_id(user_id)}"
    )


def identity(record: Mapping[str, Any]) -> dict[str, Any]:
    return {key: record[key] for key in (
        "notice_version", "notice_text_version", "variant", "text_hash"
    )}


def valid_identity(evidence: Any, *, current: bool = True) -> bool:
    if not isinstance(evidence, dict) or type(evidence.get("notice_version")) is not int:
        return False
    record = texts.resolve(evidence.get("notice_text_version"))
    return bool(record and identity(record) == {key: evidence.get(key) for key in identity(record)}
                and (not current or record["notice_version"] == texts.NOTICE_VERSION))


def address(subject: Mapping[str, Any]) -> str | None:
    value = str(subject.get("email") or "").strip()
    # Canonical account email only. No alternative address/profile inference.
    if not value or any(char.isspace() for char in value) or value.count("@") != 1:
        return None
    local, domain = value.split("@")
    return value if local and domain and "." in domain else None


def suppression_reason(subject: Mapping[str, Any]) -> str | None:
    if subject.get("deletion_state") != "active":
        return "account_not_active"
    if address(subject) is None:
        return "no_deliverable_address"
    return None


async def lock_subject(conn: Any, user_id: str) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select a.user_id::text, a.email, a.deletion_state::text,
                      exists(select 1 from app.profiles p where p.user_id=a.user_id) as has_profile
                 from app.auth_subjects a where a.user_id=%s::uuid for update of a""",
            (subject_id(user_id),),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


def validate_notice(row: Mapping[str, Any], *, user_id: str, version: int) -> None:
    payload = row.get("payload_json")
    if (str(row.get("notification_user_id", row.get("user_id"))) != subject_id(user_id) or row.get("type") != TYPE
            or row.get("dedup_key") != dedup_key(user_id, version)
            or not isinstance(payload, dict) or payload.get("protocol") != PROTOCOL
            or payload.get("notice_version") != version
            or payload.get("source") not in {"existing_account", "profile_creation"}
            or not valid_identity(payload, current=False)
            or not isinstance(payload.get("delivery_evidence"), dict)):
        raise NoticeEvidenceConflict("profile notice dedup identity conflict")


async def ensure_notice(conn: Any, *, user_id: str, record: Mapping[str, Any], source: str) -> dict[str, Any]:
    payload = {"protocol": PROTOCOL, **identity(record), "source": source, "delivery_evidence": {}}
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """insert into app.notifications(user_id,type,payload_json,dedup_key)
               values(%s::uuid,%s,%s,%s) on conflict(dedup_key) do nothing""",
            (subject_id(user_id), TYPE, Jsonb(payload), dedup_key(user_id, record["notice_version"])),
        )
        await cur.execute(
            """select id::text,user_id::text,type,payload_json,dedup_key
               from app.notifications where dedup_key=%s for update""",
            (dedup_key(user_id, record["notice_version"]),),
        )
        row = await cur.fetchone()
    if row is None:
        raise NoticeEvidenceConflict("profile notice disappeared after dedup")
    result = dict(row)
    validate_notice(result, user_id=user_id, version=record["notice_version"])
    return result


async def save_payload(conn: Any, notice: Mapping[str, Any], payload: dict[str, Any]) -> None:
    async with conn.cursor() as cur:
        await cur.execute("update app.notifications set payload_json=%s where id=%s::uuid",
                          (Jsonb(payload), notice["id"]))


async def ensure_delivery(conn: Any, notification_id: str, channel: str) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """insert into app.notification_deliveries(notification_id,channel,error_text)
               values(%s::uuid,%s,%s) on conflict(notification_id,channel) do nothing""",
            (notification_id, channel, MARKER + "queued"),
        )
        await cur.execute(
            """select id::text,channel,status,attempts,last_attempt_at,error_text
               from app.notification_deliveries where notification_id=%s::uuid and channel=%s for update""",
            (notification_id, channel),
        )
        row = await cur.fetchone()
    if row is None:
        raise NoticeEvidenceConflict("profile notice delivery disappeared")
    return dict(row)


async def write_delivery(conn: Any, delivery_id: str, *, status: str, state: str,
                         attempts: int, at: datetime) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """update app.notification_deliveries set status=%s,error_text=%s,
               attempts=%s,last_attempt_at=%s where id=%s::uuid""",
            (status, MARKER + state, attempts, at, delivery_id),
        )


async def record_profile_creation_notice(*, conn: Any, user_id: str, text_version: str | None) -> bool:
    record = texts.resolve(text_version)
    if record is None:
        return False
    subject = await lock_subject(conn, user_id)
    if subject is None or not subject["has_profile"] or subject["deletion_state"] != "active":
        return False
    notice = await ensure_notice(conn, user_id=user_id, record=record, source="profile_creation")
    delivery = await ensure_delivery(conn, notice["id"], "in_app")
    payload = notice["payload_json"]
    evidence = payload["delivery_evidence"].get("in_app")
    if evidence is not None:
        if not _presented(delivery, evidence, user_id, current=False):
            raise NoticeEvidenceConflict("invalid existing profile presentation receipt")
        return record["notice_version"] == texts.NOTICE_VERSION
    at = now()
    payload["delivery_evidence"]["in_app"] = {
        "kind": "profile_creation_presented", "user_id": subject_id(user_id),
        **identity(record), "recorded_at": at.isoformat(),
    }
    await save_payload(conn, notice, payload)
    await write_delivery(conn, delivery["id"], status="sent", state="presented", attempts=0, at=at)
    if record["notice_version"] == texts.NOTICE_VERSION:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """select id::text,channel,status,attempts,last_attempt_at,error_text
                   from app.notification_deliveries where notification_id=%s::uuid and channel='email' for update""",
                (notice["id"],),
            )
            email = await cur.fetchone()
        if (email and email["status"] == "pending" and email["attempts"] == 0
                and email["error_text"] == MARKER + "queued"
                and payload["delivery_evidence"].get("email") is None):
            payload["delivery_evidence"]["email"] = {
                "state": "presented_elsewhere", "attempt": 0, "recorded_at": at.isoformat(),
            }
            await save_payload(conn, notice, payload)
            await write_delivery(
                conn, str(email["id"]), status="suppressed", state="presented_elsewhere", attempts=0, at=at
            )
    return record["notice_version"] == texts.NOTICE_VERSION


def _presented(delivery: Mapping[str, Any], evidence: Any, user_id: str, *, current: bool = True) -> bool:
    return bool(isinstance(evidence, dict) and delivery.get("status") == "sent"
                and delivery.get("error_text") == MARKER + "presented"
                and evidence.get("kind") == "profile_creation_presented"
                and evidence.get("user_id") == str(user_id)
                and type(delivery.get("attempts")) is int and delivery["attempts"] == 0
                and timestamp(evidence.get("recorded_at"))
                and valid_identity(evidence, current=current))


def valid_claim(delivery: Mapping[str, Any], evidence: Any) -> bool:
    if not isinstance(evidence, dict) or not valid_identity(evidence):
        return False
    letter = texts.email_texts(evidence["notice_text_version"])
    return bool(timestamp(evidence.get("claimed_at")) and valid_uuid(evidence.get("claim_id"))
                and evidence.get("attempt") == delivery.get("attempts")
                and type(evidence.get("attempt")) is int and evidence["attempt"] > 0
                and evidence.get("idempotency_key") == f"profile-window-information:{delivery['id']}"
                and address({"email": evidence.get("recipient")})
                and evidence.get("subject") == letter["subject"]
                and evidence.get("text_body") == letter["text_body"])


def unresolved(delivery: Mapping[str, Any], evidence: Any) -> bool:
    state = evidence.get("state") if isinstance(evidence, dict) else None
    return (delivery.get("error_text") in {MARKER + "claimed", MARKER + "unknown"}
            or state in {"claimed", "unknown"})


def _email_sent(delivery: Mapping[str, Any], evidence: Any) -> bool:
    return bool(valid_claim(delivery, evidence) and delivery.get("status") == "sent"
                and delivery.get("error_text") == MARKER + "sent"
                and evidence.get("state") == "sent" and evidence.get("provider_mode") == "sent"
                and isinstance(evidence.get("provider_message_id"), str)
                and evidence["provider_message_id"].strip()
                and timestamp(evidence.get("accepted_at")))


async def _population(conn: Any, *, user_id: str | None = None) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            (
                'select clock_timestamp() as measured_at,a.user_id::text,a.email,a.deletion_state::text,\n'
                '                      n.id::text as notification_id,n.user_id::text as '
                'notification_user_id,n.type,n.dedup_key,n.payload_json,\n'
                '                      coalesce((select jsonb_agg(jsonb_build_object(\n'
                "                          'id',d.id::text,'channel',d.channel,'status',d.status,'attempts',d.attempts,"
                '\n'
                "                          'last_attempt_at',d.last_attempt_at,'error_text',d.error_text) order by "
                'd.channel)\n'
                '                          from app.notification_deliveries d where '
                "d.notification_id=n.id),'[]'::jsonb) as deliveries\n"
                '               from app.auth_subjects a join app.profiles p on p.user_id=a.user_id\n'
                '               left join app.notifications n on n.dedup_key=(%s || a.user_id::text)\n'
                '               where (%s::uuid is null or a.user_id=%s::uuid) order by a.user_id'
            ),
            (f"profile-window-information:v{texts.NOTICE_VERSION}:", user_id, user_id),
        )
        return [dict(row) for row in await cur.fetchall()]


def _outcome(row: Mapping[str, Any], acceptances: Sequence[Mapping[str, Any]]) -> tuple[str, str | None]:
    if not row.get("notification_id"):
        return "uncovered", "notice_missing"
    try:
        validate_notice(row, user_id=str(row["user_id"]), version=texts.NOTICE_VERSION)
    except NoticeEvidenceConflict:
        return "blocked", "invalid_notice_identity"
    evidence = row["payload_json"]["delivery_evidence"]
    deliveries = row["deliveries"]
    if not deliveries:
        return "uncovered", "delivery_missing"
    for delivery in deliveries:
        ev = evidence.get(delivery["channel"])
        if unresolved(delivery, ev):
            return "blocked", "unresolved_handoff"
        if delivery["status"] == "failed":
            return "blocked", "delivery_failed"
    for delivery in deliveries:
        ev = evidence.get(delivery["channel"])
        if delivery["channel"] == "in_app" and _presented(delivery, ev, row["user_id"]):
            return "presented", None
        if delivery["channel"] == "email" and _email_sent(delivery, ev):
            return "sent", None
    for delivery in deliveries:
        ev = evidence.get(delivery["channel"])
        if (delivery["channel"] == "email" and delivery["status"] == "suppressed"
                and delivery["error_text"] == MARKER + "suppressed" and valid_claim(delivery, ev)
                and ev.get("state") == "suppressed" and ev.get("reason") == "EMAIL_RECIPIENT_OPTED_OUT"
                and ev.get("no_handoff_proof") == "recipient_opted_out"):
            return "blocked", ev["reason"]
        if (delivery["channel"] == "email" and delivery["status"] == "suppressed"
                and delivery["error_text"] == MARKER + "suppressed" and isinstance(ev, dict)
                and ev.get("state") == "suppressed" and ev.get("reason") in EXCEPTION_REASONS
                and ev.get("reason") == suppression_reason(row)
                and (
                    isinstance(ev.get("observed_fact"), dict)
                    and ev["observed_fact"].get("deletion_state") in {"deletion_requested", "tombstoned", "anonymized"}
                    if ev["reason"] == "account_not_active"
                    else ev.get("observed_fact") == {"deliverable_address": False}
                )
                and isinstance(ev.get("recorded_by"), str) and ev["recorded_by"].strip()
                and timestamp(ev.get("recorded_at"))):
            for accepted in acceptances:
                if (accepted.get("user_id") == row["user_id"]
                        and accepted.get("notification_id") == row["notification_id"]
                        and accepted.get("reason") == ev["reason"]
                        and accepted.get("reason_recorded_at") == ev["recorded_at"]
                        and accepted.get("accepted_by") == "person:owner"
                        and timestamp(accepted.get("accepted_at"))
                        and isinstance(accepted.get("evidence_ref"), str) and accepted["evidence_ref"].strip()):
                    return "accepted_exception", ev["reason"]
            return "blocked", "exception_not_accepted"
    return "blocked", "pending_or_invalid_evidence"


async def has_current_information(*, user_id: str, conn: Any | None = None) -> bool:
    async def read(active_conn: Any) -> bool:
        rows = await _population(active_conn, user_id=subject_id(user_id))
        if not rows or not rows[0].get("notification_id"):
            return False
        row = rows[0]
        try:
            validate_notice(row, user_id=user_id, version=texts.NOTICE_VERSION)
        except NoticeEvidenceConflict:
            return False
        evidence = row["payload_json"]["delivery_evidence"]
        # Individual factual information is separate from global operational
        # coverage: another channel's unknown outcome does not erase a receipt.
        return any(
            (delivery["channel"] == "in_app" and _presented(delivery, evidence.get("in_app"), row["user_id"]))
            or (delivery["channel"] == "email" and _email_sent(delivery, evidence.get("email")))
            for delivery in row["deliveries"]
        )
    if conn is not None:
        return await read(conn)
    async with pool.connection() as active_conn:
        return await read(active_conn)


async def coverage_report(*, accepted_exceptions: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    if not isinstance(accepted_exceptions, (list, tuple)) or any(
        not isinstance(x, Mapping) for x in accepted_exceptions
    ):
        raise ValueError("accepted_exceptions must be explicit per-subject evidence")
    async with pool.connection() as conn:
        rows = await _population(conn)
    counts = {key: 0 for key in ("sent", "presented", "accepted_exception", "uncovered", "blocked")}
    subjects = []
    for row in rows:
        outcome, reason = _outcome(row, accepted_exceptions)
        counts[outcome] += 1
        payload = row.get("payload_json")
        subjects.append({"user_id": row["user_id"], "notification_id": row["notification_id"],
                         "outcome": outcome, "reason": reason, "deliveries": row["deliveries"],
                         "evidence": payload.get("delivery_evidence", {}) if isinstance(payload, dict) else {}})
    return {"measured_at": (rows[0]["measured_at"] if rows else now()).isoformat(),
            "notice_version": texts.NOTICE_VERSION, "population": len(rows), "counts": counts,
            "complete": counts["uncovered"] == counts["blocked"] == 0, "subjects": subjects}


async def suppress(conn: Any, notice: dict[str, Any], delivery: dict[str, Any], reason: str,
                   *, subject: Mapping[str, Any]) -> None:
    if reason not in EXCEPTION_REASONS or suppression_reason(subject) != reason:
        raise ValueError("unsupported profile notice exception")
    at = now()
    prior = notice["payload_json"]["delivery_evidence"].get("email") or {}
    notice["payload_json"]["delivery_evidence"]["email"] = {
        **prior,
        "state": "suppressed", "reason": reason, "recorded_by": "system:profile_notice",
        "recorded_at": at.isoformat(), "attempt": delivery["attempts"],
        "no_handoff_proof": "immediate_owner_before_transport",
        "observed_fact": ({"deletion_state": subject["deletion_state"]}
                          if reason == "account_not_active" else {"deliverable_address": False}),
    }
    await save_payload(conn, notice, notice["payload_json"])
    await write_delivery(conn, delivery["id"], status="suppressed", state="suppressed",
                         attempts=delivery["attempts"], at=at)


def _unclaimed_factual_suppression(delivery: Mapping[str, Any], evidence: Any) -> bool:
    """Only our never-claimed factual exception can safely become fresh work."""
    return bool(
        delivery.get("status") == "suppressed"
        and delivery.get("error_text") == MARKER + "suppressed"
        and type(delivery.get("attempts")) is int and delivery["attempts"] == 0
        and isinstance(evidence, dict)
        and set(evidence) == {"state", "reason", "recorded_by", "recorded_at", "attempt",
                              "no_handoff_proof", "observed_fact"}
        and evidence["state"] == "suppressed"
        and type(evidence["attempt"]) is int and evidence["attempt"] == 0
        and evidence["reason"] in EXCEPTION_REASONS
        and evidence["recorded_by"] == "system:profile_notice"
        and timestamp(evidence["recorded_at"])
        and evidence["no_handoff_proof"] == "immediate_owner_before_transport"
        and (
            isinstance(evidence["observed_fact"], dict)
            and set(evidence["observed_fact"]) == {"deletion_state"}
            and evidence["observed_fact"]["deletion_state"] in {"deletion_requested", "tombstoned", "anonymized"}
            if evidence["reason"] == "account_not_active"
            else evidence["observed_fact"] == {"deliverable_address": False}
        )
    )


async def reconcile(*, limit: int = 100) -> dict[str, int]:
    from ..services import badge_projection_service

    bounded = max(1, min(int(limit), 1000))
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """select a.user_id::text from app.auth_subjects a join app.profiles p on p.user_id=a.user_id
                   where not exists(select 1 from app.notifications n where n.dedup_key=(%s || a.user_id::text))
                      or (a.deletion_state <> 'active' and exists(
                          select 1 from app.notifications n
                          join app.notification_deliveries d on d.notification_id=n.id
                          where n.dedup_key=(%s || a.user_id::text) and n.type=%s
                            and n.payload_json->'delivery_evidence'='{}'::jsonb
                            and d.channel='email' and d.status='suppressed'
                            and d.attempts=0 and d.error_text=%s))
                      or (a.deletion_state='active'
                          and a.email ~ '^[[:space:]]*[^[:space:]@]+@[^[:space:]@]*[.][^[:space:]@]*[[:space:]]*$'
                          and exists(
                          select 1 from app.notifications n
                          join app.notification_deliveries d on d.notification_id=n.id
                          where n.dedup_key=(%s || a.user_id::text) and n.type=%s
                            and not (n.payload_json->'delivery_evidence' ? 'in_app')
                            and d.channel='email' and d.status='suppressed'
                            and d.attempts=0 and d.error_text=%s))
                   order by a.user_id limit %s""",
                (f"profile-window-information:v{texts.NOTICE_VERSION}:",
                 f"profile-window-information:v{texts.NOTICE_VERSION}:", TYPE,
                 MARKER + "queued", f"profile-window-information:v{texts.NOTICE_VERSION}:",
                 TYPE, MARKER + "suppressed", bounded),
            )
            candidates = [row["user_id"] for row in await cur.fetchall()]
    counts = {"examined": 0, "queued": 0, "suppressed": 0, "already_present": 0}
    for user_id in candidates:
        async with pool.connection() as conn:
            subject = await lock_subject(conn, user_id)
            if not subject or not subject["has_profile"]:
                continue
            counts["examined"] += 1
            record = texts.current(active=badge_projection_service.SURFACE_LIT)
            notice = await ensure_notice(conn, user_id=user_id, record=record, source="existing_account")
            payload = notice["payload_json"]
            delivery_evidence = payload["delivery_evidence"]
            reason = suppression_reason(subject)
            if set(delivery_evidence) == {"email"} and reason is None:
                delivery = await ensure_delivery(conn, notice["id"], "email")
                evidence = delivery_evidence["email"]
                if _unclaimed_factual_suppression(delivery, evidence):
                    history = payload.setdefault("email_suppression_history", [])
                    if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
                        raise NoticeEvidenceConflict("invalid prior suppression history")
                    history.append(dict(evidence))
                    del delivery_evidence["email"]
                    await save_payload(conn, notice, payload)
                    await write_delivery(conn, delivery["id"], status="pending", state="queued", attempts=0, at=now())
                    counts["queued"] += 1
                    await conn.commit()
                    continue
            if delivery_evidence:
                counts["already_present"] += 1
                await conn.commit()
                continue
            delivery = await ensure_delivery(conn, notice["id"], "email")
            pristine_queue = delivery["attempts"] == 0 and delivery["error_text"] == MARKER + "queued"
            preclaim_deletion = (delivery["status"] == "suppressed" and pristine_queue
                                 and reason == "account_not_active")
            if not ((delivery["status"] == "pending" and pristine_queue) or preclaim_deletion):
                counts["already_present"] += 1
                await conn.commit()
                continue
            if reason:
                await suppress(conn, notice, delivery, reason, subject=subject)
                counts["suppressed"] += 1
            else:
                counts["queued"] += 1
            await conn.commit()
    return counts


async def lock_delivery(conn: Any, delivery_id: str, user_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select n.id::text,n.user_id::text,n.type,n.dedup_key,n.payload_json
               from app.notifications n join app.notification_deliveries d on d.notification_id=n.id
               where d.id=%s::uuid and n.user_id=%s::uuid for update of n""", (delivery_id, user_id),
        )
        notice = await cur.fetchone()
        if notice is None:
            raise NoticeEvidenceConflict("profile notice delivery identity missing")
        notice = dict(notice)
        validate_notice(notice, user_id=user_id, version=texts.NOTICE_VERSION)
        await cur.execute(
            """select id::text,channel,status,attempts,last_attempt_at,error_text
               from app.notification_deliveries where id=%s::uuid for update""", (delivery_id,),
        )
        delivery = dict(await cur.fetchone())
        if delivery["channel"] != "email":
            raise NoticeEvidenceConflict("dedicated email owner cannot claim other channel")
        return notice, delivery
