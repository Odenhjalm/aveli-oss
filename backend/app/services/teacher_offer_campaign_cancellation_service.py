"""Teacher-owned active cancellation under the provider-send barrier."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import teacher_offer_campaign_delivery_attempts as attempt_repo
from ..repositories import teacher_offer_campaigns as campaign_repo


class CampaignCancellationError(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def _uuid(value: str, *, code: str) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise CampaignCancellationError(code, status_code=422) from exc


async def cancel_active_campaign(
    *,
    campaign_id: str,
    teacher_id: str,
    connection_pool: Any | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_id")
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")
    cancelled_at = now or datetime.now(timezone.utc)
    active_pool = connection_pool or pool

    async with active_pool.connection() as conn:
        await attempt_repo.acquire_campaign_serialization(
            conn,
            campaign_id=normalized_campaign,
        )
        try:
            campaign = await campaign_repo.get_campaign(
                conn,
                normalized_campaign,
                for_update=True,
            )
            if campaign is None:
                raise CampaignCancellationError(
                    "campaign_not_found",
                    status_code=404,
                )
            if str(campaign["teacher_id"]) != normalized_teacher:
                raise CampaignCancellationError(
                    "campaign_not_owned",
                    status_code=403,
                )
            if (
                str(campaign.get("content_source_kind")) != "occurrence"
                or str(campaign.get("lifecycle_status")) != "sending"
            ):
                raise CampaignCancellationError("campaign_cancel_not_sending")
            if cancelled_at >= campaign["ends_at"]:
                raise CampaignCancellationError("campaign_cancel_window_elapsed")
            if await attempt_repo.has_indeterminate_campaign_work(
                conn,
                campaign_id=normalized_campaign,
            ):
                raise CampaignCancellationError(
                    "campaign_cancellation_delivery_indeterminate"
                )

            counts = (
                await attempt_repo.cancel_actionable_occurrences_and_deliveries(
                    conn,
                    campaign_id=normalized_campaign,
                    actor_id=normalized_teacher,
                    cancelled_at=cancelled_at,
                )
            )
            cancelled = await campaign_repo.get_campaign(
                conn,
                normalized_campaign,
            )
            if cancelled is None:
                raise RuntimeError("cancelled campaign disappeared")
            await conn.commit()
            return {"campaign": cancelled, **counts}
        finally:
            await attempt_repo.release_campaign_serialization(
                conn,
                campaign_id=normalized_campaign,
            )


__all__ = ["CampaignCancellationError", "cancel_active_campaign"]
