
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from ..config import settings
from ..utils.membership_status import is_membership_row_active
from . import email_service
from .email_renderer import RenderedEmail, render_intro_course_email
from .intro_email_common import (
    ARM_CONTROL,
    EXPERIMENT_ARMS,
    app_url,
    consent_refusal,
    is_internal_address,
    letters_began_at,
    read_preference_rows,
)
from .intro_email_unsubscribe import (
    UnsubscribeKeyUnavailableError,
    list_unsubscribe_headers,
    unsubscribe_url,
)
from .intro_start_email_worker import (
    CATCH_UP,
    DAY_1,
    DAY_4,
    DAY_4_AFTER,
    FLOW_ENDS_AFTER,
    NAMEABLE_COURSE_SQL,
    STARTED_INTRO_SQL,
    dedup_key,
    variant_for_source,
)
from .notification_contracts import (
    INTRO_START_EMAIL_OCCASIONS,
    INTRO_START_EMAIL_VARIANTS,
)
from .text_catalog_service import resolve_intro_email_text

logger = logging.getLogger(__name__)

INTRO_START_EMAIL_NOTIFICATION_TYPE = "intro_start_email"

# The invited family, whose text may name the inviting teacher.
_INVITED_VARIANT = "inbjuden"

# The most courses one letter names: the main course and two more.
MAX_NAMED_COURSES = 3

# F for one account: the scheduler's own definition.
_HAS_STARTED_INTRO_SQL = "select {STARTED_INTRO} as started_intro".replace(
    "{STARTED_INTRO}", STARTED_INTRO_SQL.replace("{USER}", "%(user_id)s::uuid")
)

# G. The courses the letter names, the inviting teacher's first, then the one
# she got first, then the oldest course.
_COURSES_SQL = """
select c.id::text as course_id,
       c.title,
       c.slug,
       tp.display_name as teacher_name,
       (select count(*)
          from app.lessons as l
         where l.course_id = c.id and l.retired = false)::int as lesson_count
  from app.course_enrollments as ce
  join app.courses as c on c.id = ce.course_id
  left join app.profiles as tp on tp.user_id = c.teacher_id
 where ce.user_id = %(user_id)s::uuid
   and {NAMEABLE_COURSE}
 order by coalesce(c.teacher_id = %(inviter_id)s::uuid, false) desc,
          ce.granted_at asc, c.created_at asc, c.id asc
 limit %(limit)s
""".replace("{NAMEABLE_COURSE}", NAMEABLE_COURSE_SQL)


def build_course_url(slug: str) -> str:
    """`{base}/#/course/{slug}` — the course page."""
    return app_url(f"/course/{quote(str(slug).strip(), safe='')}")


def membership_started_at(member: Mapping[str, Any]) -> datetime | None:
    """The anchor: `effective_at` for a Nyfiken (`free`) membership, set at the
    election, and `created_at` for every other source — the same rule as
    `intro_email_common.ELIGIBLE_USERS_SQL`."""
    if str(member.get("membership_source") or "") == "free":
        return member.get("effective_at")
    return member.get("membership_created_at")


