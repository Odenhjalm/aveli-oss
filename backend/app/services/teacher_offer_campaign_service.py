
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg.rows import dict_row

from ..db import pool
from ..repositories import special_offers as special_offers_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from . import education_package_campaign_service as education
from . import (
    email_service,
    notification_service,
    special_offer_public_openability_service,
    teacher_offer_campaign_content_service as content_service,
)

logger = logging.getLogger(__name__)

CAMPAIGN_NOTIFICATION_TYPE = "teacher_offer_campaign"
TEACHER_DISCARD_REASON = "teacher_discarded_draft"

DEFAULT_AUDIENCE_KIND = "all_active_learners"

# Bound the campaign window to keep the schedule meaningful.
MIN_CAMPAIGN_DURATION = timedelta(hours=1)
MAX_CAMPAIGN_DURATION = timedelta(days=365)

_LETTER_FIELDS: tuple[str, ...] = (
    "subject",
    "title",
    "heading",
    "body",
    "paragraph_secondary",
    "cta_label",
)

# Limit field lengths to fit the subject line and rendered controls.
_LETTER_MAX_LENGTHS: dict[str, int] = {
    "subject": 160,
    "title": 120,
    "heading": 120,
    "body": 4000,
    "paragraph_secondary": 400,
    "cta_label": 40,
}


class CampaignDomainError(RuntimeError):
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


def legacy_preview_is_current(
    campaign: Mapping[str, Any],
    *,
    offer_image_changed_at: datetime | None,
) -> bool:
    """Check that a one-time campaign preview matches the current message."""
    preview_sent_at = campaign.get("preview_sent_at")
    content_updated_at = campaign.get("content_updated_at")
    return bool(
        preview_sent_at is not None
        and content_updated_at is not None
        and preview_sent_at >= content_updated_at
        and campaign.get("preview_composition_version") == campaign_repo.COMPOSITION_VERSION
        and content_service.preview_postdates_offer_image(
            preview_sent_at, offer_image_changed_at
        )
    )


@dataclass(frozen=True)
class AudienceSummary:
    """Return the two audience counts displayed before sending."""

    total: int
    suppressed_ownership: int
    reachable: int
    without_email: int


def _normalize_uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise CampaignDomainError(code) from exc


