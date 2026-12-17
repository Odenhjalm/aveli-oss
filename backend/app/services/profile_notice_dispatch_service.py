"""Caller-only DPC01 dispatcher. Never registered with automatic workers."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row

from ..repositories import profile_notices as notices
from . import badge_projection_service, email_service, profile_notice_presentation_service as texts

MAX_ATTEMPTS = 5


async def _save(conn: Any, notice: dict[str, Any], delivery: dict[str, Any],
                evidence: dict[str, Any], *, status: str) -> None:
    notice["payload_json"]["delivery_evidence"]["email"] = evidence
    await notices.save_payload(conn, notice, notice["payload_json"])
    await notices.write_delivery(conn, delivery["id"], status=status, state=evidence["state"],
                                 attempts=evidence["attempt"], at=notices.now())


async def _claim(*, delivery_id: str, user_id: str) -> dict[str, Any] | None:
    async with notices.pool.connection() as conn:
        subject = await notices.lock_subject(conn, user_id)
        if subject is None or not subject["has_profile"]:
            return None
        notice, delivery = await notices.lock_delivery(conn, delivery_id, user_id)
        evidence = notice["payload_json"]["delivery_evidence"].get("email")
        if delivery["status"] != "pending" or notices.unresolved(delivery, evidence):
            return None
        at = notices.now()
        if delivery["error_text"] == notices.MARKER + "queued":
            if evidence is not None or delivery["attempts"] != 0:
                raise notices.NoticeEvidenceConflict("queued notice has attempt evidence")
        elif delivery["error_text"] == notices.MARKER + "retryable":
            if (not notices.valid_claim(delivery, evidence) or evidence.get("state") != "retryable"
                    or evidence.get("no_handoff_proof") not in {"transport_unavailable", "operator_evidence"}):
                raise notices.NoticeEvidenceConflict("retry lacks affirmative pre-handoff evidence")
            due = notices.timestamp(evidence.get("next_attempt_at"))
            if due is None or due > at or delivery["attempts"] >= MAX_ATTEMPTS:
                return None
        else:
            return None
        reason = notices.suppression_reason(subject)
        if reason:
            await notices.suppress(conn, notice, delivery, reason, subject=subject)
            await conn.commit()
            return None
        if evidence is None:
            record = texts.current(active=badge_projection_service.SURFACE_LIT)
            evidence = {**notices.identity(record), **texts.email_texts(record["notice_text_version"]),
                        "recipient": notices.address(subject),
                        "idempotency_key": f"profile-window-information:{delivery_id}"}
        elif evidence["recipient"] != notices.address(subject):
            evidence.update(state="failed", reason="recipient_changed", recorded_at=at.isoformat())
            await _save(conn, notice, delivery, evidence, status="failed")
            await conn.commit()
            return None
        evidence = {**evidence, "state": "claimed", "attempt": delivery["attempts"] + 1,
                    "claim_id": str(uuid4()), "claimed_at": at.isoformat(), "recorded_at": at.isoformat()}
        await _save(conn, notice, delivery, evidence, status="pending")
        # The following send transaction can roll back, but cannot erase this claim.
        await conn.commit()
        return {"delivery_id": delivery_id, "user_id": user_id, "claim_id": evidence["claim_id"]}


async def _send_claim(claim: dict[str, Any]) -> str:
    async with notices.pool.connection() as conn:
        subject = await notices.lock_subject(conn, claim["user_id"])
        if subject is None or not subject["has_profile"]:
            return "unresolved"
        notice, delivery = await notices.lock_delivery(conn, claim["delivery_id"], claim["user_id"])
        evidence = notice["payload_json"]["delivery_evidence"].get("email")
        if (delivery["status"] != "pending" or delivery["error_text"] != notices.MARKER + "claimed"
                or not notices.valid_claim(delivery, evidence) or evidence.get("state") != "claimed"
                or evidence.get("claim_id") != claim["claim_id"]):
            return "unresolved"
        reason = notices.suppression_reason(subject)
        if reason:
            await notices.suppress(conn, notice, delivery, reason, subject=subject)
            await conn.commit()
            return "suppressed"
        if evidence["recipient"] != notices.address(subject):
            evidence.update(state="failed", reason="recipient_changed", recorded_at=notices.now().isoformat(),
                            no_handoff_proof="recipient_changed_before_handoff")
            await _save(conn, notice, delivery, evidence, status="failed")
            await conn.commit()
            return "failed"
        # Subject lock is held throughout handoff, serializing account deletion.
        try:
            result = await email_service.send_email(
                evidence["recipient"], evidence["subject"], text_body=evidence["text_body"],
                required=True, idempotency_key=evidence["idempotency_key"], conn=conn,
            )
        except email_service.EmailRecipientOptedOut as exc:
            evidence.update(state="suppressed", reason=exc.code, no_handoff_proof="recipient_opted_out",
                            recorded_at=notices.now().isoformat())
            await _save(conn, notice, delivery, evidence, status="suppressed")
            await conn.commit()
            return "suppressed"
        except email_service.EmailTransportUnavailableError:
            at = notices.now()
            state = "failed" if evidence["attempt"] >= MAX_ATTEMPTS else "retryable"
            evidence.update(state=state, no_handoff_proof="transport_unavailable",
                            reason="transport_unavailable", recorded_at=at.isoformat(),
                            next_attempt_at=(at + timedelta(seconds=60 * 2 ** (evidence["attempt"] - 1))).isoformat())
            await _save(conn, notice, delivery, evidence, status="failed" if state == "failed" else "pending")
            await conn.commit()
            return state
        except Exception:
            # A transport exception says nothing definitive about provider acceptance.
            evidence.update(
                state="unknown", reason="ambiguous_transport_outcome", recorded_at=notices.now().isoformat()
            )
            await _save(conn, notice, delivery, evidence, status="pending")
            await conn.commit()
            return "unknown"
        raw_provider_id = getattr(result, "provider_message_id", None)
        provider_id = raw_provider_id.strip() if isinstance(raw_provider_id, str) else ""
        if getattr(result, "mode", None) != "sent" or not provider_id:
            evidence.update(
                state="unknown", reason="acceptance_evidence_missing", recorded_at=notices.now().isoformat()
            )
            await _save(conn, notice, delivery, evidence, status="pending")
            await conn.commit()
            return "unknown"
        at = notices.now().isoformat()
        evidence.update(state="sent", provider_mode="sent", provider_message_id=provider_id,
                        accepted_at=at, recorded_at=at)
        await _save(conn, notice, delivery, evidence, status="sent")
        await conn.commit()
        return "sent"


async def run_once(*, limit: int = 100) -> dict[str, int]:
    """Explicit bounded invocation only; never claims claimed/unknown rows."""
    bounded = max(1, min(int(limit), 1000))
    async with notices.pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """select d.id::text as delivery_id,n.user_id::text
                   from app.notification_deliveries d join app.notifications n on n.id=d.notification_id
                   where n.type=%s and d.channel='email' and d.status='pending'
                     and d.error_text in (%s,%s) and d.attempts<%s
                   order by d.attempts,d.id limit %s""",
                (notices.TYPE, notices.MARKER + "queued", notices.MARKER + "retryable", MAX_ATTEMPTS, bounded),
            )
            candidates = [dict(row) for row in await cur.fetchall()]
    counts = {"claimed": 0, "sent": 0, "retryable": 0, "failed": 0,
              "unknown": 0, "unresolved": 0, "suppressed": 0, "skipped": 0}
    for candidate in candidates:
        claim = await _claim(**candidate)
        if claim is None:
            counts["skipped"] += 1
            continue
        counts["claimed"] += 1
        counts[await _send_claim(claim)] += 1
    return counts


async def resolve_handoff(*, user_id: str, delivery_id: str, outcome: str,
                          actor: str, evidence_ref: str, provider_message_id: str | None = None) -> None:
    """Ordinarily authorized operator recovery, never inferred from a timer."""
    if outcome not in {"accepted", "no_handoff"} or not actor.strip() or not evidence_ref.strip():
        raise ValueError("explicit actor and external outcome evidence are required")
    if outcome == "accepted" and not str(provider_message_id or "").strip():
        raise ValueError("provider acceptance requires message identifier")
    async with notices.pool.connection() as conn:
        subject = await notices.lock_subject(conn, user_id)
        if subject is None:
            raise notices.NoticeEvidenceConflict("subject missing during recovery")
        notice, delivery = await notices.lock_delivery(conn, delivery_id, user_id)
        evidence = notice["payload_json"]["delivery_evidence"].get("email")
        if not notices.unresolved(delivery, evidence) or not notices.valid_claim(delivery, evidence):
            raise notices.NoticeEvidenceConflict("only a valid unresolved claim can be resolved")
        at = notices.now()
        evidence["resolution"] = {"actor": actor, "evidence_ref": evidence_ref,
                                  "outcome": outcome, "recorded_at": at.isoformat()}
        evidence["recorded_at"] = at.isoformat()
        if outcome == "accepted":
            evidence.update(state="sent", provider_mode="sent", provider_message_id=provider_message_id,
                            accepted_at=at.isoformat())
            status = "sent"
        else:
            state = "failed" if evidence["attempt"] >= MAX_ATTEMPTS else "retryable"
            evidence.update(state=state, no_handoff_proof="operator_evidence",
                            next_attempt_at=(at + timedelta(seconds=60 * 2 ** (evidence["attempt"] - 1))).isoformat())
            status = "failed" if state == "failed" else "pending"
        await _save(conn, notice, delivery, evidence, status=status)
        await conn.commit()
