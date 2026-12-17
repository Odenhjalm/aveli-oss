"""Serialized provider execution for explicit campaign deliveries."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Mapping

from psycopg.rows import dict_row

from ..repositories import teacher_offer_campaign_delivery_attempts as attempt_repo
from ..repositories import teacher_offer_campaign_completion as completion_repo
from . import email_service, teacher_offer_campaign_email_service

logger = logging.getLogger(__name__)

PROVIDER_NAME = "resend"
MAX_ATTEMPTS = 5


def _provider_idempotency_key(*, delivery_id: str, attempt_number: int) -> str:
    return f"teacher-offer-campaign/{delivery_id}/attempt/{attempt_number}"


async def deliver_one(
    *,
    connection_pool: Any,
    candidate: Mapping[str, Any],
    now: datetime | None = None,
) -> int:
    """Process at most one provider attempt while holding campaign serialization.

    The session advisory lock spans both short database transactions and the
    external call. A crash after handoff leaves durable indeterminate work;
    it is never retried automatically and blocks active cancellation.
    """
    current_time = now or datetime.now(timezone.utc)
    campaign_id = str(candidate.get("campaign_id") or "")
    occurrence_id = str(candidate.get("occurrence_id") or "")
    delivery_id = str(candidate.get("delivery_id") or "")
    user_id = str(candidate.get("user_id") or "")
    if not all((campaign_id, occurrence_id, delivery_id, user_id)):
        return 0

    async with connection_pool.connection() as conn:
        await attempt_repo.acquire_campaign_serialization(
            conn,
            campaign_id=campaign_id,
        )
        try:
            bundle = await attempt_repo.lock_delivery_bundle(
                conn,
                campaign_id=campaign_id,
                occurrence_id=occurrence_id,
                delivery_id=delivery_id,
                user_id=user_id,
            )
            if bundle is None:
                await conn.commit()
                return 0
            if (
                bundle["campaign_status"] != "sending"
                or bundle["content_source_kind"] != "occurrence"
                or bundle["occurrence_status"] != "materialized"
                or bundle["status"] != "pending"
                or bundle["channel"] != "email"
                or int(bundle["attempts"] or 0) >= MAX_ATTEMPTS
                or bundle["eligibility_outcome"] != "eligible"
                or bundle["cancelled_at"] is not None
            ):
                await conn.commit()
                return 0

            open_attempt = await attempt_repo.read_open_attempt(
                conn,
                delivery_id=delivery_id,
            )
            if open_attempt is not None:
                # `provider_handoff` after a process crash and explicit
                # `indeterminate` both mean the provider may already own the
                # message. No automatic second call is safe.
                await conn.commit()
                return 0

            async with conn.cursor(row_factory=dict_row) as cur:
                status, error, prepared = (
                    await teacher_offer_campaign_email_service.prepare_email_for_notification(
                        cur,
                        bundle,
                        now=current_time,
                    )
                )
            if status != "ready" or prepared is None:
                processed = await attempt_repo.finish_preflight_without_provider(
                    conn,
                    delivery_id=delivery_id,
                    status=status,
                    error_text=error,
                    resolved_at=current_time,
                )
                if processed:
                    await completion_repo.reconcile_materialized_occurrence(
                        conn,
                        campaign_id=campaign_id,
                        occurrence_id=occurrence_id,
                        completed_at=current_time,
                    )
                    await completion_repo.reconcile_campaign_completion(
                        conn,
                        campaign_id=campaign_id,
                        completed_at=current_time,
                    )
                await conn.commit()
                return int(processed)

            attempt_number = int(bundle["attempts"] or 0) + 1
            idempotency_key = _provider_idempotency_key(
                delivery_id=delivery_id,
                attempt_number=attempt_number,
            )
            attempt = await attempt_repo.create_provider_handoff(
                conn,
                campaign_id=campaign_id,
                occurrence_id=occurrence_id,
                occurrence_recipient_id=str(bundle["occurrence_recipient_id"]),
                delivery_id=delivery_id,
                attempt_number=attempt_number,
                provider_name=PROVIDER_NAME,
                idempotency_key=idempotency_key,
                handoff_started_at=current_time,
            )
            await conn.commit()

            outcome = "provider_accepted"
            provider_message_id: str | None = None
            failure_reason: str | None = None
            try:
                result = await email_service.send_email(
                    conn=conn,
                    to_email=prepared.to_email,
                    subject=prepared.subject,
                    text_body=prepared.text_body,
                    html_body=prepared.html_body,
                    headers=prepared.headers,
                    required=True,
                    idempotency_key=idempotency_key,
                )
                provider_message_id = str(
                    result.provider_message_id or ""
                ).strip() or None
                if provider_message_id is None:
                    outcome = "indeterminate"
                    failure_reason = "provider_acceptance_missing_message_id"
            except (email_service.EmailRecipientOptedOut, email_service.EmailTransportUnavailableError) as exc:
                outcome = "failed"
                failure_reason = exc.code
            except email_service.EmailDeliveryError as exc:
                outcome = "indeterminate"
                failure_reason = exc.code
            except asyncio.CancelledError:
                # The committed `provider_handoff` remains unresolved. It is
                # deliberately not rewritten because the call may have crossed
                # the provider boundary before cancellation reached this task.
                raise
            except Exception:
                outcome = "indeterminate"
                failure_reason = "provider_handoff_indeterminate"

            resolved_at = datetime.now(timezone.utc)
            await attempt_repo.resolve_provider_attempt(
                conn,
                attempt_id=str(attempt["attempt_id"]),
                delivery_id=delivery_id,
                status=outcome,
                resolved_at=resolved_at,
                provider_message_id=provider_message_id,
                failure_reason=failure_reason,
            )
            if outcome != "indeterminate":
                await completion_repo.reconcile_materialized_occurrence(
                    conn,
                    campaign_id=campaign_id,
                    occurrence_id=occurrence_id,
                    completed_at=resolved_at,
                )
                await completion_repo.reconcile_campaign_completion(
                    conn,
                    campaign_id=campaign_id,
                    completed_at=resolved_at,
                )
            await conn.commit()
            return 1
        finally:
            await attempt_repo.release_campaign_serialization(
                conn,
                campaign_id=campaign_id,
            )


__all__ = ["MAX_ATTEMPTS", "PROVIDER_NAME", "deliver_one"]
