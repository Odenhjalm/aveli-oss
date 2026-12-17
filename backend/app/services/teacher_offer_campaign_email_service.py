
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Mapping

from ..config import settings
from . import email_service, storage_service, special_offer_public_openability_service
from . import email_opt_out, intro_email_unsubscribe, special_offer_price_comparison_service
from . import teacher_offer_campaign_letter_image_service as letter_images
from .email_renderer import render_teacher_offer_campaign_email
from .intro_offer_email_service import build_offer_url
from .notification_service import email_channel_consented
from .text_catalog_service import resolve_teacher_offer_campaign_email_text

logger = logging.getLogger(__name__)

TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE = "teacher_offer_campaign"


def address_has_known_delivery_blocker(address: str) -> bool:
    """Reject verified provider-invalid shapes, without guessing a new address.

This is a conservative local check, not a promise of mailbox deliverability.
"""
    value = address.strip()
    if value.count("@") != 1 or any(c.isspace() for c in value):
        return True
    local, domain = value.rsplit("@", 1)
    domain = domain.lower()
    return (not local or not domain or "." not in domain
            or len(domain.rsplit(".", 1)[-1]) < 2
            or domain in {"example.com", "example.net", "example.org"})


class PublicDestinationUnavailable(ValueError):
    def __init__(self, reason_code: str | None) -> None:
        self.reason_code = reason_code
        super().__init__(
            special_offer_public_openability_service.PUBLIC_DESTINATION_BLOCKER
        )


async def _require_public_destination(cur: Any, special_offer_id: str) -> None:
    connection = getattr(cur, "connection", None) or cur
    result = await special_offer_public_openability_service.evaluate_public_openability(
        connection, special_offer_id=special_offer_id, for_update=True
    )
    if not result.openable:
        logger.info(
            "teacher offer campaign public destination preflight blocked",
            extra={"reason_code": result.reason_code},
        )
        raise PublicDestinationUnavailable(result.reason_code)


