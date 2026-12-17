
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping

from ..config import settings
from . import email_service, swedish_time, intro_email_unsubscribe
from .email_renderer import render_intro_offer_email
from .family_offer_display_resolution import resolve_displayed_family_offer
from .intro_offer_email_worker import (
    TWO_DAYS_LEFT_OCCASION,
    TWO_DAYS_LEFT_THRESHOLD,
    WINDOW_OPENED_OCCASION,
)
from .notification_contracts import INTRO_OFFER_EMAIL_OCCASIONS
from .notification_service import email_channel_consented
from .text_catalog_service import resolve_intro_offer_email_text

logger = logging.getLogger(__name__)

INTRO_OFFER_EMAIL_NOTIFICATION_TYPE = "intro_offer_email"

_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"


def build_offer_url(special_offer_id: str) -> str:
    """`{base}/#/offers/{id}` — the hash-routed offer page (`route_paths.dart`
    `specialOffer`). The id is the one the shared display rule resolved at the
    send moment — the same resolution the letter's title, courses and price
    come from, so the whole letter is one coherent snapshot."""
    from urllib.parse import quote

    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    encoded = quote(str(special_offer_id).strip(), safe="")
    return f"{base}/#/offers/{encoded}"


def education_price_lines(snapshot: Mapping[str, Any]) -> tuple[str, str]:
    from . import education_package_campaign_service as education
    from .education_package_copy_service import copy_facts
    from .special_offer_price_comparison_service import email_price_text, offer_price_facts

    facts = offer_price_facts(
        offer_amount=snapshot["price_amount_cents"],
        currency=snapshot["price_currency"],
        courses=snapshot.get("courses") or [],
        terms=snapshot,
    )
    return email_price_text(facts), education.membership_text(copy_facts(snapshot))


def format_offer_price(amount_cents: int, currency: str) -> str:
    """Format Swedish amounts with spaces between thousands and decimals only when needed."""
    normalized_currency = str(currency or "").strip().lower()
    unit = "kr" if normalized_currency == "sek" else normalized_currency
    kronor, ore = divmod(int(amount_cents), 100)
    grouped = f"{kronor:,}".replace(",", " ")
    if ore:
        return f"{grouped}:{ore:02d} {unit}"
    return f"{grouped} {unit}"


