"""Explicit Teacher Offer Campaign occurrence schedule authority."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from ..db import pool
from ..repositories import teacher_offer_campaign_occurrence_schedules as schedule_repo
from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
from ..repositories import teacher_offer_campaigns as campaign_repo


STOCKHOLM_TIMEZONE = "Europe/Stockholm"
_STOCKHOLM = ZoneInfo(STOCKHOLM_TIMEZONE)
MAX_OCCURRENCES = 365


class CampaignScheduleError(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class ResolvedOccurrence:
    local_date: date
    local_time: time
    timezone: str
    due_at: datetime
    send_until_at: datetime


def _uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise CampaignScheduleError(code) from exc


def _aware_utc(value: datetime, *, code: str) -> datetime:
    if value.tzinfo is None:
        raise CampaignScheduleError(code)
    return value.astimezone(timezone.utc)


def resolve_stockholm_occurrence(
    *,
    local_date: date,
    local_time: time,
    starts_at: datetime,
    ends_at: datetime,
) -> ResolvedOccurrence:
    """Resolve exactly one unambiguous Stockholm wall-clock time.

    Both folds are round-tripped. Zero distinct valid instants means a DST
    gap; two means an overlap. A supplied offset is rejected instead of being
    mistaken for schedule authority.
    """
    if local_time.tzinfo is not None:
        raise CampaignScheduleError("campaign_occurrence_time_requires_stockholm_local")
    starts_utc = _aware_utc(starts_at, code="campaign_window_requires_timezone")
    ends_utc = _aware_utc(ends_at, code="campaign_window_requires_timezone")
    wall_time = local_time.replace(tzinfo=None)
    naive = datetime.combine(local_date, wall_time)
    candidates: dict[datetime, datetime] = {}
    for fold in (0, 1):
        localized = naive.replace(tzinfo=_STOCKHOLM, fold=fold)
        instant = localized.astimezone(timezone.utc)
        roundtrip = instant.astimezone(_STOCKHOLM)
        if roundtrip.replace(tzinfo=None) == naive:
            candidates[instant] = roundtrip

    if not candidates:
        raise CampaignScheduleError("campaign_occurrence_time_nonexistent")
    if len(candidates) > 1:
        raise CampaignScheduleError("campaign_occurrence_time_ambiguous")

    due_at = next(iter(candidates))
    if due_at < starts_utc or due_at >= ends_utc:
        raise CampaignScheduleError("campaign_occurrence_outside_window")

    next_midnight = datetime.combine(
        local_date + timedelta(days=1),
        time.min,
        tzinfo=_STOCKHOLM,
    ).astimezone(timezone.utc)
    send_until_at = min(due_at + timedelta(hours=2), ends_utc, next_midnight)
    if send_until_at <= due_at:
        raise CampaignScheduleError("campaign_occurrence_window_elapsed")

    return ResolvedOccurrence(
        local_date=local_date,
        local_time=wall_time,
        timezone=STOCKHOLM_TIMEZONE,
        due_at=due_at,
        send_until_at=send_until_at,
    )


def canonical_schedule_hash(items: Sequence[Mapping[str, Any]]) -> str | None:
    if not items:
        return None
    payload = [
        {
            "id": str(item["id"]),
            "ordinal": int(item["ordinal"]),
            "stockholm_local_date": item["stockholm_local_date"].isoformat(),
            "stockholm_local_time": item["stockholm_local_time"].isoformat(),
            "timezone": STOCKHOLM_TIMEZONE,
            "due_at": item["due_at"].astimezone(timezone.utc).isoformat(),
            "send_until_at": item["send_until_at"].astimezone(timezone.utc).isoformat(),
        }
        for item in items
    ]
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _public_schedule(
    campaign: Mapping[str, Any], items: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    return {
        "campaign_id": str(campaign["id"]),
        "timezone": STOCKHOLM_TIMEZONE,
        "revision": int(campaign["occurrence_schedule_revision"]),
        "schedule_hash": campaign.get("occurrence_schedule_hash"),
        "items": [
            {
                "id": str(item["id"]),
                "ordinal": int(item["ordinal"]),
                "local_date": item["stockholm_local_date"],
                "local_time": item["stockholm_local_time"],
                "timezone": str(item["timezone"]),
                "due_at": item["due_at"],
                "send_until_at": item["send_until_at"],
                "lifecycle_status": str(item["lifecycle_status"]),
                "eligible_count": int(item.get("eligible_count") or 0),
                "sent_count": int(item.get("sent_count") or 0),
                "failed_count": int(item.get("failed_count") or 0),
                "stopped_count": int(item.get("stopped_count") or 0),
            }
            for item in items
        ],
    }


def _same_schedule(
    current: Sequence[Mapping[str, Any]], target: Sequence[Mapping[str, Any]]
) -> bool:
    if len(current) != len(target):
        return False
    keys = (
        "id",
        "ordinal",
        "stockholm_local_date",
        "stockholm_local_time",
        "timezone",
        "due_at",
        "send_until_at",
    )
    for old, new in zip(current, target, strict=True):
        for key in keys:
            old_value = old[key]
            new_value = new[key]
            if isinstance(old_value, datetime):
                old_value = old_value.astimezone(timezone.utc)
            if isinstance(new_value, datetime):
                new_value = new_value.astimezone(timezone.utc)
            if str(old_value) != str(new_value):
                return False
    return True


async def _owned_campaign(
    conn: Any, *, campaign_id: str, teacher_id: str, for_update: bool
) -> dict[str, Any]:
    campaign = await campaign_repo.get_campaign(
        conn,
        campaign_id,
        for_update=for_update,
    )
    if campaign is None:
        raise CampaignScheduleError("campaign_not_found", status_code=404)
    if str(campaign["teacher_id"]) != teacher_id:
        raise CampaignScheduleError("campaign_not_owned", status_code=403)
    return campaign


async def get_schedule(
    *,
    campaign_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=False,
        )
        items = await schedule_repo.list_occurrences(
            active_conn,
            campaign_id=normalized_campaign,
        )
        return _public_schedule(campaign, items)

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def replace_schedule(
    *,
    campaign_id: str,
    teacher_id: str,
    expected_revision: int,
    occurrences: Sequence[Mapping[str, Any]],
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")
    if isinstance(expected_revision, bool) or int(expected_revision) < 0:
        raise CampaignScheduleError("campaign_schedule_revision_invalid")
    expected = int(expected_revision)
    if len(occurrences) > MAX_OCCURRENCES:
        raise CampaignScheduleError("campaign_occurrence_limit_exceeded")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=True,
        )
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignScheduleError("campaign_not_draft", status_code=409)
        current_revision = int(campaign["occurrence_schedule_revision"])
        if current_revision != expected:
            raise CampaignScheduleError(
                "campaign_schedule_precondition_failed", status_code=412
            )

        current = await schedule_repo.list_occurrences(
            active_conn,
            campaign_id=normalized_campaign,
        )
        current_by_id = {str(item["id"]): item for item in current}
        current_by_date = {item["stockholm_local_date"]: item for item in current}
        seen_dates: set[date] = set()
        requested_ids: set[str] = set()
        planned: list[dict[str, Any]] = []
        for raw in occurrences:
            local_date = raw.get("local_date")
            local_time = raw.get("local_time")
            if not isinstance(local_date, date) or isinstance(local_date, datetime):
                raise CampaignScheduleError("campaign_occurrence_date_invalid")
            if not isinstance(local_time, time):
                raise CampaignScheduleError("campaign_occurrence_time_invalid")
            if local_date in seen_dates:
                raise CampaignScheduleError("campaign_occurrence_date_duplicate")
            seen_dates.add(local_date)

            supplied_id = raw.get("id")
            if supplied_id is not None:
                occurrence_id = _uuid(
                    supplied_id, code="campaign_occurrence_id_invalid"
                )
                if occurrence_id not in current_by_id:
                    raise CampaignScheduleError(
                        "campaign_occurrence_identity_not_found", status_code=409
                    )
            elif local_date in current_by_date:
                occurrence_id = str(current_by_date[local_date]["id"])
            else:
                occurrence_id = str(uuid4())
            if occurrence_id in requested_ids:
                raise CampaignScheduleError("campaign_occurrence_identity_duplicate")
            requested_ids.add(occurrence_id)

            resolved = resolve_stockholm_occurrence(
                local_date=local_date,
                local_time=local_time,
                starts_at=campaign["starts_at"],
                ends_at=campaign["ends_at"],
            )
            planned.append(
                {
                    "id": occurrence_id,
                    "stockholm_local_date": resolved.local_date,
                    "stockholm_local_time": resolved.local_time,
                    "timezone": resolved.timezone,
                    "due_at": resolved.due_at,
                    "send_until_at": resolved.send_until_at,
                    "exists": occurrence_id in current_by_id,
                }
            )

        planned.sort(key=lambda item: (item["due_at"], item["id"]))
        for ordinal, item in enumerate(planned, start=1):
            item["ordinal"] = ordinal
            item["lifecycle_status"] = "planned"

        target_hash = canonical_schedule_hash(planned)
        if _same_schedule(current, planned) and (
            campaign.get("occurrence_schedule_hash") == target_hash
        ):
            return _public_schedule(campaign, current)

        await schedule_repo.replace_active_occurrences(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            occurrences=planned,
        )
        moved = await schedule_repo.update_schedule_evidence(
            active_conn,
            campaign_id=normalized_campaign,
            expected_revision=expected,
            next_revision=expected + 1,
            schedule_hash=target_hash,
        )
        if not moved:
            raise CampaignScheduleError(
                "campaign_schedule_precondition_failed", status_code=412
            )
        if str(campaign.get("content_source_kind")) == "occurrence":
            await content_repo.create_missing_contents(
                active_conn, campaign_id=normalized_campaign
            )
        campaign["occurrence_schedule_revision"] = expected + 1
        campaign["occurrence_schedule_hash"] = target_hash
        saved = await schedule_repo.list_occurrences(
            active_conn,
            campaign_id=normalized_campaign,
        )
        return _public_schedule(campaign, saved)

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


__all__ = [
    "canonical_schedule_hash",
    "CampaignScheduleError",
    "MAX_OCCURRENCES",
    "ResolvedOccurrence",
    "STOCKHOLM_TIMEZONE",
    "get_schedule",
    "replace_schedule",
    "resolve_stockholm_occurrence",
]