async def _load_campaign_row(cur: Any, campaign_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select c.id::text as campaign_id,
               c.teacher_id::text as teacher_id,
               c.special_offer_id::text as special_offer_id,
               c.starts_at,
               c.ends_at,
               c.lifecycle_status,
               c.audience_kind,
               c.content_source_kind,
               c.preview_sent_at,
               c.content_updated_at,
               c.preview_composition_version,
               c.letter_subject,
               c.letter_title,
               c.letter_heading,
               c.letter_body,
               c.letter_paragraph_secondary,
               c.letter_cta_label,
               o.lifecycle_status as offer_lifecycle_status,
               o.offer_class as offer_class,
               o.teacher_id::text as offer_teacher_id,
               -- Read current purchase eligibility at send time from the readiness view.
               r.checkout_ready,
               r.campaign_ready,
               r.campaign_blocker_codes,
               r.lifecycle_status as readiness_lifecycle_status,
               r.state_hash,
               r.prepared_state_hash,
               r.prepared_at,
               r.stripe_product_id,
               r.active_stripe_price_id,
               r.sellable,
               r.image_current,
               r.usable_selected_key_art,
               r.usable_image_source_kind,
               r.image_failure_reason,
               r.usable_package_description,
               r.package_description_source_kind,
               r.package_failure_reason,
               r.commerce_mapping_current,
               r.product_title_ready,
               r.product_description_ready,
               -- Resolve the public path of the composite image.


               -- Use the composite as the crop source for educational packages.

               -- Require an up-to-date render with ready media and a nonempty path.
               composite_media.playback_object_path
                 as composite_playback_object_path,
               -- Key crops by asset and state, and check compositor version and dimensions.
               composite_output.media_asset_id::text as composite_media_asset_id,
               composite_output.state_hash as composite_state_hash,
               composite_output.compositor_version as composite_compositor_version,
               composite_output.output_width as composite_output_width,
               composite_output.output_height as composite_output_height,
               -- Use the original artwork when the composite or crop cannot be trusted.
               r.usable_image_playback_object_path as key_art_playback_object_path,
               o.product_title as offer_product_title,
               o.price_currency,
               o.price_amount_cents,
               o.terms_version,
               o.education_duration_months,
               o.included_membership_months,
               r.commerce_terms_hash,
               teacher_profile.display_name as teacher_display_name
          from app.teacher_offer_campaigns as c
          join app.special_offers as o
            on o.id = c.special_offer_id
          left join app.special_offer_prepare_readiness_surface as r
            on r.special_offer_id = c.special_offer_id
          -- Resolve the composite storage location using the same tables as the readiness view.
          left join app.special_offer_composite_image_outputs as composite_output
            on composite_output.special_offer_id = c.special_offer_id
          left join app.media_assets as composite_media
            on composite_media.id = composite_output.media_asset_id
          left join app.profiles as teacher_profile
            on teacher_profile.user_id = c.teacher_id
         where c.id = %s::uuid
         limit 1
        """,
        (campaign_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _load_recipient_email(cur: Any, user_id: str) -> str | None:
    await cur.execute(
        """
        select u.email as email
          from app.auth_subjects as a
          join auth.users as u
            on u.id = a.user_id
         where a.user_id = %s::uuid
           and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
         limit 1
        """,
        (user_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return str(dict(row).get("email") or "").strip() or None


async def _load_recipient_display_name(cur: Any, user_id: str) -> str | None:
    await cur.execute(
        """
        select p.display_name
          from app.profiles as p
         where p.user_id = %s::uuid
         limit 1
        """,
        (user_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return str(dict(row).get("display_name") or "").strip() or None


def _recipient_greeting(display_name: str | None) -> str:
    return resolve_teacher_offer_campaign_email_text(
        text_id="teacher_offer_campaign_email.recipient_greeting",
        message_args={"namn": str(display_name or "")},
    )


def _readiness_view(row: Mapping[str, Any]) -> dict[str, Any] | None:
    if row.get("readiness_lifecycle_status") is None:
        return None
    return {
        "checkout_ready": row.get("checkout_ready"),
        "campaign_ready": row.get("campaign_ready"),
        "campaign_blocker_codes": row.get("campaign_blocker_codes"),
        "lifecycle_status": row.get("readiness_lifecycle_status"),
        "state_hash": row.get("state_hash"),
        "prepared_state_hash": row.get("prepared_state_hash"),
        "prepared_at": row.get("prepared_at"),
        "stripe_product_id": row.get("stripe_product_id"),
        "active_stripe_price_id": row.get("active_stripe_price_id"),
        "sellable": row.get("sellable"),
        "image_current": row.get("image_current"),
        "usable_selected_key_art": row.get("usable_selected_key_art"),
        "usable_image_source_kind": row.get("usable_image_source_kind"),
        "image_failure_reason": row.get("image_failure_reason"),
        "usable_package_description": row.get("usable_package_description"),
        "package_description_source_kind": row.get("package_description_source_kind"),
        "package_failure_reason": row.get("package_failure_reason"),
        "commerce_mapping_current": row.get("commerce_mapping_current"),
        "product_title_ready": row.get("product_title_ready"),
        "product_description_ready": row.get("product_description_ready"),
    }


def _public_url(playback_path: str) -> str | None:
    """Resolve the public-media URL for a playback copy, or return None."""
    try:
        resolved = storage_service.get_storage_service(
            settings.media_public_bucket
        ).public_url(playback_path)
    except storage_service.StorageServiceError:
        # Keep the text and call to action available when image storage is unconfigured.
        logger.warning(
            "Campaign hero image unavailable: storage not configured",
        )
        return None
    return str(resolved or "").strip() or None


def _offer_has_no_terms(row: Mapping[str, Any]) -> bool:
    """Check that the row explicitly declares a null terms_version."""
    return "terms_version" in row and row["terms_version"] is None


LetterImageKind = Literal["composite", "composite_top", "key_art"]


def letter_image_kind(row: Mapping[str, Any]) -> LetterImageKind:
    if not bool(row.get("image_current")):
        return "key_art"
    if _offer_has_no_terms(row):
        return "composite"
    if row.get("terms_version") == "education_package_v3" and letter_images.crop_spec_for(row) is not None:
        return "composite_top"
    return "key_art"


def letter_carries_composite(row: Mapping[str, Any]) -> bool:
    return letter_image_kind(row) == "composite"


def letter_hero_facts_lines(row: Mapping[str, Any]) -> tuple[str, ...] | None:
    """Return the package summary lines beneath the cropped image if applicable."""
    breakdown = row.get("price_breakdown")
    if not isinstance(breakdown, Mapping) or not breakdown:
        return None
    first = str(row.get("education_text") or breakdown.get("headline") or "").strip()
    second = str(breakdown.get("saving") or "").strip()
    lines = tuple(line for line in (first, second) if line)
    return lines or None


def letter_image_url(row: Mapping[str, Any]) -> str | None:
    kind = letter_image_kind(row)
    if kind == "composite":
        composite_path = str(row.get("composite_playback_object_path") or "").strip()
        if composite_path:
            return _public_url(composite_path)
    elif kind == "composite_top":
        try:
            if letter_hero_facts_lines(row):
                crop_url = letter_images.verified_crop_url(letter_images.crop_spec_for(row))
                if crop_url:
                    return crop_url
        except Exception:
            logger.warning("Campaign letter crop lookup failed")

    playback_path = str(row.get("key_art_playback_object_path") or "").strip()
    if not bool(row.get("usable_selected_key_art")) or not playback_path:
        return None
    if _offer_has_no_terms(row):
        # Only an offer without terms would have included the composite image.
        logger.info(
            "campaign hero falls back to raw key art: composite not current",
        )
    return _public_url(playback_path)


@dataclass(frozen=True)
class LetterHero:
    """Choose the email image and summary together using the crop size."""

    url: str | None
    facts_lines: tuple[str, ...] | None = None
    size: tuple[int, int] | None = None


async def prepare_letter_hero(
    row: Mapping[str, Any], *, budget_seconds: float = letter_images.SEND_BUDGET_SECONDS
) -> LetterHero:
    try:
        if letter_image_kind(row) == "composite_top" and letter_hero_facts_lines(row):
            await letter_images.ensure_letter_crop(
                letter_images.crop_spec_for(row), budget_seconds=budget_seconds
            )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.warning("Campaign letter crop preparation failed")
    url = letter_image_url(row)
    crop_url: str | None = None
    crop_size: tuple[int, int] | None = None
    try:
        spec = letter_images.crop_spec_for(row)
        if spec is not None:
            crop_url = letter_images.verified_crop_url(spec)
            crop_size = (spec.width, spec.crop_top)
    except Exception:
        crop_url = None
    lines = letter_hero_facts_lines(row) if url is not None and url == crop_url else None
    return LetterHero(url=url, facts_lines=lines, size=crop_size if lines else None)


PREVIEW_SUBJECT_PREFIX = "[Prov] "


@dataclass(frozen=True)
class PreparedCampaignEmail:
    to_email: str
    subject: str
    text_body: str
    html_body: str
    headers: Mapping[str, str] | None = None


async def _current_commercial_letter(cur: Any, row: Mapping[str, Any], *, require_preview: bool = False) -> tuple[dict[str, Any], str]:
    if row.get("terms_version") == "education_package_v3":
        from . import education_package_campaign_service as education
        snapshot = await education.current_snapshot(cur, row)
        if require_preview:
            await education.require_current_preview(cur, row, snapshot)
        current, comparison = education.render_fields(
            row, snapshot, authored=row.get("lifecycle_status") == "draft"
        )
        return current, special_offer_price_comparison_service.email_price_text(comparison)
    price_facts = await special_offer_price_comparison_service.read_offer_price_facts(
        cur, str(row["special_offer_id"])
    )
    current = dict(row)
    current.update(
        special_offer_price_comparison_service.campaign_fields_with_current_prices(
            row, claim_facts=price_facts
        )
    )
    return current, special_offer_price_comparison_service.email_price_text(price_facts)


async def send_preview_to_teacher(
    cur: Any,
    *,
    campaign_id: str,
    teacher_id: str,
) -> str:
    row = await _load_campaign_row(cur, campaign_id)
    if row is None:
        raise ValueError("campaign no longer exists")
    if str(row["teacher_id"]) != str(teacher_id):
        raise ValueError("campaign does not belong to this teacher")

    await _require_public_destination(cur, str(row["special_offer_id"]))

    teacher_email = await _load_recipient_email(cur, str(teacher_id))
    if not teacher_email:
        raise ValueError("teacher has no email address")

    teacher_name = str(row.get("teacher_display_name") or "").strip()
    if not teacher_name:
        raise ValueError("campaign teacher has no display name")

    footer_note = resolve_teacher_offer_campaign_email_text(
        text_id="teacher_offer_campaign_email.footer_note",
        message_args={"lärare": teacher_name},
    )
    footer_signature = resolve_teacher_offer_campaign_email_text(
        text_id="teacher_offer_campaign_email.footer_signature",
        message_args={},
    )
    row, price_text = await _current_commercial_letter(cur, row)
    # Show the same image and summary in test messages as in member emails.
    hero = await prepare_letter_hero(row)
    rendered = render_teacher_offer_campaign_email(
        subject=str(row["letter_subject"]),
        price_text=price_text,
        education_text=row.get("education_text"),
        price_breakdown=row.get("price_breakdown"),
        recipient_greeting=_recipient_greeting(teacher_name),
        heading=str(row["letter_heading"]),
        body=str(row["letter_body"]),
        paragraph_secondary=str(row["letter_paragraph_secondary"]),
        cta_label=str(row["letter_cta_label"]),
        footer_note=footer_note,
        footer_signature=footer_signature,
        offer_url=build_offer_url(str(row["special_offer_id"])),
        logo_url=email_service.resolve_email_logo_url(),
        hero_image_url=hero.url,
        hero_facts_lines=hero.facts_lines,
        hero_image_size=hero.size,
        hero_image_alt=str(row.get("offer_product_title") or "").strip() or None,
    )

    await email_service.send_email(
        conn=getattr(cur, "connection", None),
        to_email=teacher_email,
        subject=f"{PREVIEW_SUBJECT_PREFIX}{rendered.subject}",
        text_body=rendered.text_body,
        html_body=rendered.html_body,
        required=True,
    )
    logger.info(
        "teacher_offer_campaign_preview_sent",
        extra={
            "teacher_offer_campaign": {
                "event_type": "campaign_preview_sent",
                "campaign_id": str(campaign_id),
                "recipients": 1,
                "ledger_rows_written": 0,
            }
        },
    )
    return teacher_email


async def _load_occurrence_preview_row(
    cur: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
) -> dict[str, Any] | None:
    row = await _load_campaign_row(cur, campaign_id)
    if row is None or str(row.get("content_source_kind")) != "occurrence":
        return None
    await cur.execute(
        """
        select cc.occurrence_id::text as occurrence_id,
               cc.letter_subject,
               cc.letter_heading,
               cc.letter_body,
               cc.letter_paragraph_secondary,
               cc.letter_cta_label,
               cc.content_revision,
               cc.content_hash
          from app.teacher_offer_campaign_occurrences as o
          join app.teacher_offer_campaign_occurrence_contents as cc
            on cc.occurrence_id = o.id
           and cc.campaign_id = o.campaign_id
         where o.campaign_id = %s::uuid
           and o.id = %s::uuid
           and o.draft_removed_at is null
         limit 1
        """,
        (campaign_id, occurrence_id),
    )
    content = await cur.fetchone()
    if content is None:
        return None
    merged = dict(row)
    merged.update(dict(content))
    return merged


async def _load_occurrence_delivery_row(
    cur: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    notification_id: str,
    user_id: str,
) -> dict[str, Any] | None:
    """Load the frozen letter only through its occurrence-recipient fact."""
    await cur.execute(
        """
        select occurrence.id::text as occurrence_id,
               occurrence.due_at as occurrence_due_at,
               occurrence.send_until_at as occurrence_send_until_at,
               occurrence.lifecycle_status as occurrence_lifecycle_status,
               recipient.supplement_recipient_id is not null as supplement_origin,
               content.letter_subject,
               content.letter_heading,
               content.letter_body,
               content.letter_paragraph_secondary,
               content.letter_cta_label,
               content.content_revision,
               content.content_hash
          from app.teacher_offer_campaign_occurrences as occurrence
          join app.teacher_offer_campaign_occurrence_contents as content
            on content.campaign_id = occurrence.campaign_id
           and content.occurrence_id = occurrence.id
          join app.teacher_offer_campaign_occurrence_recipients as recipient
            on recipient.campaign_id = occurrence.campaign_id
           and recipient.occurrence_id = occurrence.id
         where occurrence.campaign_id = %s::uuid
           and occurrence.id = %s::uuid
           and occurrence.draft_removed_at is null
           and recipient.user_id = %s::uuid
           and recipient.notification_id = %s::uuid
           and recipient.eligibility_outcome = 'eligible'
         limit 1
        """,
        (campaign_id, occurrence_id, user_id, notification_id),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def send_occurrence_preview_to_teacher(
    cur: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    teacher_id: str,
) -> str:
    """Send one selected occurrence letter only to its owning teacher."""
    row = await _load_occurrence_preview_row(
        cur,
        campaign_id=campaign_id,
        occurrence_id=occurrence_id,
    )
    if row is None:
        raise ValueError("campaign occurrence preview is unavailable")
    if str(row["teacher_id"]) != str(teacher_id):
        raise ValueError("campaign does not belong to this teacher")
    if str(row["lifecycle_status"]) != "draft":
        raise ValueError("campaign occurrence preview requires draft")
    if int(row.get("content_revision") or 0) <= 0:
        raise ValueError("campaign occurrence letter is incomplete")

    await _require_public_destination(cur, str(row["special_offer_id"]))

    teacher_email = await _load_recipient_email(cur, str(teacher_id))
    if not teacher_email:
        raise ValueError("teacher has no email address")
    teacher_name = str(row.get("teacher_display_name") or "").strip()
    if not teacher_name:
        raise ValueError("campaign teacher has no display name")

    footer_note = resolve_teacher_offer_campaign_email_text(
        text_id="teacher_offer_campaign_email.footer_note",
        message_args={"lärare": teacher_name},
    )
    footer_signature = resolve_teacher_offer_campaign_email_text(
        text_id="teacher_offer_campaign_email.footer_signature",
        message_args={},
    )
    row, price_text = await _current_commercial_letter(cur, row)
    hero = await prepare_letter_hero(row)
    rendered = render_teacher_offer_campaign_email(
        subject=str(row["letter_subject"]),
        price_text=price_text,
        education_text=row.get("education_text"),
        price_breakdown=row.get("price_breakdown"),
        recipient_greeting=_recipient_greeting(teacher_name),
        heading=str(row["letter_heading"]),
        body=str(row["letter_body"]),
        paragraph_secondary=str(row["letter_paragraph_secondary"]),
        cta_label=str(row["letter_cta_label"]),
        footer_note=footer_note,
        footer_signature=footer_signature,
        offer_url=build_offer_url(str(row["special_offer_id"])),
        logo_url=email_service.resolve_email_logo_url(),
        hero_image_url=hero.url,
        hero_facts_lines=hero.facts_lines,
        hero_image_size=hero.size,
        hero_image_alt=str(row.get("offer_product_title") or "").strip() or None,
    )
    await email_service.send_email(
        conn=getattr(cur, "connection", None),
        to_email=teacher_email,
        subject=f"{PREVIEW_SUBJECT_PREFIX}{rendered.subject}",
        text_body=rendered.text_body,
        html_body=rendered.html_body,
        required=True,
    )
    return teacher_email


async def prepare_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None, PreparedCampaignEmail | None]:
    """Check eligibility and compose the message before contacting the provider."""
    from ..repositories import teacher_offer_campaigns as campaign_repo

    send_moment = now or datetime.now(timezone.utc)
    connection = getattr(cur, "connection", None)

    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type != TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE:
        return (
            "failed",
            "no campaign email composition for this notification type",
            None,
        )

    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, Mapping) else {}
    campaign_id = str(payload_dict.get("campaign_id") or "").strip()
    occurrence_id = str(payload_dict.get("occurrence_id") or "").strip()
    notification_id = str(delivery.get("notification_id") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    if not campaign_id or not user_id:
        return "failed", "campaign email payload is missing identity", None

    row = await _load_campaign_row(cur, campaign_id)
    if row is None:
        return "failed", "campaign no longer exists", None

    is_explicit = str(row.get("content_source_kind")) == "occurrence"
    if is_explicit and not occurrence_id:
        return (
            "failed",
            "explicit campaign payload is missing occurrence identity",
            None,
        )
    if occurrence_id and not is_explicit:
        return "failed", "legacy campaign payload must not name an occurrence", None
    if is_explicit:
        if not notification_id:
            return (
                "failed",
                "occurrence delivery is missing notification identity",
                None,
            )
        occurrence_row = await _load_occurrence_delivery_row(
            cur,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            notification_id=notification_id,
            user_id=user_id,
        )
        if occurrence_row is None:
            return (
                "failed",
                "campaign occurrence delivery identity is unavailable",
                None,
            )
        row.update(occurrence_row)

    if str(row["lifecycle_status"]) in {"cancelled", "elapsed"}:
        # Recheck campaign status because messages may have been queued before closure.
        return (
            "failed",
            f"campaign is {row['lifecycle_status']}, nothing is sent",
            None,
        )

    if is_explicit and str(row["lifecycle_status"]) != "sending":
        return "failed", "explicit campaign is not sending", None
    if is_explicit and str(row["occurrence_lifecycle_status"]) != "materialized":
        return "failed", "campaign occurrence is not materialized", None

    window_starts_at = row["occurrence_due_at"] if is_explicit else row["starts_at"]
    window_ends_at = row["occurrence_send_until_at"] if is_explicit else row["ends_at"]
    if send_moment < window_starts_at:
        return "deferred", "campaign window has not opened", None
    if send_moment >= window_ends_at or send_moment >= row["ends_at"]:
        return "failed", "campaign send window has closed, nothing is sent", None

    if is_explicit:
        from ..repositories import teacher_offer_campaign_supplements as supplement_repo

        blocker = await supplement_repo.sequence_blocker(
            cur,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            user_id=user_id,
            now=send_moment,
            notification_id=notification_id,
        )
        if blocker:
            return "failed", blocker, None
        if not row.get("supplement_origin") and not await campaign_repo.current_audience_contains(
            connection if connection is not None else cur,
            audience_kind=str(row["audience_kind"]),
            teacher_id=str(row["teacher_id"]),
            user_id=user_id,
        ):
            return "failed", "recipient no longer belongs to campaign audience", None

    # Check for archival again at send time.
    if str(row["offer_class"] or "").strip() != "teacher_authored":
        return "failed", "campaign offer is not teacher-authored", None
    if str(row["offer_teacher_id"]) != str(row["teacher_id"]):
        return (
            "failed",
            "campaign offer no longer belongs to the campaign teacher",
            None,
        )
    if str(row["offer_lifecycle_status"] or "").strip().lower() != "active":
        return (
            "failed",
            f"campaign offer is {row['offer_lifecycle_status']}, nothing is sent",
            None,
        )

    from .teacher_offer_campaign_service import evaluate_checkout_readiness

    readiness_failure = evaluate_checkout_readiness(_readiness_view(row))
    if readiness_failure is not None:
        return (
            "failed",
            f"{readiness_failure[0]}: {readiness_failure[1]}",
            None,
        )

    try:
        await _require_public_destination(cur, str(row["special_offer_id"]))
    except PublicDestinationUnavailable:
        return (
            "failed",
            special_offer_public_openability_service.PUBLIC_DESTINATION_BLOCKER,
            None,
        )

    # Repeat the same ownership check before delivery.
    suppressed, suppression_reason = await campaign_repo.read_campaign_suppression(
        connection if connection is not None else cur,
        user_id=user_id,
        special_offer_id=str(row["special_offer_id"]),
    )
    if suppressed:
        if is_explicit:
            return "failed", "ownership suppression holds, nothing is sent", None
        await campaign_repo.mark_recipient_outcome(
            connection if connection is not None else cur,
            campaign_id=campaign_id,
            user_id=user_id,
            outcome="suppressed_ownership",
            outcome_reason=suppression_reason or "suppressed_at_send_moment",
        )
        return "failed", "ownership suppression holds, nothing is sent", None

    # Read consent again at send time through email_channel_consented.
    await cur.execute(
        """
        select push_enabled, in_app_enabled, email_enabled
          from app.notification_preferences
         where user_id = %s::uuid
           and type = %s
         limit 1
        """,
        (user_id, TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE),
    )
    preference_row = await cur.fetchone()
    if not email_channel_consented(dict(preference_row) if preference_row else None):
        if is_explicit:
            return (
                "failed",
                "member has opted out of teacher campaign email",
                None,
            )
        await campaign_repo.mark_recipient_outcome(
            connection if connection is not None else cur,
            campaign_id=campaign_id,
            user_id=user_id,
            outcome="suppressed_consent",
            outcome_reason="member_opted_out_at_send_moment",
        )
        return "failed", "member has opted out of teacher campaign email", None

    recipient_email = await _load_recipient_email(cur, user_id)
    if not recipient_email:
        return "failed", "recipient email address is missing", None
    if address_has_known_delivery_blocker(recipient_email):
        return "failed", "recipient_email_address_invalid", None
    if await email_opt_out.is_suppressed(recipient_email, conn=connection):
        return "suppressed", email_service.EMAIL_RECIPIENT_OPTED_OUT, None
    recipient_display_name = await _load_recipient_display_name(cur, user_id)

    teacher_name = str(row.get("teacher_display_name") or "").strip()
    if not teacher_name:
        # Require the teacher's name for a complete unsubscribe footer.
        return "failed", "campaign teacher has no display name", None

    try:
        footer_note = resolve_teacher_offer_campaign_email_text(
            text_id="teacher_offer_campaign_email.footer_note",
            message_args={"lärare": teacher_name},
        )
        footer_signature = resolve_teacher_offer_campaign_email_text(
            text_id="teacher_offer_campaign_email.footer_signature",
            message_args={},
        )
        unsubscribe_url = intro_email_unsubscribe.unsubscribe_url(notification_id)
        row, price_text = await _current_commercial_letter(cur, row, require_preview=True)
        # Access storage only after eligibility checks have passed.
        hero = await prepare_letter_hero(row)
        rendered = render_teacher_offer_campaign_email(
            subject=str(row["letter_subject"]),
            price_text=price_text,
            education_text=row.get("education_text"),
            price_breakdown=row.get("price_breakdown"),
            unsubscribe_url=unsubscribe_url,
            recipient_greeting=_recipient_greeting(recipient_display_name),
            heading=str(row["letter_heading"]),
            body=str(row["letter_body"]),
            paragraph_secondary=str(row["letter_paragraph_secondary"]),
            cta_label=str(row["letter_cta_label"]),
            footer_note=footer_note,
            footer_signature=footer_signature,
            offer_url=build_offer_url(str(row["special_offer_id"])),
            logo_url=email_service.resolve_email_logo_url(),
            hero_image_url=hero.url,
            hero_facts_lines=hero.facts_lines,
            hero_image_size=hero.size,
            hero_image_alt=(str(row.get("offer_product_title") or "").strip() or None),
        )
    except Exception:
        logger.error("Campaign email composition failed")
        return "failed", "campaign_email_composition_failed", None

    return (
        "ready",
        None,
        PreparedCampaignEmail(
            to_email=recipient_email,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            headers=intro_email_unsubscribe.list_unsubscribe_headers(unsubscribe_url),
        ),
    )


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None]:
    """Compatibility executor used by legacy dispatcher paths and tests."""
    status, error, prepared = await prepare_email_for_notification(
        cur,
        delivery,
        now=now,
    )
    if status != "ready" or prepared is None:
        return status, error

    try:
        # Fail explicitly if the required delivery transport is missing.
        await email_service.send_email(
            conn=getattr(cur, "connection", None),
            to_email=prepared.to_email,
            subject=prepared.subject,
            text_body=prepared.text_body,
            html_body=prepared.html_body,
            headers=prepared.headers,
            required=True,
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code

    return "sent", None


__all__ = [
    "PREVIEW_SUBJECT_PREFIX",
    "TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE",
    "LetterHero",
    "PreparedCampaignEmail",
    "letter_image_kind",
    "prepare_letter_hero",
    "send_preview_to_teacher",
    "send_occurrence_preview_to_teacher",
    "prepare_email_for_notification",
    "deliver_email_for_notification",
]
