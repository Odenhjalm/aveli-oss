
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timedelta
import logging
from typing import Any
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from ..config import settings
from ..repositories import notification_email_dispatches as repo
from . import credential_email_service, dpp_email_delivery_policy, email_footer, email_opt_out, email_service
from . import assessment_review_notification_service

logger = logging.getLogger(__name__)
_FOOTER_REVISION = "/unsubscribe-v1"


def _time(value: Any) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


async def _prepare(
    *, connection_pool: Any, delivery_id: str, maintenance_only: bool = False,
) -> tuple[dict | None, int]:
    if dpp_email_delivery_policy.delivery_paused():
        return None, 0
    async with connection_pool.connection() as conn:
        async with conn.transaction():
            control = await repo.lock_protocol(conn=conn)
            if not control["enabled"]:
                return None, 0
            candidate = await repo.get_delivery(conn=conn, delivery_id=delivery_id)
            if (
                not candidate
                or candidate["email_protocol_version"] != 1
                or candidate["status"] != "pending"
            ):
                return None, 0
            # No delivery lock before the subject/domain barriers.
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "select deletion_state::text as state from app.auth_subjects where user_id=%s::uuid for share",
                    (candidate["user_id"],),
                )
                subject = await cur.fetchone()
                reason = (
                    None
                    if subject and subject["state"] == "active"
                    else "account_inactive"
                )
                await cur.execute(
                    "select email from auth.users where id=%s::uuid for share",
                    (candidate["user_id"],),
                )
                recipient = await cur.fetchone()
                address = str((recipient or {}).get("email") or "").strip()
                if not address:
                    reason = reason or "address_missing"
                if candidate["notification_type"] == "assessment_review":
                    reason = reason or await assessment_review_notification_service.check_delivery_authority(
                        conn=conn, delivery=candidate, lock=True)
                elif candidate["notification_type"] == "credential_issued":
                    payload = candidate["payload_json"]
                    try:
                        credential_id = str(UUID(payload["credential_id"]))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        raise ValueError("notification_email_identity_invalid") from None
                    await cur.execute(
                        (
                            'select user_id::text as user_id,status::text as status, '
                            "to_jsonb(c)->>'family_name_at_issuance' as family_name_at_issuance "
                            'from app.credentials c where '
                            'id=%s::uuid for share'
                        ),
                        (credential_id,),
                    )
                    credential = await cur.fetchone()
                    if not credential or credential["user_id"] != candidate["user_id"]:
                        raise ValueError("notification_email_credential_binding")
                    if credential["status"] != "active":
                        reason = reason or "credential_revoked"
                else:
                    raise ValueError("notification_email_type_invalid")
                delivery = await repo.get_delivery(
                    conn=conn, delivery_id=delivery_id, for_update=True
                )
                if not delivery or delivery["status"] != "pending":
                    return None, 0
                if any(
                    delivery[k] != candidate[k]
                    for k in (
                        "user_id",
                        "notification_type",
                        "payload_json",
                        "notification_id",
                    )
                ):
                    raise ValueError("notification_email_identity_changed")
                frozen = delivery["email_envelope"]
                if frozen and frozen["to"] != [address]:
                    reason = reason or "recipient_changed"
                if reason:
                    await repo.suppress(
                        conn=conn, delivery_id=delivery_id, reason_code=reason
                    )
                    return None, 1
                await cur.execute("select clock_timestamp() as now")
                now = (await cur.fetchone())["now"]
                state = delivery["email_dispatch_state"]
                if state == "inflight":
                    if delivery["email_claim_until"] > now:
                        return None, 0
                    await repo.expire_claim(
                        conn=conn,
                        delivery_id=delivery_id,
                        claim_token=delivery["email_claim_token"],
                    )
                    return None, 1
                if state not in ("ready", "retry_wait"):
                    return None, 0
                # A committed attempt still owns its receipt. Apply an address
                # refusal only when deciding whether another handoff may begin.
                if (
                    delivery["notification_type"] == "assessment_review"
                    and await email_opt_out.is_suppressed(address, conn=conn)
                ):
                    await repo.suppress(conn=conn, delivery_id=delivery_id, reason_code="consent_denied")
                    return None, 1
                exhausted = delivery["attempts"] and (
                    delivery["attempts"] >= 5
                    or delivery["email_retry_until"] <= now + timedelta(seconds=30)
                )
                if (
                    not exhausted
                    and delivery["email_next_attempt_at"]
                    and delivery["email_next_attempt_at"] > now
                ):
                    return None, 0
                source_missing = (
                    delivery["notification_type"] == "credential_issued"
                    and not str(credential.get("family_name_at_issuance") or "").strip()
                )
                # A pre-footer envelope may already have reached the provider.
                # Keep its key, bytes and outcome evidence intact. The standard
                # expiry transition will close it without a new network request.
                legacy_envelope = frozen and not delivery["email_render_revision"].endswith(_FOOTER_REVISION)
                if maintenance_only or source_missing or legacy_envelope:
                    if exhausted and frozen:
                        # Reuse the existing SQL exhaustion/redaction branch.
                        # A clock change must not turn maintenance into a send:
                        # any accidental handoff rolls this transaction back.
                        maintenance = await repo.prepare_handoff(
                            conn=conn, delivery_id=delivery_id, claim_token=str(uuid4()),
                            envelope=frozen, render_revision=delivery["email_render_revision"],
                        )
                        if maintenance.get("handoff_created"):
                            raise ValueError("notification_email_maintenance_created_handoff")
                        return None, 1
                    if source_missing:
                        logger.warning(
                            "notification_email_composition_blocked",
                            extra={"delivery_id": delivery_id, "reason_code": "delivery_blocked"},
                        )
                    return None, 0
                # Maintenance must still erase expired private payloads if
                # transport configuration is absent.
                if not exhausted and (
                    not settings.resend_api_key
                    or (not frozen and not settings.email_from)
                ):
                    logger.warning(
                        "notification_email_transport_unconfigured",
                        extra={"delivery_id": delivery_id},
                    )
                    return None, 0
                if frozen:
                    envelope, revision = frozen, delivery["email_render_revision"]
                else:
                    composer = (
                        assessment_review_notification_service
                        if delivery["notification_type"] == "assessment_review"
                        else credential_email_service
                    )
                    try:
                        composed = await composer.compose_notification_email(cur, delivery)
                    except credential_email_service.CredentialEmailCompositionRefused as exc:
                        if exc.reason != "delivery_blocked":
                            raise
                        logger.warning(
                            "notification_email_composition_blocked",
                            extra={"delivery_id": delivery_id, "reason_code": exc.reason},
                        )
                        return None, 0
                    except (ValueError, KeyError, TypeError):
                        if delivery["notification_type"] != "assessment_review":
                            raise
                        await repo.suppress(conn=conn, delivery_id=delivery_id, reason_code="delivery_blocked")
                        return None, 1
                    if composed["to"] != [address]:
                        raise ValueError(
                            "notification_email_recipient_changed_during_composition"
                        )
                    url = email_opt_out.unsubscribe_url(address)
                    text, html = email_footer.with_unsubscribe_footer(
                        composed["text"], composed.get("html"), url
                    )
                    envelope = {
                        "from": settings.email_from,
                        "to": [address],
                        "subject": composed["subject"],
                        "text": text,
                        "html": html,
                        "headers": email_footer.unsubscribe_headers(composed.get("headers"), url),
                    }
                    revision = composed["render_revision"] + _FOOTER_REVISION
                handoff = await repo.prepare_handoff(
                    conn=conn,
                    delivery_id=delivery_id,
                    claim_token=str(uuid4()),
                    envelope=envelope,
                    render_revision=revision,
                )
            return (handoff if handoff.get("handoff_created") else None), 1