async def _load_member(cur: Any, *, user_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select s.user_id::text as user_id,
               s.role::text as role,
               s.email as subject_email,
               coalesce(to_jsonb(s) ->> 'deletion_state', 'active') as deletion_state,
               u.email as learner_email,
               p.display_name as learner_display_name,
               m.source::text as membership_source,
               m.status::text as membership_status,
               m.expires_at as membership_expires_at,
               m.effective_at,
               m.created_at as membership_created_at
          from app.auth_subjects as s
          left join auth.users as u on u.id = s.user_id
          left join app.profiles as p on p.user_id = s.user_id
          left join app.memberships as m on m.user_id = s.user_id
         where s.user_id = %s::uuid
        """,
        (user_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _has_started_intro(cur: Any, *, user_id: str) -> bool:
    await cur.execute(_HAS_STARTED_INTRO_SQL, {"user_id": user_id})
    row = await cur.fetchone()
    return bool(row and row["started_intro"])


async def _has_had_catch_up(cur: Any, *, user_id: str) -> bool:
    """She has a catch-up row, of any arm — the scheduler's flow skips her."""
    await cur.execute(
        "select exists (select 1 from app.notifications where dedup_key = %s)"
        " as had_catch_up",
        (dedup_key(occasion=CATCH_UP, user_id=user_id),),
    )
    row = await cur.fetchone()
    return bool(row and row["had_catch_up"])


async def _load_inviter(cur: Any, *, user_id: str) -> dict[str, Any] | None:
    """The teacher whose invitation she redeemed, newest first, or None."""
    await cur.execute(
        """
        select i.issuing_teacher_id::text as teacher_id, tp.display_name
          from app.invitations as i
          left join app.profiles as tp on tp.user_id = i.issuing_teacher_id
         where i.redeemed_by_user_id = %s::uuid
         order by i.redeemed_at desc nulls last, i.created_at desc
         limit 1
        """,
        (user_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _load_courses(
    cur: Any,
    *,
    user_id: str,
    inviter_id: str | None,
) -> list[dict[str, Any]]:
    await cur.execute(
        _COURSES_SQL,
        {"user_id": user_id, "inviter_id": inviter_id, "limit": MAX_NAMED_COURSES},
    )
    return [dict(row) for row in await cur.fetchall()]


def _resolved_texts(
    *,
    occasion: str,
    variant: str,
    inviter_name: str | None,
    learner_name: str | None,
    main_course: Mapping[str, Any],
    more_titles: Sequence[str],
) -> dict[str, str]:
    teacher_name = str(main_course.get("teacher_name") or "").strip()
    lesson_count = int(main_course.get("lesson_count") or 0)
    titles = [str(title).strip() for title in more_titles if str(title or "").strip()]
    args: dict[str, str] = {
        "namn": learner_name or "",
        "kurs": str(main_course.get("title") or ""),
        "inbjudare": inviter_name or "",
        "lärare": teacher_name,
        "antal": str(lesson_count),
        "kurs2": titles[0] if titles else "",
        "kurs3": titles[1] if len(titles) > 1 else "",
    }
    if occasion == DAY_4:
        subject_id = "intro_start_email.day_4.subject"
        primary_id = "intro_start_email.day_4.paragraph_primary"
    else:
        subject_id = f"intro_start_email.{occasion}.{variant}.subject"
        family = variant
        if variant == _INVITED_VARIANT and not inviter_name:
            family = "inbjuden_utan_inbjudare"
        primary_id = f"intro_start_email.{occasion}.{family}.paragraph_primary"
    if len(titles) >= 2:
        secondary_id = "intro_start_email.more_courses.two"
    elif titles:
        secondary_id = "intro_start_email.more_courses.one"
    else:
        secondary_id = "intro_start_email.more_courses.none"

    def _resolve(text_id: str) -> str:
        return resolve_intro_email_text(text_id=text_id, message_args=args)

    if teacher_name and lesson_count >= 2:
        card_line = _resolve("intro_start_email.course_card")
    elif teacher_name:
        card_line = _resolve("intro_start_email.course_card_teacher_only")
    else:
        card_line = ""
    return {
        "subject": _resolve(subject_id),
        "heading": _resolve("intro_email.heading"),
        "paragraph_primary": _resolve(primary_id),
        "paragraph_secondary": _resolve(secondary_id),
        "card_line": card_line,
        "cta_label": _resolve("intro_start_email.cta_label"),
        "footer_note": _resolve("intro_start_email.footer_note"),
        "unsubscribe_label": _resolve("intro_email.unsubscribe_link_label"),
        "footer_signature": _resolve("intro_email.footer_signature"),
    }


def render_letter(
    *,
    occasion: str,
    variant: str,
    inviter_name: str | None,
    learner_name: str | None,
    main_course: Mapping[str, Any],
    more_titles: Sequence[str],
    unsubscribe_url: str,
) -> RenderedEmail:
    if occasion not in INTRO_START_EMAIL_OCCASIONS:
        raise ValueError(f"unknown intro start email occasion: {occasion}")
    if variant not in INTRO_START_EMAIL_VARIANTS:
        raise ValueError(f"unknown intro start email variant: {variant}")
    texts = _resolved_texts(
        occasion=occasion,
        variant=variant,
        inviter_name=inviter_name,
        learner_name=learner_name,
        main_course=main_course,
        more_titles=more_titles,
    )
    return render_intro_course_email(
        subject=texts["subject"],
        title=str(main_course.get("title") or ""),
        card_lines=[texts["card_line"]] if texts["card_line"] else [],
        heading=texts["heading"],
        paragraph_primary=texts["paragraph_primary"],
        paragraph_secondary=texts["paragraph_secondary"],
        cta_label=texts["cta_label"],
        cta_url=build_course_url(str(main_course.get("slug") or "")),
        footer_note=texts["footer_note"],
        unsubscribe_label=texts["unsubscribe_label"],
        unsubscribe_url=unsubscribe_url,
        footer_signature=texts["footer_signature"],
        logo_url=email_service.resolve_email_logo_url(),
    )


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None]:
    """Compose and send one intro start letter. Returns (status, reason).

    This is the dispatcher's email channel for `intro_start_email`. Every
    guard reads current state at the actual send moment.
    """
    send_moment = now or datetime.now(timezone.utc)

    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type != INTRO_START_EMAIL_NOTIFICATION_TYPE:
        return (
            "failed",
            f"no intro start email composition for type '{notification_type}'",
        )

    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, Mapping) else {}
    occasion = str(payload_dict.get("occasion") or "").strip()
    variant_label = str(payload_dict.get("variant") or "").strip()
    arm = str(payload_dict.get("arm") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    notification_id = str(delivery.get("notification_id") or "").strip()
    delivery_id = str(delivery.get("delivery_id") or "").strip()
    if (
        not user_id
        or not notification_id
        or not delivery_id
        or occasion not in INTRO_START_EMAIL_OCCASIONS
        or variant_label not in INTRO_START_EMAIL_VARIANTS
        or arm not in EXPERIMENT_ARMS
    ):
        return "failed", "intro start email payload is missing identity"

    if not settings.intro_start_email_worker_enabled:
        return "suppressed", "intro start email is switched off"
    activation_time = settings.intro_start_email_not_before
    if activation_time is not None and send_moment < activation_time:
        return "suppressed", "intro start email activation is scheduled"
    if occasion == CATCH_UP and not settings.intro_start_email_catch_up_enabled:
        return "suppressed", "intro start email catch-up is switched off"
    if arm == ARM_CONTROL:
        return "suppressed", "control_group"

    member = await _load_member(cur, user_id=user_id)
    if member is None:
        return "failed", "member no longer exists"
    if member.get("role") != "learner" or member.get("deletion_state") != "active":
        return "suppressed", "account is not an active learner"
    if is_internal_address(member.get("subject_email"), member.get("learner_email")):
        return "suppressed", "internal account"
    if not is_membership_row_active(
        {
            "status": member.get("membership_status"),
            "expires_at": member.get("membership_expires_at"),
        },
        now=send_moment,
    ):
        return "suppressed", "membership is not active"
    refusal = consent_refusal(
        await read_preference_rows(cur, user_id=user_id),
        letters_began_at=await letters_began_at(cur),
    )
    if refusal is not None:
        return "suppressed", refusal
    if await _has_started_intro(cur, user_id=user_id):
        return "suppressed", "learner has started an intro course"

    if occasion != CATCH_UP:
        if await _has_had_catch_up(cur, user_id=user_id):
            return "suppressed", "learner has had the catch-up letter"
        anchor = membership_started_at(member)
        if anchor is None:
            return "suppressed", "membership start is unknown"
        current_until = DAY_4_AFTER if occasion == DAY_1 else FLOW_ENDS_AFTER
        if send_moment >= anchor + current_until:
            return "suppressed", "occasion is stale"

    try:
        variant = variant_for_source(str(member.get("membership_source") or ""))
    except ValueError:
        return "failed", "membership source has no letter variant"
    inviter = (
        await _load_inviter(cur, user_id=user_id)
        if variant == _INVITED_VARIANT
        else None
    )
    inviter_id = str(inviter["teacher_id"]) if inviter else None
    inviter_name = str((inviter or {}).get("display_name") or "").strip() or None

    courses = await _load_courses(cur, user_id=user_id, inviter_id=inviter_id)
    if not courses:
        return "suppressed", "no intro course to name"

    learner_email = str(member.get("learner_email") or "").strip()
    if not learner_email:
        return "failed", "learner email address is missing"
    try:
        letter_unsubscribe_url = unsubscribe_url(notification_id)
    except UnsubscribeKeyUnavailableError:
        return "failed", "unsubscribe link cannot be signed"

    try:
        rendered = render_letter(
            occasion=occasion,
            variant=variant,
            inviter_name=inviter_name,
            learner_name=str(member.get("learner_display_name") or "").strip() or None,
            main_course=courses[0],
            more_titles=[str(course.get("title") or "") for course in courses[1:]],
            unsubscribe_url=letter_unsubscribe_url,
        )
    except Exception as exc:
        logger.exception(
            "Intro start email composition failed delivery_id=%s user_id=%s",
            delivery_id,
            user_id,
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
            idempotency_key=f"notification-delivery:{delivery_id}",
            headers=list_unsubscribe_headers(letter_unsubscribe_url) or None,
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code

    # Resend's message id is the only handle on the letter once it has left:
    # bounces, complaints and the provider's own log are keyed on it. Ids
    # only, never the address; no column holds it, so it is logged.
    logger.info(
        "Intro start email sent notification_id=%s delivery_id=%s "
        "provider_message_id=%s",
        notification_id,
        delivery_id,
        getattr(sent, "provider_message_id", None),
    )
    return "sent", None


__all__ = [
    "INTRO_START_EMAIL_NOTIFICATION_TYPE",
    "MAX_NAMED_COURSES",
    "build_course_url",
    "deliver_email_for_notification",
    "membership_started_at",
    "render_letter",
]
