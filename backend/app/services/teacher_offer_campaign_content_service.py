"""Occurrence-owned Teacher Offer Campaign letter and promotion authority."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg.rows import dict_row

from ..db import pool
from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
from ..repositories import teacher_offer_campaign_occurrence_schedules as schedule_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from . import education_package_campaign_service as education
from . import email_service


COMPOSITION_VERSION = campaign_repo.COMPOSITION_VERSION

PREVIEW_REQUIRED_CODE = "campaign_start_preview_required"
PREVIEW_REQUIRED_MESSAGE_SV = (
    "Skicka ett prov till dig själv innan du startar kampanjen. Inget brev "
    "har ett aktuellt prov: antingen har inget prov skickats, eller så har "
    "brevet eller erbjudandet ändrats sedan det senaste provet."
)
_FIELDS = (
    "subject",
    "heading",
    "body",
    "paragraph_secondary",
    "cta_label",
)
_MAX_LENGTHS = {
    "subject": 160,
    "heading": 120,
    "body": 4000,
    "paragraph_secondary": 400,
    "cta_label": 40,
}


class CampaignContentError(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def _uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise CampaignContentError(code) from exc


def normalize_letter(letter: Mapping[str, Any]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    if set(letter) != set(_FIELDS):
        raise CampaignContentError("campaign_occurrence_letter_invalid", status_code=422)
    for field in _FIELDS:
        value = str(letter.get(field) or "").strip()
        if not value:
            raise CampaignContentError(
                f"campaign_occurrence_letter_{field}_required", status_code=422
            )
        if len(value) > _MAX_LENGTHS[field]:
            raise CampaignContentError(
                f"campaign_occurrence_letter_{field}_too_long", status_code=422
            )
        normalized[field] = value
    return normalized


def canonical_content_hash(letter: Mapping[str, str]) -> str:
    canonical = json.dumps(
        {field: letter[field] for field in _FIELDS},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_etag(*, occurrence_id: str, revision: int, content_hash: str | None) -> str:
    identity = f"{occurrence_id}\0{revision}\0{content_hash or 'empty'}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f'"teacher-offer-campaign-occurrence-content:{digest}"'


def _if_match_contains(if_match: str | None, expected: str) -> bool:
    return expected in {
        candidate.strip() for candidate in str(if_match or "").split(",")
    }


def occurrence_preview_is_current(
    row: Mapping[str, Any],
    *,
    offer_image_changed_at: datetime | None = None,
) -> bool:
    """Verify that the test send covers the current letter version, composition and image."""
    return bool(
        row.get("preview_sent_at") is not None
        and row.get("preview_content_revision") == int(row["content_revision"])
        and row.get("preview_composition_version") == COMPOSITION_VERSION
        and preview_postdates_offer_image(
            row.get("preview_sent_at"), offer_image_changed_at
        )
    )


def preview_postdates_offer_image(
    preview_sent_at: datetime | None,
    offer_image_changed_at: datetime | None,
) -> bool:
    if preview_sent_at is None:
        return False
    return offer_image_changed_at is None or preview_sent_at >= offer_image_changed_at


def has_current_occurrence_preview(
    rows: Sequence[Mapping[str, Any]],
    *,
    offer_image_changed_at: datetime | None,
) -> bool:
    return any(
        occurrence_preview_is_current(
            row, offer_image_changed_at=offer_image_changed_at
        )
        for row in rows
    )


async def _projection_context(conn: Any, campaign: Mapping[str, Any]) -> dict[str, Any]:
    offer_id = str(campaign["special_offer_id"])
    if campaign.get("lifecycle_status") == "draft":
        snapshot = await education.draft_snapshot(conn, offer_id)
        if snapshot:
            return {"offer_image_changed_at": snapshot["image_changed_at"], "snapshot": snapshot}
    return {"offer_image_changed_at": await campaign_repo.read_offer_letter_image_changed_at(
        conn, special_offer_id=offer_id)}


def _projection(
    row: Mapping[str, Any],
    *,
    offer_image_changed_at: datetime | None = None,
    snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    revision = int(row["content_revision"])
    content_hash = row.get("content_hash")
    preview_current = occurrence_preview_is_current(
        row, offer_image_changed_at=offer_image_changed_at
    )
    return {
        "occurrence_id": str(row["occurrence_id"]),
        "ordinal": int(row["ordinal"]),
        "local_date": row["stockholm_local_date"],
        "local_time": row["stockholm_local_time"],
        "timezone": str(row["timezone"]),
        "due_at": row["due_at"],
        "send_until_at": row["send_until_at"],
        "occurrence_status": str(row["occurrence_status"]),
        "content": {
            "subject": row.get("letter_subject"),
            "heading": row.get("letter_heading"),
            "body": row.get("letter_body"),
            "paragraph_secondary": row.get("letter_paragraph_secondary"),
            "cta_label": row.get("letter_cta_label"),
        },
        "revision": revision,
        "content_hash": content_hash,
        "content_updated_at": row.get("content_updated_at"),
        "etag": build_etag(
            occurrence_id=str(row["occurrence_id"]),
            revision=revision,
            content_hash=content_hash,
        ),
        "provenance": row.get("provenance"),
        "current_generation_item_id": row.get("current_generation_item_id"),
        "preview_sent_at": row.get("preview_sent_at"),
        "preview_content_revision": row.get("preview_content_revision"),
        "preview_composition_version": row.get("preview_composition_version"),
        "preview_current": preview_current,
        "copy_issues": education.draft_issues(row, snapshot) if revision else [],
    }


def _list_projection(
    campaign: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    *,
    offer_image_changed_at: datetime | None = None,
    snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "campaign_id": str(campaign["id"]),
        "content_source_kind": str(campaign["content_source_kind"]),
        "schedule_revision": int(campaign["occurrence_schedule_revision"]),
        "schedule_hash": campaign.get("occurrence_schedule_hash"),
        "items": [
            _projection(row, offer_image_changed_at=offer_image_changed_at, snapshot=snapshot)
            for row in rows
        ],
    }


async def _owned_campaign(
    conn: Any, *, campaign_id: str, teacher_id: str, for_update: bool
) -> dict[str, Any]:
    campaign = await campaign_repo.get_campaign(
        conn, campaign_id, for_update=for_update
    )
    if campaign is None:
        raise CampaignContentError("campaign_not_found", status_code=404)
    if str(campaign["teacher_id"]) != teacher_id:
        raise CampaignContentError("campaign_not_owned", status_code=403)
    return campaign


async def list_occurrence_letters(
    *, campaign_id: str, teacher_id: str, conn: Any | None = None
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
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignContentError(
                "campaign_occurrence_content_not_selected", status_code=409
            )
        rows = await content_repo.list_contents(
            active_conn, campaign_id=normalized_campaign
        )
        return _list_projection(
            campaign,
            rows,
            **await _projection_context(active_conn, campaign),
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_occurrence_letter(
    *,
    campaign_id: str,
    occurrence_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_occurrence = _uuid(
        occurrence_id, code="campaign_occurrence_id_invalid"
    )
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=False,
        )
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignContentError(
                "campaign_occurrence_content_not_selected", status_code=409
            )
        row = await content_repo.get_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
        )
        if row is None:
            raise CampaignContentError("campaign_occurrence_not_found", status_code=404)
        return _projection(
            row,
            **await _projection_context(active_conn, campaign),
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def update_occurrence_letter(
    *,
    campaign_id: str,
    occurrence_id: str,
    teacher_id: str,
    letter: Mapping[str, Any],
    if_match: str | None,
    conn: Any | None = None,
) -> dict[str, Any]:
    if not str(if_match or "").strip():
        raise CampaignContentError(
            "campaign_occurrence_letter_precondition_required", status_code=428
        )
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_occurrence = _uuid(
        occurrence_id, code="campaign_occurrence_id_invalid"
    )
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")
    normalized_letter = normalize_letter(letter)
    next_hash = canonical_content_hash(normalized_letter)

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=True,
        )
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignContentError("campaign_not_draft", status_code=409)
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignContentError(
                "campaign_occurrence_content_not_selected", status_code=409
            )
        row = await content_repo.get_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
            for_update=True,
        )
        if row is None:
            raise CampaignContentError("campaign_occurrence_not_found", status_code=404)
        context = await _projection_context(active_conn, campaign)
        current = _projection(row, **context)
        if not _if_match_contains(if_match, current["etag"]):
            raise CampaignContentError(
                "campaign_occurrence_letter_precondition_failed", status_code=412
            )
        if next_hash == row.get("content_hash"):
            return current
        provenance = str(row.get("provenance") or "")
        next_provenance = (
            "generated_then_edited"
            if provenance in {"generated", "generated_then_edited"}
            else "manual"
        )
        moved = await content_repo.update_content_cas(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
            expected_revision=int(row["content_revision"]),
            expected_hash=row.get("content_hash"),
            letter=normalized_letter,
            next_hash=next_hash,
            next_provenance=next_provenance,
        )
        if not moved:
            raise CampaignContentError(
                "campaign_occurrence_letter_precondition_failed", status_code=412
            )
        updated = await content_repo.get_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
        )
        if updated is None:
            raise CampaignContentError("campaign_occurrence_not_found", status_code=404)
        return _projection(updated, **context)

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def promote_legacy_draft(
    *,
    campaign_id: str,
    teacher_id: str,
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")
    schedule_hash = str(expected_schedule_hash or "").strip().lower()
    if len(schedule_hash) != 64 or any(ch not in "0123456789abcdef" for ch in schedule_hash):
        raise CampaignContentError("campaign_schedule_hash_invalid", status_code=422)

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=True,
        )
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignContentError("campaign_not_draft", status_code=409)
        if (
            int(campaign["occurrence_schedule_revision"])
            != int(expected_schedule_revision)
            or campaign.get("occurrence_schedule_hash") != schedule_hash
        ):
            raise CampaignContentError(
                "campaign_schedule_precondition_failed", status_code=412
            )
        occurrences = await schedule_repo.list_occurrences(
            active_conn, campaign_id=normalized_campaign
        )
        if not occurrences:
            raise CampaignContentError("campaign_occurrence_schedule_required", status_code=409)

        if str(campaign["content_source_kind"]) == "occurrence":
            if campaign.get("legacy_content_promoted_at") is None:
                raise CampaignContentError(
                    "campaign_occurrence_source_already_selected", status_code=409
                )
            rows = await content_repo.list_contents(
                active_conn, campaign_id=normalized_campaign
            )
            return _list_projection(
                campaign,
                rows,
                **await _projection_context(active_conn, campaign),
            )
        if str(campaign["content_source_kind"]) != "legacy_campaign":
            raise CampaignContentError("campaign_content_source_invalid", status_code=409)

        legacy = normalize_letter(
            {
                "subject": campaign.get("letter_subject"),
                "heading": campaign.get("letter_heading"),
                "body": campaign.get("letter_body"),
                "paragraph_secondary": campaign.get("letter_paragraph_secondary"),
                "cta_label": campaign.get("letter_cta_label"),
            }
        )
        legacy_hash = canonical_content_hash(legacy)
        await content_repo.create_missing_contents(
            active_conn, campaign_id=normalized_campaign
        )
        seed_id = str(occurrences[0]["id"])
        seeded = await content_repo.seed_legacy_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=seed_id,
            letter=legacy,
            content_hash=legacy_hash,
        )
        if not seeded:
            raise CampaignContentError("campaign_legacy_promotion_conflict", status_code=409)
        moved = await content_repo.promote_campaign_source(
            active_conn,
            campaign_id=normalized_campaign,
            expected_schedule_revision=int(expected_schedule_revision),
            expected_schedule_hash=schedule_hash,
            seed_occurrence_id=seed_id,
            legacy_content_hash=legacy_hash,
        )
        if not moved:
            raise CampaignContentError("campaign_legacy_promotion_conflict", status_code=409)
        campaign["content_source_kind"] = "occurrence"
        campaign["legacy_content_promoted_at"] = True
        campaign["legacy_seed_occurrence_id"] = seed_id
        campaign["legacy_seed_content_hash"] = legacy_hash
        rows = await content_repo.list_contents(
            active_conn, campaign_id=normalized_campaign
        )
        return _list_projection(
            campaign,
            rows,
            **await _projection_context(active_conn, campaign),
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def send_occurrence_preview(
    *,
    campaign_id: str,
    occurrence_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, code="campaign_invalid_campaign_id")
    normalized_occurrence = _uuid(
        occurrence_id, code="campaign_occurrence_id_invalid"
    )
    normalized_teacher = _uuid(teacher_id, code="campaign_invalid_teacher_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await _owned_campaign(
            active_conn,
            campaign_id=normalized_campaign,
            teacher_id=normalized_teacher,
            for_update=True,
        )
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignContentError("campaign_not_draft", status_code=409)
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignContentError(
                "campaign_occurrence_content_not_selected", status_code=409
            )
        row = await content_repo.get_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
            for_update=True,
        )
        if row is None:
            raise CampaignContentError("campaign_occurrence_not_found", status_code=404)
        revision = int(row["content_revision"])
        if revision <= 0 or row.get("content_hash") is None:
            raise CampaignContentError(
                "campaign_occurrence_preview_unavailable", status_code=409
            )

        from . import teacher_offer_campaign_email_service as campaign_email

        async with active_conn.cursor(row_factory=dict_row) as cur:
            try:
                sent_to = await campaign_email.send_occurrence_preview_to_teacher(
                    cur,
                    campaign_id=normalized_campaign,
                    occurrence_id=normalized_occurrence,
                    teacher_id=normalized_teacher,
                )
            except campaign_email.PublicDestinationUnavailable as exc:
                raise CampaignContentError(str(exc), status_code=409) from exc
            except education.CampaignCopyConflict:
                raise
            except ValueError as exc:
                raise CampaignContentError(
                    "campaign_occurrence_preview_unavailable", status_code=409
                ) from exc
            except email_service.EmailRecipientOptedOut as exc:
                raise CampaignContentError(exc.code, status_code=409) from exc
            except email_service.EmailServiceError as exc:
                raise CampaignContentError(
                    "campaign_preview_send_failed", status_code=502
                ) from exc

        recorded = await content_repo.record_preview_success(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
            expected_revision=revision,
        )
        if not recorded:
            raise CampaignContentError(
                "campaign_occurrence_preview_state_conflict", status_code=409
            )
        updated = await content_repo.get_content(
            active_conn,
            campaign_id=normalized_campaign,
            occurrence_id=normalized_occurrence,
        )
        if updated is None:
            raise CampaignContentError("campaign_occurrence_not_found", status_code=404)
        return {
            "sent_to": sent_to,
            "letter": _projection(
                updated,
                **await _projection_context(active_conn, campaign),
            ),
        }

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


__all__ = [
    "COMPOSITION_VERSION",
    "CampaignContentError",
    "PREVIEW_REQUIRED_CODE",
    "PREVIEW_REQUIRED_MESSAGE_SV",
    "build_etag",
    "canonical_content_hash",
    "get_occurrence_letter",
    "has_current_occurrence_preview",
    "list_occurrence_letters",
    "normalize_letter",
    "occurrence_preview_is_current",
    "preview_postdates_offer_image",
    "promote_legacy_draft",
    "send_occurrence_preview",
    "update_occurrence_letter",
]