async def _record(
    *,
    connection_pool: Any,
    delivery_id: str,
    claim_token: str,
    outcome: email_service.FrozenEmailOutcome,
) -> None:
    # Retrying persistence reuses the exact observed proof, never the provider.
    # A failed final write leaves the committed claim for honest recovery.
    for attempt in range(3):
        try:
            async with connection_pool.connection() as conn:
                async with conn.transaction():
                    await repo.lock_notification_protocol(conn=conn)
                    await repo.record_outcome(
                        conn=conn,
                        delivery_id=delivery_id,
                        claim_token=claim_token,
                        **asdict(outcome),
                    )
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            if attempt == 2:
                raise


async def deliver_one(*, connection_pool: Any, delivery_id: str) -> int:
    handoff, processed = await _prepare(
        connection_pool=connection_pool, delivery_id=delivery_id
    )
    if handoff is None:
        return processed
    # Both the transaction and pool context have exited before the request.
    try:
        outcome = await email_service.send_frozen_notification_email(
            envelope=handoff["email_envelope"],
            idempotency_key=handoff["email_idempotency_key"],
            claim_until=_time(handoff["email_claim_until"]),
            retry_until=_time(handoff["email_retry_until"]),
        )
    except asyncio.CancelledError:
        # If the process survives cancellation, preserve uncertainty. A hard
        # crash is recovered via lease expiry, never inferred as rejection.
        await _record(
            connection_pool=connection_pool,
            delivery_id=delivery_id,
            claim_token=handoff["email_claim_token"],
            outcome=email_service.FrozenEmailOutcome(
                "uncertain", reason_code="transport_cancelled"
            ),
        )
        raise
    except email_service.EmailDeliveryPaused:
        # A committed handoff cannot be rolled back into a new attempt. Preserve
        # the established cancellation evidence; never infer provider rejection.
        outcome = email_service.FrozenEmailOutcome(
            "uncertain", reason_code="transport_cancelled"
        )
    except Exception:
        outcome = email_service.FrozenEmailOutcome(
            "uncertain", reason_code="transport_network_error"
        )
    await _record(
        connection_pool=connection_pool,
        delivery_id=delivery_id,
        claim_token=handoff["email_claim_token"],
        outcome=outcome,
    )
    return processed