async def _load_eligibility_row(cur: Any, eligibility_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select e.id::text as eligibility_id,
               e.user_id::text as user_id,
               e.state::text as state,
               e.revoked_at,
               e.consumed_at,
               e.eligibility_started_at,
               e.eligibility_ends_at,
               c.course_group_id::text as course_group_id,
               cf.name as family_name,
               u.email as learner_email,
               learner_profile.display_name as learner_display_name
          from app.intro_completion_special_offer_eligibilities as e
          join app.courses as c
            on c.id = e.intro_course_id
          join app.course_families as cf
            on cf.id = c.course_group_id
          join auth.users as u
            on u.id = e.user_id
          left join app.profiles as learner_profile
            on learner_profile.user_id = e.user_id
         where e.id = %s::uuid
        """,
        (eligibility_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _load_offer_details(
    cur: Any,
    special_offer_id: str,
) -> dict[str, Any] | None:
    await cur.execute(
        """
        select so.id::text as special_offer_id,
               so.product_title,
               so.price_amount_cents,
               so.price_currency, so.terms_version, so.education_duration_months, so.included_membership_months,
               r.commerce_terms_hash
          from app.special_offers as so
          left join app.special_offer_prepare_readiness_surface r on r.special_offer_id=so.id
         where so.id = %s::uuid
        """,
        (special_offer_id,),
    )
    offer = await cur.fetchone()
    if offer is None:
        return None
    await cur.execute(
        """
        select course.title
          from app.special_offer_courses as soc
          join app.courses as course
            on course.id = soc.course_id
         where soc.special_offer_id = %s::uuid
         order by soc.position asc, course.id asc
        """,
        (special_offer_id,),
    )
    course_rows = await cur.fetchall()
    details = dict(offer)
    details["course_titles"] = [
        str(row["title"]).strip() for row in course_rows if str(row["title"]).strip()
    ]
    return details


def _resolved_email_texts(
    *,
    occasion: str,
    learner_name: str | None,
    family_name: str,
    end_date_text: str,
) -> dict[str, str]:
    shared_args: dict[str, str] = {
        "namn": learner_name or "",
        "kursfamilj": family_name,
        "slutdatum": end_date_text,
    }
    return {
        "subject": resolve_intro_offer_email_text(
            text_id=f"intro_offer_email.{occasion}.subject",
            message_args=shared_args,
        ),
        "heading": resolve_intro_offer_email_text(
            text_id="intro_offer_email.heading",
            message_args=shared_args,
        ),
        "paragraph_primary": resolve_intro_offer_email_text(
            text_id=f"intro_offer_email.{occasion}.paragraph_primary",
            message_args=shared_args,
        ),
        "paragraph_secondary": resolve_intro_offer_email_text(
            text_id="intro_offer_email.paragraph_secondary",
            message_args=shared_args,
        ),
        "cta_label": resolve_intro_offer_email_text(
            text_id="intro_offer_email.cta_label",
            message_args=shared_args,
        ),
        "footer_note": resolve_intro_offer_email_text(
            text_id="intro_offer_email.footer_note",
            message_args=shared_args,
        ),
        "footer_signature": resolve_intro_offer_email_text(
            text_id="intro_offer_email.footer_signature",
            message_args=shared_args,
        ),
    }


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None]:
    """Compose and send one intro-offer email delivery. Returns (status, error).

    This is the dispatcher's email channel for `intro_offer_email`. Every
    guard fails the delivery rather than sending something stale, and every
    guard reads current state at the actual send moment.
    """
    send_moment = now or datetime.now(timezone.utc)

    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type != INTRO_OFFER_EMAIL_NOTIFICATION_TYPE:
        return (
            "failed",
            f"no intro offer email composition for type '{notification_type}'",
        )

    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, Mapping) else {}
    eligibility_id = str(payload_dict.get("eligibility_id") or "").strip()
    occasion = str(payload_dict.get("occasion") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    if not eligibility_id or not user_id:
        return "failed", "intro offer email payload is missing identity"
    if occasion not in INTRO_OFFER_EMAIL_OCCASIONS:
        return "failed", f"unknown intro offer email occasion '{occasion}'"

    row = await _load_eligibility_row(cur, eligibility_id)
    if row is None:
        return "failed", "eligibility row no longer exists"
    if str(row["user_id"]) != user_id:
        return "failed", "eligibility row belongs to another learner"

    # The row's own state, checked at the send moment: the backfill act's
    # tombstone keeps a revoked row in place instead of deleting it, so "open
    # window + suppression released + offer resolvable" is not enough.
    if row.get("revoked_at") is not None or row["state"] == "revoked":
        return "failed", "eligibility is revoked, nothing is sent"
    if row.get("consumed_at") is not None or row["state"] != "active":
        return "failed", f"eligibility is {row['state']}, nothing is sent"

    started_at = row["eligibility_started_at"]
    ends_at = row["eligibility_ends_at"]
    if send_moment < started_at:
        return "failed", "offer window has not opened"
    if send_moment >= ends_at:
        # The late-send guard in this half of the pipeline: a two-days letter
        # that missed its window — queue down, system out — is refused here,
        # because "two days left" after the close is worse than no letter.
        return "failed", "offer window has closed, nothing is sent"
    if (
        occasion == WINDOW_OPENED_OCCASION
        and send_moment >= ends_at - TWO_DAYS_LEFT_THRESHOLD
    ):
        # §3C.2 re-checked at the send moment: the opening letter goes out
        # only while more than two days remain, so it can never collide with
        # the two-days letter even when its delivery was delayed across the
        # boundary.
        return "failed", "window has entered its final two days, nothing is sent"

    # Ownership suppression, re-read at the send moment through the single
    # derivation: a learner who bought a premium course in the family since
    # scheduling is not emailed.
    from ..repositories import intro_completion_special_offer_eligibilities as repo

    suppressed = await repo.read_intro_offer_ownership_suppression(
        user_id=user_id,
        course_group_id=str(row["course_group_id"]),
        conn=getattr(cur, "connection", None),
    )
    if suppressed:
        return "failed", "ownership suppression holds, nothing is sent"

    # Consent, re-read at the send moment. `email_channel_consented` is the
    # single interpreter of the row.
    await cur.execute(
        """
        select push_enabled, in_app_enabled, email_enabled
          from app.notification_preferences
         where user_id = %s::uuid
           and type = %s
         limit 1
        """,
        (user_id, INTRO_OFFER_EMAIL_NOTIFICATION_TYPE),
    )
    preference_row = await cur.fetchone()
    if not email_channel_consented(
        dict(preference_row) if preference_row else None
    ):
        return "failed", "learner has opted out of intro offer email"

    # The shared display rule — the third embedding of the one definition.
    # No resolution → no email, and the reason is on the delivery row; a
    # silent skip is not compliance.
    resolved = await resolve_displayed_family_offer(
        getattr(cur, "connection", None),
        course_group_id=str(row["course_group_id"]),
    )
    if resolved is None or not str(resolved.get("special_offer_id") or "").strip():
        return (
            "failed",
            "no offer resolves for the family through the display rule",
        )

    offer = await _load_offer_details(cur, str(resolved["special_offer_id"]))
    if offer is None:
        return "failed", "resolved offer no longer exists"
    from .education_package_catalog_policy import package_sale_blocker
    if reason := package_sale_blocker(offer):
        return "failed", reason
    offer_title = str(offer.get("product_title") or "").strip()
    if not offer_title:
        return "failed", "resolved offer has no title"
    course_titles = list(offer.get("course_titles") or [])
    if not course_titles:
        return "failed", "resolved offer has no courses"

    learner_email = str(row.get("learner_email") or "").strip()
    if not learner_email:
        return "failed", "learner email address is missing"
    learner_name = str(row.get("learner_display_name") or "").strip() or None
    family_name = str(row.get("family_name") or "").strip()
    if not family_name:
        return "failed", "course family name is missing"

    try:
        texts = _resolved_email_texts(
            occasion=occasion,
            learner_name=learner_name,
            family_name=family_name,
            end_date_text=swedish_time.format_swedish_date(ends_at),
        )
        price_text = format_offer_price(
            int(offer["price_amount_cents"]),
            str(offer["price_currency"]),
        )
        price_line = resolve_intro_offer_email_text(
            text_id="intro_offer_email.price_line",
            message_args={"pris": price_text},
        )
        education_text = None
        if offer.get("terms_version") == "education_package_v3":
            from . import education_package_campaign_service as education
            from . import special_offer_public_openability_service as public
            public_state = await public.evaluate_public_openability(getattr(cur, "connection", None) or cur,
                special_offer_id=str(offer["special_offer_id"]), for_update=True)
            if not public_state.openable:
                raise ValueError("education_intro_offer_unavailable")
            snapshot = await education.current_snapshot(cur, offer)
            price_line, education_text = education_price_lines(snapshot)
        unsubscribe_url = intro_email_unsubscribe.unsubscribe_url(str(delivery.get("notification_id") or ""))
        rendered = render_intro_offer_email(
            subject=texts["subject"],
            offer_title=offer_title,
            course_titles=course_titles,
            price_line=price_line,
            education_text=education_text,
            unsubscribe_url=unsubscribe_url,
            heading=texts["heading"],
            paragraph_primary=texts["paragraph_primary"],
            paragraph_secondary=texts["paragraph_secondary"],
            cta_label=texts["cta_label"],
            footer_note=texts["footer_note"],
            footer_signature=texts["footer_signature"],
            offer_url=build_offer_url(str(resolved["special_offer_id"])),
            logo_url=email_service.resolve_email_logo_url(),
        )
    except Exception as exc:
        logger.exception(
            "Intro offer email composition failed delivery_id=%s eligibility_id=%s",
            delivery.get("delivery_id"),
            eligibility_id,
        )
        return "failed", str(exc)[:1000]

    try:
        # required=True: an unconfigured transport must fail this delivery
        # loudly, never report a quiet "log_only" success.
        sent = await email_service.send_email(
            conn=getattr(cur, "connection", None),
            to_email=learner_email,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            required=True,
            headers=intro_email_unsubscribe.list_unsubscribe_headers(unsubscribe_url),
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code

    # Resend's message id is the only handle on the letter once it has left:
    # bounces, complaints and the provider's own log are keyed on it. Ids
    # only, never the address; no column holds it, so it is logged.
    logger.info(
        "Intro offer email sent notification_id=%s delivery_id=%s "
        "provider_message_id=%s",
        delivery.get("notification_id"),
        delivery.get("delivery_id"),
        getattr(sent, "provider_message_id", None),
    )
    return "sent", None


__all__ = [
    "INTRO_OFFER_EMAIL_NOTIFICATION_TYPE",
    "TWO_DAYS_LEFT_OCCASION",
    "WINDOW_OPENED_OCCASION",
    "build_offer_url",
    "deliver_email_for_notification",
    "education_price_lines",
    "format_offer_price",
]