def _normalize_letter(letter: Mapping[str, Any]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for field_name in _LETTER_FIELDS:
        value = str(letter.get(field_name) or "").strip()
        if not value:
            raise CampaignDomainError(f"campaign_letter_{field_name}_required")
        if len(value) > _LETTER_MAX_LENGTHS[field_name]:
            raise CampaignDomainError(f"campaign_letter_{field_name}_too_long")
        normalized[field_name] = value
    return normalized


def _normalize_window(
    starts_at: datetime,
    ends_at: datetime,
    *,
    now: datetime,
) -> tuple[datetime, datetime]:
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise CampaignDomainError("campaign_window_requires_timezone")
    if ends_at <= starts_at:
        raise CampaignDomainError("campaign_window_ends_before_start")
    duration = ends_at - starts_at
    if duration < MIN_CAMPAIGN_DURATION:
        raise CampaignDomainError("campaign_window_too_short")
    if duration > MAX_CAMPAIGN_DURATION:
        raise CampaignDomainError("campaign_window_too_long")
    if ends_at <= now:
        raise CampaignDomainError("campaign_window_already_elapsed")
    return starts_at, ends_at


CAMPAIGN_READINESS_RECOVERY: dict[str, tuple[str, str]] = {
    "special_offer_lifecycle_ineligible": (
        "campaign_offer_not_active",
        "Erbjudandet är inte aktivt. Aktivera det först.",
    ),
    "special_offer_title_missing": (
        "campaign_offer_title_missing",
        "Erbjudandet saknar rubrik. Spara en rubrik i Redigera erbjudande.",
    ),
    "special_offer_image_missing_or_invalid": (
        "campaign_offer_image_missing_or_invalid",
        "Erbjudandet behöver en användbar bild. Lägg till eller välj en bild.",
    ),
    "special_offer_package_description_missing_or_invalid": (
        "campaign_offer_package_description_missing_or_invalid",
        "Erbjudandet behöver en paketbeskrivning. Skriv, välj eller generera en.",
    ),
    "special_offer_commerce_mapping_stale": (
        "campaign_offer_commerce_stale",
        "Pris, valuta eller kursinnehåll har ändrats. Tryck på Förbered "
        "erbjudande för att synkronisera betalningen.",
    ),
    "special_offer_not_sellable": (
        "campaign_offer_not_sellable",
        "Erbjudandet är inte satt som säljbart. Tryck Förbered erbjudande.",
    ),
}


def evaluate_checkout_readiness(
    readiness: Mapping[str, Any] | None,
) -> tuple[str, str] | None:
    """Translate the canonical campaign readiness result into Swedish UX.

    Slot 0159 owns both the authorizing boolean and blocker order.  Campaign
    code deliberately ignores checkout-only composite currentness and all
    generation-context advisories.
    """
    if readiness is None:
        return CAMPAIGN_READINESS_RECOVERY["special_offer_lifecycle_ineligible"]
    if bool(readiness.get("campaign_ready")):
        return None
    blockers = tuple(
        str(code) for code in (readiness.get("campaign_blocker_codes") or ())
    )
    for blocker in blockers:
        recovery = CAMPAIGN_READINESS_RECOVERY.get(
            _campaign_recovery_blocker(blocker)
        )
        if recovery is not None:
            return recovery
    return (
        "campaign_offer_readiness_unavailable",
        "Erbjudandet kan inte användas för kampanjen just nu.",
    )


def _campaign_recovery_blocker(blocker: str) -> str:
    if blocker.startswith("special_offer_image_"):
        return "special_offer_image_missing_or_invalid"
    if blocker.startswith("special_offer_package_description_"):
        return "special_offer_package_description_missing_or_invalid"
    return blocker


async def require_checkout_ready_offer(
    conn: Any,
    *,
    special_offer_id: str,
) -> None:
    """Raise CampaignDomainError with the failing condition's code."""
    readiness = await special_offers_repo.get_special_offer_readiness(
        conn,
        special_offer_id=special_offer_id,
    )
    failure = evaluate_checkout_readiness(readiness)
    if failure is not None:
        raise CampaignDomainError(failure[0], status_code=409)


async def require_campaign_eligible_offer(
    conn: Any, *, special_offer_id: str
) -> None:
    await require_checkout_ready_offer(conn, special_offer_id=special_offer_id)
    public = (
        await special_offer_public_openability_service.evaluate_public_openability(
            conn, special_offer_id=special_offer_id, for_update=True
        )
    )
    if not public.openable:
        logger.info(
            "teacher offer campaign eligibility blocked by public destination",
            extra={"reason_code": public.reason_code},
        )
        raise CampaignDomainError(
            special_offer_public_openability_service.PUBLIC_DESTINATION_BLOCKER,
            status_code=409,
        )


async def _load_owned_offer(conn: Any, *, special_offer_id: str, teacher_id: str):
    row = await special_offers_repo.get_special_offer_for_update(
        conn,
        special_offer_id,
    )
    if row is None:
        raise CampaignDomainError("special_offer_not_found", status_code=404)
    # Exclude platform offers from the teacher's view.
    if str(row.get("offer_class") or "").strip() != "teacher_authored":
        raise CampaignDomainError("special_offer_not_found", status_code=404)
    if str(row.get("teacher_id") or "").strip() != teacher_id:
        raise CampaignDomainError("special_offer_not_owned", status_code=403)
    if str(row.get("lifecycle_status") or "").strip().lower() == "archived":
        raise CampaignDomainError("special_offer_archived", status_code=409)
    return row


def summarize_audience(
    rows: list[dict[str, Any]],
) -> tuple[AudienceSummary, list[dict[str, Any]]]:
    """Resolve each member's eligibility and return both audience counts."""
    recipients: list[dict[str, Any]] = []
    suppressed = 0
    without_email = 0
    for row in rows:
        user_id = str(row["user_id"])
        if bool(row.get("suppressed")):
            suppressed += 1
            recipients.append(
                {
                    "user_id": user_id,
                    "outcome": "suppressed_ownership",
                    "outcome_reason": str(row.get("suppression_reason") or ""),
                }
            )
            continue
        if not str(row.get("email") or "").strip():
            without_email += 1
            recipients.append(
                {
                    "user_id": user_id,
                    "outcome": "no_email",
                    "outcome_reason": "subject_without_email_address",
                }
            )
            continue
        recipients.append(
            {
                "user_id": user_id,
                "outcome": "queued",
                "outcome_reason": None,
            }
        )
    reachable = sum(1 for item in recipients if item["outcome"] == "queued")
    return (
        AudienceSummary(
            total=len(rows),
            suppressed_ownership=suppressed,
            reachable=reachable,
            without_email=without_email,
        ),
        recipients,
    )


async def _resolve_and_store_audience(
    conn: Any,
    *,
    campaign_id: str,
    teacher_id: str,
    special_offer_id: str,
    audience_kind: str,
) -> AudienceSummary:
    rows = await campaign_repo.resolve_audience(
        conn,
        audience_kind=audience_kind,
        teacher_id=teacher_id,
        special_offer_id=special_offer_id,
    )
    summary, recipients = summarize_audience(rows)
    await campaign_repo.replace_recipients(
        conn,
        campaign_id=campaign_id,
        recipients=recipients,
    )
    await campaign_repo.update_audience_counts(
        conn,
        campaign_id=campaign_id,
        audience_total=summary.total,
        audience_suppressed_ownership=summary.suppressed_ownership,
        audience_reachable=summary.reachable,
    )
    return summary


async def create_campaign(
    *,
    teacher_id: str,
    special_offer_id: str,
    starts_at: datetime,
    ends_at: datetime,
    audience_kind: str | None,
    letter: Mapping[str, Any] | None,
    content_source_kind: str = "legacy_campaign",
    now: datetime | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Create the campaign and resolve its audience in the same transaction."""
    current_time = now or datetime.now(timezone.utc)
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )
    normalized_offer_id = _normalize_uuid(
        special_offer_id,
        code="campaign_invalid_special_offer_id",
    )
    normalized_kind = str(audience_kind or DEFAULT_AUDIENCE_KIND).strip()
    if normalized_kind not in campaign_repo.AUDIENCE_KINDS:
        raise CampaignDomainError("campaign_audience_kind_unsupported")
    normalized_source = str(content_source_kind or "legacy_campaign").strip()
    if normalized_source not in {"legacy_campaign", "occurrence"}:
        raise CampaignDomainError("campaign_content_source_invalid")
    if normalized_source == "legacy_campaign":
        if letter is None:
            raise CampaignDomainError("campaign_letter_required")
        normalized_letter: dict[str, str] | None = _normalize_letter(letter)
    else:
        if letter is not None:
            raise CampaignDomainError("campaign_occurrence_letter_must_be_omitted")
        normalized_letter = None
    window_start, window_end = _normalize_window(
        starts_at,
        ends_at,
        now=current_time,
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        await _load_owned_offer(
            active_conn,
            special_offer_id=normalized_offer_id,
            teacher_id=normalized_teacher_id,
        )
        await require_campaign_eligible_offer(
            active_conn,
            special_offer_id=normalized_offer_id,
        )
        existing = await campaign_repo.find_live_campaign_for_offer(
            active_conn,
            special_offer_id=normalized_offer_id,
        )
        if existing is not None:
            raise CampaignDomainError("campaign_already_live", status_code=409)
        campaign = await campaign_repo.insert_campaign(
            active_conn,
            teacher_id=normalized_teacher_id,
            special_offer_id=normalized_offer_id,
            starts_at=window_start,
            ends_at=window_end,
            audience_kind=normalized_kind,
            letter=normalized_letter,
            content_source_kind=normalized_source,
        )
        campaign_id = str(campaign["id"])
        summary = await _resolve_and_store_audience(
            active_conn,
            campaign_id=campaign_id,
            teacher_id=normalized_teacher_id,
            special_offer_id=normalized_offer_id,
            audience_kind=normalized_kind,
        )
        campaign.update(
            {
                "audience_total": summary.total,
                "audience_suppressed_ownership": summary.suppressed_ownership,
                "audience_reachable": summary.reachable,
                "audience_without_email": summary.without_email,
            }
        )
        return campaign

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def update_campaign(
    *,
    campaign_id: str,
    teacher_id: str,
    starts_at: datetime,
    ends_at: datetime,
    audience_kind: str | None,
    letter: Mapping[str, Any] | None,
    now: datetime | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(timezone.utc)
    normalized_campaign_id = _normalize_uuid(
        campaign_id,
        code="campaign_invalid_campaign_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )
    window_start, window_end = _normalize_window(
        starts_at,
        ends_at,
        now=current_time,
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn,
            normalized_campaign_id,
            for_update=True,
        )
        if campaign is None:
            raise CampaignDomainError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher_id:
            raise CampaignDomainError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignDomainError("campaign_not_draft", status_code=409)
        source_kind = str(campaign.get("content_source_kind") or "legacy_campaign")
        if source_kind == "legacy_campaign":
            if letter is None:
                raise CampaignDomainError("campaign_letter_required")
            normalized_letter: dict[str, str] | None = _normalize_letter(letter)
        elif source_kind == "occurrence":
            if letter is not None:
                raise CampaignDomainError("campaign_occurrence_letter_must_be_omitted")
            normalized_letter = None
        else:
            raise CampaignDomainError(
                "campaign_content_source_invalid", status_code=409
            )

        normalized_kind = str(audience_kind or campaign["audience_kind"]).strip()
        if normalized_kind not in campaign_repo.AUDIENCE_KINDS:
            raise CampaignDomainError("campaign_audience_kind_unsupported")

        special_offer_id = str(campaign["special_offer_id"])
        await _load_owned_offer(
            active_conn,
            special_offer_id=special_offer_id,
            teacher_id=normalized_teacher_id,
        )

        updated = await campaign_repo.update_campaign_draft(
            active_conn,
            campaign_id=normalized_campaign_id,
            starts_at=window_start,
            ends_at=window_end,
            audience_kind=normalized_kind,
            letter=normalized_letter,
        )
        if updated is None:
            # The row left draft state between the read and write.
            raise CampaignDomainError("campaign_not_draft", status_code=409)

        summary = await _resolve_and_store_audience(
            active_conn,
            campaign_id=normalized_campaign_id,
            teacher_id=normalized_teacher_id,
            special_offer_id=special_offer_id,
            audience_kind=normalized_kind,
        )
        updated.update(
            {
                "audience_total": summary.total,
                "audience_suppressed_ownership": summary.suppressed_ownership,
                "audience_reachable": summary.reachable,
                "audience_without_email": summary.without_email,
            }
        )
        return updated

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def refresh_audience(
    *,
    campaign_id: str,
    teacher_id: str,
    audience_kind: str | None = None,
    conn: Any | None = None,
) -> AudienceSummary:
    """Recompute the draft audience, optionally replacing its selection."""
    normalized_campaign_id = _normalize_uuid(
        campaign_id,
        code="campaign_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )

    async def _execute(active_conn: Any) -> AudienceSummary:
        campaign = await campaign_repo.get_campaign(
            active_conn,
            normalized_campaign_id,
            for_update=True,
        )
        if campaign is None:
            raise CampaignDomainError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher_id:
            raise CampaignDomainError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignDomainError("campaign_not_draft", status_code=409)
        next_kind = str(audience_kind or campaign["audience_kind"]).strip()
        if next_kind not in campaign_repo.AUDIENCE_KINDS:
            raise CampaignDomainError("campaign_audience_kind_unsupported")
        if next_kind != str(campaign["audience_kind"]):
            async with active_conn.cursor() as cur:
                await cur.execute(
                    "update app.teacher_offer_campaigns set audience_kind = %s "
                    "where id = %s::uuid",
                    (next_kind, normalized_campaign_id),
                )
        return await _resolve_and_store_audience(
            active_conn,
            campaign_id=normalized_campaign_id,
            teacher_id=normalized_teacher_id,
            special_offer_id=str(campaign["special_offer_id"]),
            audience_kind=next_kind,
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


def _dedup_key(*, campaign_id: str, user_id: str) -> str:
    return f"teacher_offer_campaign:{campaign_id}:{user_id}"


async def dispatch_campaign(
    *,
    campaign_id: str,
    teacher_id: str,
    now: datetime | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(timezone.utc)
    normalized_campaign_id = _normalize_uuid(
        campaign_id,
        code="campaign_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn,
            normalized_campaign_id,
            for_update=True,
        )
        if campaign is None:
            raise CampaignDomainError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher_id:
            raise CampaignDomainError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignDomainError("campaign_not_draft", status_code=409)
        if str(campaign.get("content_source_kind")) == "occurrence":
            raise CampaignDomainError(
                "campaign_start_evidence_required", status_code=428
            )
        if campaign["ends_at"] <= current_time:
            raise CampaignDomainError(
                "campaign_window_already_elapsed", status_code=409
            )
        # Recheck that the offer remains active and belongs to the teacher.
        await _load_owned_offer(
            active_conn,
            special_offer_id=str(campaign["special_offer_id"]),
            teacher_id=normalized_teacher_id,
        )
        await require_campaign_eligible_offer(
            active_conn,
            special_offer_id=str(campaign["special_offer_id"]),
        )
        offer_image_changed_at = await campaign_repo.read_offer_letter_image_changed_at(
            active_conn,
            special_offer_id=str(campaign["special_offer_id"]),
        )
        snapshot = await education.draft_snapshot(active_conn, str(campaign["special_offer_id"]))
        issues = education.draft_issues(campaign, snapshot)
        if issues:
            raise education.CampaignCopyConflict(issues)
        if not legacy_preview_is_current(
            campaign, offer_image_changed_at=offer_image_changed_at
        ):
            raise CampaignDomainError(
                content_service.PREVIEW_REQUIRED_CODE,
                status_code=409,
                message=content_service.PREVIEW_REQUIRED_MESSAGE_SV,
            )

        recipients = await campaign_repo.list_queued_recipients(
            active_conn,
            campaign_id=normalized_campaign_id,
        )
        queued = 0
        consent_suppressed = 0
        for recipient in recipients:
            user_id = str(recipient["user_id"])
            result = await notification_service.create_notification(
                user_id,
                CAMPAIGN_NOTIFICATION_TYPE,
                {"campaign_id": normalized_campaign_id},
                _dedup_key(
                    campaign_id=normalized_campaign_id,
                    user_id=user_id,
                ),
                conn=active_conn,
            )
            if result.delivery_count == 0:
                consent_suppressed += 1
                await campaign_repo.mark_recipient_outcome(
                    active_conn,
                    campaign_id=normalized_campaign_id,
                    user_id=user_id,
                    outcome="suppressed_consent",
                    outcome_reason="member_opted_out_of_type",
                )
                continue
            queued += 1
            await campaign_repo.attach_notification(
                active_conn,
                campaign_id=normalized_campaign_id,
                user_id=user_id,
                notification_id=str(result.notification["id"]),
            )

        await campaign_repo.update_audience_counts(
            active_conn,
            campaign_id=normalized_campaign_id,
            audience_total=int(campaign["audience_total"]),
            audience_suppressed_ownership=int(
                campaign["audience_suppressed_ownership"]
            ),
            audience_reachable=queued,
        )
        moved = await campaign_repo.set_lifecycle_status(
            active_conn,
            campaign_id=normalized_campaign_id,
            next_status="sent",
            expected_current=("draft",),
            stamp_column="dispatched_at",
        )
        if not moved:
            raise CampaignDomainError("campaign_not_draft", status_code=409)

        logger.info(
            "teacher_offer_campaign_dispatched",
            extra={
                "teacher_offer_campaign": {
                    "event_type": "campaign_dispatched",
                    "campaign_id": normalized_campaign_id,
                    "queued": queued,
                    "suppressed_consent": consent_suppressed,
                    "suppressed_ownership": int(
                        campaign["audience_suppressed_ownership"]
                    ),
                }
            },
        )
        return {
            "campaign_id": normalized_campaign_id,
            "queued": queued,
            "suppressed_consent": consent_suppressed,
            "suppressed_ownership": int(campaign["audience_suppressed_ownership"]),
            "audience_total": int(campaign["audience_total"]),
        }

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def send_campaign_preview(
    *,
    campaign_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign_id = _normalize_uuid(
        campaign_id,
        code="campaign_invalid_campaign_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn,
            normalized_campaign_id,
            for_update=True,
        )
        if campaign is None:
            raise CampaignDomainError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher_id:
            raise CampaignDomainError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignDomainError("campaign_not_draft", status_code=409)

        from . import teacher_offer_campaign_email_service as campaign_email

        async with active_conn.cursor(row_factory=dict_row) as cur:
            try:
                sent_to = await campaign_email.send_preview_to_teacher(
                    cur,
                    campaign_id=normalized_campaign_id,
                    teacher_id=normalized_teacher_id,
                )
            except campaign_email.PublicDestinationUnavailable as exc:
                raise CampaignDomainError(str(exc), status_code=409) from exc
            except education.CampaignCopyConflict:
                raise
            except ValueError as exc:
                raise CampaignDomainError(
                    "campaign_preview_unavailable",
                    status_code=409,
                ) from exc
            except email_service.EmailRecipientOptedOut as exc:
                raise CampaignDomainError(exc.code, status_code=409) from exc
            except email_service.EmailServiceError as exc:
                raise CampaignDomainError(
                    "campaign_preview_send_failed",
                    status_code=502,
                ) from exc

        # The required send has returned successfully. Only now may durable
        # preview evidence move. The row lock held above keeps discard and
        # preview ordered without turning preview into member delivery.
        updated = await campaign_repo.record_preview_sent(
            active_conn,
            campaign_id=normalized_campaign_id,
        )
        if updated is None:
            raise CampaignDomainError(
                "campaign_preview_state_conflict",
                status_code=409,
            )
        logger.info(
            "teacher_offer_campaign_preview_sent",
            extra={
                "teacher_offer_campaign": {
                    "event_type": "campaign_preview_sent",
                    "campaign_id": normalized_campaign_id,
                    "teacher_id": normalized_teacher_id,
                }
            },
        )
        return {"sent_to": sent_to, "campaign": updated}

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def discard_campaign_draft(
    *,
    campaign_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Retain and cancel an owned draft only when member delivery is zero."""
    normalized_campaign_id = _normalize_uuid(
        campaign_id,
        code="campaign_invalid_campaign_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn,
            normalized_campaign_id,
            for_update=True,
        )
        if campaign is None:
            raise CampaignDomainError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher_id:
            raise CampaignDomainError("campaign_not_owned", status_code=403)
        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignDomainError(
                "campaign_discard_not_draft",
                status_code=409,
            )

        delivery_guard = await campaign_repo.read_member_delivery_guard(
            active_conn,
            campaign_id=normalized_campaign_id,
        )
        if delivery_guard["has_member_delivery"]:
            raise CampaignDomainError(
                "campaign_discard_member_delivery_recorded",
                status_code=409,
            )
        if delivery_guard["has_inconsistent_attachment"]:
            raise CampaignDomainError(
                "campaign_discard_eligibility_unavailable",
                status_code=409,
            )

        discarded = await campaign_repo.discard_draft(
            active_conn,
            campaign_id=normalized_campaign_id,
            teacher_id=normalized_teacher_id,
            reason=TEACHER_DISCARD_REASON,
        )
        if discarded is None:
            raise CampaignDomainError(
                "campaign_discard_conflict",
                status_code=409,
            )

        logger.info(
            "teacher_offer_campaign_draft_discarded",
            extra={
                "teacher_offer_campaign": {
                    "event_type": "campaign_draft_discarded",
                    "campaign_id": normalized_campaign_id,
                    "actor_subject_id": normalized_teacher_id,
                    "reason_code": TEACHER_DISCARD_REASON,
                }
            },
        )
        return discarded

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def list_campaigns(
    *,
    teacher_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="campaign_invalid_teacher_id",
    )

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        return await campaign_repo.list_campaigns_for_teacher(
            active_conn,
            teacher_id=normalized_teacher_id,
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def read_offer_letter_image_times(
    special_offer_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> dict[str, datetime]:
    """Fetch the latest image timestamp for each offer to determine preview freshness."""

    async def _execute(active_conn: Any) -> dict[str, datetime]:
        return await campaign_repo.read_offer_letter_image_times(
            active_conn, special_offer_ids=special_offer_ids
        )

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


__all__ = [
    "AudienceSummary",
    "CAMPAIGN_NOTIFICATION_TYPE",
    "CampaignDomainError",
    "DEFAULT_AUDIENCE_KIND",
    "MAX_CAMPAIGN_DURATION",
    "MIN_CAMPAIGN_DURATION",
    "create_campaign",
    "discard_campaign_draft",
    "dispatch_campaign",
    "legacy_preview_is_current",
    "list_campaigns",
    "read_offer_letter_image_times",
    "refresh_audience",
    "summarize_audience",
]
