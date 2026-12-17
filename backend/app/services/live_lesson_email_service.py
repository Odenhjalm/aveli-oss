
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Final, Mapping
from urllib.parse import quote


from ..config import settings
from ..repositories.audience_resolutions import REGISTERED_INVITATION_AUTH_SQL
from . import email_service, swedish_time
from .email_renderer import render_live_lesson_email
from .notification_contracts import LIVE_LESSON_EMAIL_OCCASIONS
from .notification_service import email_channel_consented
from .text_catalog_service import resolve_live_lesson_email_text

logger = logging.getLogger(__name__)

LIVE_LESSON_EMAIL_NOTIFICATION_TYPE = "live_lesson_email"

_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"


def build_classroom_url(classroom_id: str) -> str:
    """`{base}/#/classrooms/{classroomId}` — the hash-routed Classroom link.

    Same form as `email_verification._build_frontend_url(hash_route=True)`:
    the app is hash-routed and `/classrooms/:classroomId` is the registered
    route (`route_paths.dart`).
    """
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    encoded = quote(str(classroom_id).strip(), safe="")
    return f"{base}/#/classrooms/{encoded}"


async def _load_gathering_row(cur: Any, gathering_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select id::text as gathering_id,
               lifecycle_status,
               visibility_status,
               scheduled_start_at
          from app.gatherings
         where id = %s::uuid
        """,
        (gathering_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _load_composition_row(
    cur: Any,
    *,
    gathering_id: str,
    user_id: str,
) -> dict[str, Any] | None:
    # The learner must be in the resolved audience (current resolution, active
    # definition, eligible) — the same read the Home projection performs. The
    # lateral pairing picks the learner's Classroom among the resolution's
    # eligible classrooms via the enrollment predicate
    # `list_home_classroom_candidate_rows` uses for the learner's own
    # classroom list, which is the set the Home blue-globe binding intersects.
    await cur.execute(
        f"""
        select learner.id::text as learner_eligibility_id,
               g.title as gathering_title,
               g.description as gathering_description,
               teacher_profile.display_name as teacher_display_name,
               learner_profile.display_name as learner_display_name,
               u.email as learner_email,
               scope.registered_invitation,
               pairing.classroom_id,
               pairing.course_family_name
          from app.gatherings as g
          join app.gathering_audience_resolutions as res
            on res.gathering_id = g.id
           and res.resolution_status = 'current'
          join app.gathering_audience_definitions as audience
            on audience.id = res.audience_definition_id
           and audience.definition_status = 'active'
          cross join lateral (
              select audience.audience_type = 'dynamic_audience'
                 and audience.criteria->>'dynamic_key' = 'all_registered_accounts' as registered_invitation
          ) as scope
          join app.gathering_audience_resolution_learners as learner
            on learner.resolution_id = res.id
           and learner.learner_subject_id = %(user_id)s::uuid
           and learner.eligibility_state = 'eligible'
          join lateral (
              select classroom.id::text as classroom_id,
                     cf.name as course_family_name
                from app.gathering_audience_resolution_classrooms as rc
                join app.classrooms as classroom
                  on classroom.id = rc.classroom_id
                 and classroom.lifecycle_status = 'active'
                join app.course_families as cf
                  on cf.id = classroom.course_group_id
               where rc.resolution_id = res.id
                 and rc.eligibility_state = 'eligible'
                 and case when scope.registered_invitation then
                       audience.criteria->'classroom_ids' = jsonb_build_array(classroom.id::text)
                       and exists (
                           select 1 from app.auth_subjects a
                            where a.user_id = %(user_id)s::uuid and a.deletion_state = 'active'
                       )
                       and not exists (
                           select 1 from app.classroom_participants p
                            where p.classroom_id = classroom.id and p.subject_id = %(user_id)s::uuid
                              and p.participant_status in ('blocked','removed','archived')
                       )
                 else exists (
                     select 1
                       from app.course_enrollments as ce
                       join app.courses as course
                         on course.id = ce.course_id
                      where ce.user_id = %(user_id)s::uuid
                        and course.course_group_id = classroom.course_group_id
                        and ce.source in (
                            'purchase'::app.course_enrollment_source,
                            'intro'::app.course_enrollment_source,
                            'invitation'::app.course_enrollment_source,
                            'teacher_manual_grant'::app.course_enrollment_source
                        )
                        and course.visibility = 'public'::app.course_visibility
                        and course.content_ready is true
                 ) end
               order by classroom.created_at asc, classroom.id asc
               limit 1
          ) as pairing on true
          left join app.profiles as teacher_profile
            on teacher_profile.user_id = g.teacher_subject_id
          left join app.profiles as learner_profile
            on learner_profile.user_id = %(user_id)s::uuid
          join auth.users as u
            on u.id = %(user_id)s::uuid
           and (not coalesce(scope.registered_invitation, false) or ({REGISTERED_INVITATION_AUTH_SQL}))
         where g.id = %(gathering_id)s::uuid
         limit 1
        """,
        {"gathering_id": gathering_id, "user_id": user_id},
    )
    row = await cur.fetchone()
    return dict(row) if row else None


_WORDING_TODAY: Final[str] = "lesson_day"
_WORDING_FUTURE_DAY: Final[str] = "creation_day"

# The subject line's own limit on the title. `app.gatherings.title` allows 140
# characters and a 190-character subject is unreadable in every inbox; the
# email's body always shows the whole title. Newlines and runs of spaces are
# collapsed first, because a subject line is a single header field and a title
# with a line break in it would break the header rather than wrap in it.
_SUBJECT_TITLE_MAX_CHARS: Final[int] = 60


def _subject_title(title: str) -> str:
    collapsed = " ".join(str(title).split())
    if len(collapsed) <= _SUBJECT_TITLE_MAX_CHARS:
        return collapsed
    return collapsed[:_SUBJECT_TITLE_MAX_CHARS].rstrip() + "…"


def _wording_family(
    *,
    send_moment: datetime,
    scheduled_start_at: datetime,
) -> str:
    """`lesson_day` when the lesson is today, `creation_day` when it is not.

    Both readings are Swedish wall-clock calendar days: an email sent 23:30 and
    a lesson at 09:00 the next morning are two days to a reader in Sweden, and
    that is the only reading that matters here.
    """
    if (
        swedish_time.to_swedish(scheduled_start_at).date()
        == swedish_time.to_swedish(send_moment).date()
    ):
        return _WORDING_TODAY
    return _WORDING_FUTURE_DAY


def _resolved_email_texts(
    *,
    send_moment: datetime,
    teacher_name: str,
    learner_name: str | None,
    course_family_name: str,
    gathering_title: str,
    scheduled_start_at: datetime,
    registered_invitation: bool = False,
) -> dict[str, str]:
    wording = _wording_family(
        send_moment=send_moment,
        scheduled_start_at=scheduled_start_at,
    )
    clock = swedish_time.format_swedish_clock(scheduled_start_at)
    weekday = swedish_time.format_swedish_weekday(scheduled_start_at)
    date_text = swedish_time.format_swedish_date(scheduled_start_at)
    shared_args: dict[str, str] = {
        "namn": learner_name or "",
        "lärare": teacher_name,
        "kursfamilj": course_family_name,
        "tid": clock,
        "veckodag": weekday,
        "Veckodag": weekday.capitalize(),
        "datum": date_text,
        # Only the subject declares `titel`, and only the subject wants it
        # shortened; the body renders the title in full, straight from the
        # Gathering.
        "titel": _subject_title(gathering_title),
    }
    text_prefix = "live_lesson_email.invitation" if registered_invitation else "live_lesson_email"
    return {
        "subject": resolve_live_lesson_email_text(
            text_id=f"live_lesson_email.{wording}.subject",
            message_args=shared_args,
        ),
        "heading": resolve_live_lesson_email_text(
            text_id="live_lesson_email.heading",
            message_args=shared_args,
        ),
        "paragraph_primary": resolve_live_lesson_email_text(
            text_id=f"live_lesson_email.{wording}.paragraph_primary",
            message_args=shared_args,
        ),
        "paragraph_secondary": resolve_live_lesson_email_text(
            text_id="live_lesson_email.paragraph_secondary",
            message_args=shared_args,
        ),
        "cta_label": resolve_live_lesson_email_text(
            text_id=f"{text_prefix}.cta_label",
            message_args=shared_args,
        ),
        "footer_note": resolve_live_lesson_email_text(
            text_id=f"{text_prefix}.footer_note",
            message_args=shared_args,
        ),
        "footer_signature": resolve_live_lesson_email_text(
            text_id="live_lesson_email.footer_signature",
            message_args=shared_args,
        ),
    }


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None]:
    """Compose and send one live-lesson email delivery. Returns (status, error).

    This is the dispatcher's email channel. Every guard fails the delivery
    rather than sending something stale: the derived rule — no email whose
    send moment is at or after the lesson start — is enforced here at the
    actual send moment, on the Gathering's *current* start time.
    """
    send_moment = now or datetime.now(timezone.utc)

    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type != LIVE_LESSON_EMAIL_NOTIFICATION_TYPE:
        return (
            "failed",
            "no email composition for this notification type",
        )

    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, Mapping) else {}
    gathering_id = str(payload_dict.get("gathering_id") or "").strip()
    occasion = str(payload_dict.get("occasion") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    if not gathering_id or not user_id:
        return "failed", "live lesson email payload is missing identity"
    if occasion not in LIVE_LESSON_EMAIL_OCCASIONS:
        return "failed", "unknown live lesson email occasion"

    gathering = await _load_gathering_row(cur, gathering_id)
    if gathering is None:
        return "failed", "gathering no longer exists"
    if gathering["lifecycle_status"] != "scheduled":
        return (
            "failed",
            f"gathering is {gathering['lifecycle_status']}, nothing is sent",
        )
    if gathering["visibility_status"] != "visible":
        return "failed", "gathering is not visible, nothing is sent"
    scheduled_start_at = gathering["scheduled_start_at"]
    if send_moment >= scheduled_start_at:
        return "failed", "send moment is at or after the lesson start"

    # Consent is re-read at the send moment, like everything else composed
    # here: a learner who opted out after this delivery was scheduled is not
    # emailed. `email_channel_consented` is the single interpreter of the row.
    await cur.execute(
        """
        select push_enabled, in_app_enabled, email_enabled
          from app.notification_preferences
         where user_id = %s::uuid
           and type = %s
         limit 1
        """,
        (user_id, LIVE_LESSON_EMAIL_NOTIFICATION_TYPE),
    )
    preference_row = await cur.fetchone()
    if not email_channel_consented(
        dict(preference_row) if preference_row else None
    ):
        return "failed", "learner has opted out of live lesson email"

    composition = await _load_composition_row(
        cur,
        gathering_id=gathering_id,
        user_id=user_id,
    )
    if composition is None:
        return (
            "failed",
            "learner is not in the resolved audience or has no eligible classroom",
        )

    teacher_name = str(composition.get("teacher_display_name") or "").strip()
    if not teacher_name:
        return "failed", "teacher display name is missing"
    learner_email = str(composition.get("learner_email") or "").strip()
    if not learner_email:
        return "failed", "learner email address is missing"
    course_family_name = str(composition.get("course_family_name") or "").strip()
    if not course_family_name:
        return "failed", "course family name is missing"
    # The Gathering's title is `not null` and non-blank by constraint, so an
    # empty one means the row is not what it claims to be; fail closed rather
    # than send a card with a hole where the lesson's name goes.
    gathering_title = str(composition.get("gathering_title") or "").strip()
    if not gathering_title:
        return "failed", "gathering title is missing"
    # The description is optional by design, and its absence is not a failure:
    # the block simply does not exist in that email.
    gathering_description = (
        str(composition.get("gathering_description") or "").strip() or None
    )
    learner_name = str(composition.get("learner_display_name") or "").strip() or None

    try:
        texts = _resolved_email_texts(
            send_moment=send_moment,
            registered_invitation=bool(composition.get("registered_invitation")),
            teacher_name=teacher_name,
            learner_name=learner_name,
            course_family_name=course_family_name,
            gathering_title=gathering_title,
            scheduled_start_at=scheduled_start_at,
        )
        rendered = render_live_lesson_email(
            subject=texts["subject"],
            title=gathering_title,
            description=gathering_description,
            heading=texts["heading"],
            paragraph_primary=texts["paragraph_primary"],
            paragraph_secondary=texts["paragraph_secondary"],
            cta_label=texts["cta_label"],
            footer_note=texts["footer_note"],
            footer_signature=texts["footer_signature"],
            classroom_url=(
                f"{(settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip('/')}/#/invitations?live_lesson={quote(gathering_id, safe='')}"
                if composition.get("registered_invitation")
                else build_classroom_url(str(composition["classroom_id"]))
            ),
            logo_url=email_service.resolve_email_logo_url(),
        )
    except Exception:
        logger.error("Live lesson email composition failed")
        return "failed", "live_lesson_email_composition_failed"

    try:
        await email_service.send_email(
            conn=getattr(cur, "connection", None),
            to_email=learner_email,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            required=True,
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code

    return "sent", None


__all__ = [
    "LIVE_LESSON_EMAIL_NOTIFICATION_TYPE",
    "build_classroom_url",
    "deliver_email_for_notification",
]
