"""Accepted-start authority for explicit-occurrence Teacher Offer Campaigns.

The transaction lock order is campaign -> occurrences -> occurrence content ->
audience.  Start records the freeze and opens JIT work; it never creates a
notification or calls an email provider.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID

from ..db import pool
from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
from ..repositories import teacher_offer_campaign_occurrence_schedules as schedule_repo
from ..repositories import teacher_offer_campaign_starts as start_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from . import education_package_campaign_service as education
from . import teacher_offer_campaign_content_service as content_service
from . import teacher_offer_campaign_schedule_service as schedule_service


class CampaignStartError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        status_code: int = 400,
        message: str | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message


def _uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise CampaignStartError(code) from exc


def canonical_content_freeze_hash(
    *,
    campaign_id: str,
    schedule_revision: int,
    schedule_hash: str,
    contents: Sequence[Mapping[str, Any]],
) -> str:
    payload = {
        "campaign_id": campaign_id,
        "schedule_revision": schedule_revision,
        "schedule_hash": schedule_hash,
        "occurrences": [
            {
                "occurrence_id": str(item["occurrence_id"]),
                "content_revision": int(item["content_revision"]),
                "content_hash": str(item["content_hash"]),
            }
            for item in contents
        ],
        "version": 1,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _same_instant(left: datetime, right: datetime) -> bool:
    return left.astimezone(timezone.utc) == right.astimezone(timezone.utc)


def _validate_schedule(
    *,
    campaign: Mapping[str, Any],
    occurrences: Sequence[Mapping[str, Any]],
    accepted_at: datetime,
) -> str:
    if not 1 <= len(occurrences) <= schedule_service.MAX_OCCURRENCES:
        raise CampaignStartError(
            "campaign_start_occurrence_count_invalid", status_code=409
        )
    if [int(item["ordinal"]) for item in occurrences] != list(
        range(1, len(occurrences) + 1)
    ):
        raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
    if len({str(item["id"]) for item in occurrences}) != len(occurrences):
        raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
    if len({item["stockholm_local_date"] for item in occurrences}) != len(occurrences):
        raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)

    for item in occurrences:
        if str(item["lifecycle_status"]) != "planned":
            raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
        if str(item["timezone"]) != schedule_service.STOCKHOLM_TIMEZONE:
            raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
        try:
            resolved = schedule_service.resolve_stockholm_occurrence(
                local_date=item["stockholm_local_date"],
                local_time=item["stockholm_local_time"],
                starts_at=campaign["starts_at"],
                ends_at=campaign["ends_at"],
            )
        except schedule_service.CampaignScheduleError as exc:
            raise CampaignStartError(exc.code, status_code=409) from exc
        if not _same_instant(item["due_at"], resolved.due_at) or not _same_instant(
            item["send_until_at"], resolved.send_until_at
        ):
            raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
        if item["send_until_at"] <= accepted_at:
            raise CampaignStartError(
                "campaign_start_occurrence_window_elapsed", status_code=409
            )

    schedule_hash = schedule_service.canonical_schedule_hash(occurrences)
    if schedule_hash is None:
        raise CampaignStartError(
            "campaign_start_occurrence_count_invalid", status_code=409
        )
    return schedule_hash


def _validate_content(
    rows: Sequence[Mapping[str, Any]],
    occurrences: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    if len(rows) != len(occurrences):
        raise CampaignStartError("campaign_start_letter_missing", status_code=409)
    occurrence_ids = [str(item["id"]) for item in occurrences]
    if [str(row["occurrence_id"]) for row in rows] != occurrence_ids:
        raise CampaignStartError("campaign_start_letter_missing", status_code=409)

    frozen: list[dict[str, Any]] = []
    for row in rows:
        raw_letter = {
            "subject": row.get("letter_subject"),
            "heading": row.get("letter_heading"),
            "body": row.get("letter_body"),
            "paragraph_secondary": row.get("letter_paragraph_secondary"),
            "cta_label": row.get("letter_cta_label"),
        }
        try:
            letter = content_service.normalize_letter(raw_letter)
        except content_service.CampaignContentError as exc:
            raise CampaignStartError(
                "campaign_start_letter_incomplete", status_code=409
            ) from exc
        revision = int(row["content_revision"])
        content_hash = str(row.get("content_hash") or "")
        if (
            revision < 1
            or content_service.canonical_content_hash(letter) != content_hash
        ):
            raise CampaignStartError("campaign_start_content_invalid", status_code=409)
        frozen.append(
            {
                "occurrence_id": str(row["occurrence_id"]),
                "content_revision": revision,
                "content_hash": content_hash,
            }
        )
    return frozen


def _validate_client_evidence(
    *,
    campaign: Mapping[str, Any],
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    expected_contents: Sequence[Mapping[str, Any]],
    frozen_contents: Sequence[Mapping[str, Any]],
) -> None:
    if (
        int(campaign["occurrence_schedule_revision"]) != expected_schedule_revision
        or str(campaign.get("occurrence_schedule_hash") or "") != expected_schedule_hash
    ):
        raise CampaignStartError("campaign_start_schedule_stale", status_code=412)
    expected = [
        {
            "occurrence_id": _uuid(
                item.get("occurrence_id"), code="campaign_start_occurrence_id_invalid"
            ),
            "content_revision": int(item.get("content_revision", -1)),
            "content_hash": str(item.get("content_hash") or ""),
        }
        for item in expected_contents
    ]
    if expected != list(frozen_contents):
        raise CampaignStartError("campaign_start_content_stale", status_code=412)


def _validate_audience(
    campaign: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]
) -> None:
    if campaign.get("audience_resolved_at") is None:
        raise CampaignStartError("campaign_start_audience_unresolved", status_code=409)
    if len(rows) != int(campaign["audience_total"]):
        raise CampaignStartError("campaign_start_audience_stale", status_code=409)
    if sum(row["outcome"] == "queued" for row in rows) != int(
        campaign["audience_reachable"]
    ):
        raise CampaignStartError("campaign_start_audience_stale", status_code=409)
    if sum(row["outcome"] == "suppressed_ownership" for row in rows) != int(
        campaign["audience_suppressed_ownership"]
    ):
        raise CampaignStartError("campaign_start_audience_stale", status_code=409)
    if any(row.get("notification_id") is not None for row in rows):
        raise CampaignStartError("campaign_start_audience_stale", status_code=409)


async def start_occurrence_campaign(
    *,
    campaign_id: str,
    teacher_id: str,
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    expected_contents: Sequence[Mapping[str, Any]],
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn, normalized_campaign, for_update=True
        )
        if campaign is None:
            raise CampaignStartError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher:
            raise CampaignStartError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignStartError("campaign_not_draft", status_code=409)
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignStartError("campaign_start_not_occurrence", status_code=409)

        accepted_at = await start_repo.transaction_time(active_conn)
        if not (campaign["starts_at"] <= accepted_at < campaign["ends_at"]):
            raise CampaignStartError("campaign_start_outside_window", status_code=409)

        # Canonical lock order.  Validation follows only after every frozen
        # member is locked, so a failed start rolls back without partial state.
        occurrences = await schedule_repo.list_occurrences(
            active_conn, campaign_id=normalized_campaign, for_update=True
        )
        contents = await content_repo.list_contents(
            active_conn, campaign_id=normalized_campaign, for_update=True
        )
        audience = await campaign_repo.list_recipients_for_update(
            active_conn, campaign_id=normalized_campaign
        )

        actual_schedule_hash = _validate_schedule(
            campaign=campaign,
            occurrences=occurrences,
            accepted_at=accepted_at,
        )
        if actual_schedule_hash != str(campaign.get("occurrence_schedule_hash") or ""):
            raise CampaignStartError("campaign_start_schedule_invalid", status_code=409)
        frozen_contents = _validate_content(contents, occurrences)
        _validate_client_evidence(
            campaign=campaign,
            expected_schedule_revision=expected_schedule_revision,
            expected_schedule_hash=expected_schedule_hash,
            expected_contents=expected_contents,
            frozen_contents=frozen_contents,
        )
        _validate_audience(campaign, audience)

        # Imported here to keep the older one-shot service independent.  Both
        # checks are still the canonical offer ownership/readiness boundary.
        from . import teacher_offer_campaign_service as campaign_service

        await campaign_service._load_owned_offer(
            active_conn,
            special_offer_id=str(campaign["special_offer_id"]),
            teacher_id=normalized_teacher,
        )
        try:
            await campaign_service.require_campaign_eligible_offer(
                active_conn, special_offer_id=str(campaign["special_offer_id"])
            )
        except campaign_service.CampaignDomainError as exc:
            raise CampaignStartError(exc.code, status_code=exc.status_code) from exc

        snapshot = await education.draft_snapshot(active_conn, str(campaign["special_offer_id"]))
        issues = [issue for letter in contents for issue in education.draft_issues(letter, snapshot)]
        if issues:
            raise education.CampaignCopyConflict(issues)

        # Run the launch check last to prioritize more specific errors.
        offer_image_changed_at = await campaign_repo.read_offer_letter_image_changed_at(
            active_conn, special_offer_id=str(campaign["special_offer_id"])
        )
        if not content_service.has_current_occurrence_preview(
            contents, offer_image_changed_at=offer_image_changed_at
        ):
            raise CampaignStartError(
                content_service.PREVIEW_REQUIRED_CODE,
                status_code=409,
                message=content_service.PREVIEW_REQUIRED_MESSAGE_SV,
            )

        freeze_hash = canonical_content_freeze_hash(
            campaign_id=normalized_campaign,
            schedule_revision=expected_schedule_revision,
            schedule_hash=expected_schedule_hash,
            contents=frozen_contents,
        )
        started = await start_repo.accept_occurrence_start(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            expected_schedule_revision=expected_schedule_revision,
            expected_schedule_hash=expected_schedule_hash,
            content_freeze_hash=freeze_hash,
        )
        if started is None:
            raise CampaignStartError("campaign_start_conflict", status_code=409)
        started["occurrence_count"] = len(occurrences)
        started["notifications_created"] = 0
        return started

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


__all__ = [
    "CampaignStartError",
    "canonical_content_freeze_hash",
    "start_occurrence_campaign",
]