async def run_once(*, connection_pool: Any, limit: int = 50) -> int:
    if dpp_email_delivery_policy.delivery_paused():
        return 0
    normalized_limit = max(1, int(limit))
    processed = await _maintain_missing_sources(
        connection_pool=connection_pool, limit=normalized_limit,
    )
    after = None
    scan_until = None
    visited: set[str] = set()
    while processed < normalized_limit:
        async with connection_pool.connection() as conn:
            candidates = await repo.list_candidates(
                conn=conn, limit=normalized_limit - processed,
                after=after, scan_until=scan_until,
            )
            await conn.commit()
        if not candidates:
            break
        scan_until = candidates[0]["email_scan_until"]
        for row in candidates:
            after = (row["email_candidate_at"], row["delivery_id"])
            if row["delivery_id"] in visited:
                # Another worker may have moved a retry later in this scan.
                continue
            visited.add(row["delivery_id"])
            try:
                processed += await deliver_one(
                    connection_pool=connection_pool, delivery_id=row["delivery_id"]
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # No exception text/trace: SQL and response bodies can be private.
                logger.error(
                    "notification_email_dispatch_failed",
                    extra={
                        "delivery_id": row["delivery_id"],
                        "error_class": type(exc).__name__,
                        "sqlstate": getattr(exc, "sqlstate", None),
                    },
                )
    return processed


async def _maintain_missing_sources(*, connection_pool: Any, limit: int) -> int:
    """Preserve automatic retention without admitting blocked mail for send."""
    processed = 0
    after = None
    scan_until = None
    while processed < limit:
        async with connection_pool.connection() as conn:
            rows = await repo.list_maintenance(
                conn=conn, limit=limit - processed, after=after, scan_until=scan_until,
            )
            await conn.commit()
        if not rows:
            break
        scan_until = rows[0]["email_scan_until"]
        for row in rows:
            after = (row["email_candidate_at"], row["delivery_id"])
            try:
                handoff, changed = await _prepare(
                    connection_pool=connection_pool, delivery_id=row["delivery_id"],
                    maintenance_only=True,
                )
                assert handoff is None
                processed += changed
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("notification_email_maintenance_failed", extra={
                    "delivery_id": row["delivery_id"], "error_class": type(exc).__name__,
                    "sqlstate": getattr(exc, "sqlstate", None),
                })
    return processed
