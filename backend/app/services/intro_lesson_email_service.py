
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from ..config import settings
from ..utils.membership_status import is_membership_row_active
from . import email_service, lesson_progression_navigation_service
from .email_renderer import RenderedEmail, render_intro_course_email
from .intro_email_common import (
    ARM_CONTROL,
    DRIP_GRANT_SOURCES,
    EXPERIMENT_ARMS,
    GROUPED_INTO_REASON_PREFIX,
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
from .intro_lesson_email_worker import (
    CATCH_UP_OCCASION,
    REMINDER_LATEST,
    UNLOCKED_FRESHNESS,
    UNLOCKED_OCCASION,
    catch_up_is_eligible,
    dedup_key,
)
from .notification_contracts import INTRO_LESSON_EMAIL_OCCASIONS
from .text_catalog_service import (
    resolve_intro_email_text,
    swedish_count_word_capitalized,
)

logger = logging.getLogger(__name__)

INTRO_LESSON_EMAIL_NOTIFICATION_TYPE = "intro_lesson_email"

# The most courses a grouped letter names with a link; the rest are counted.
MAX_LISTED_COURSES = 3

# Never reached: a letter always has at least its own course.
_NO_COURSE = ("failed", "intro lesson email names no course")

# C. The target lesson: the first unlocked, unretired lesson after the highest
# one she has opened, that she has not opened herself.
_TARGET_LESSON_SQL = """
with opened as (
  select l.id, l.position
    from app.lessons as l
   where l.course_id = %(course_id)s::uuid and l.retired = false
     and (exists (select 1 from app.lesson_first_opens as f
                   where f.user_id = %(user_id)s::uuid and f.lesson_id = l.id)
       or exists (select 1 from app.lesson_completions as lc
                   where lc.user_id = %(user_id)s::uuid and lc.lesson_id = l.id
                     and lc.completion_source = 'manual')
       or exists (select 1 from app.learner_continue_learning_state as st
                   where st.user_id = %(user_id)s::uuid and st.lesson_id = l.id))
),
waiting as (
  select l.id, l.lesson_title, l.position
    from app.lessons as l
    join app.enrollment_lesson_access as a
      on a.user_id = %(user_id)s::uuid and a.lesson_id = l.id
   where l.course_id = %(course_id)s::uuid and l.retired = false
     and l.position > coalesce((select max(o.position) from opened as o), 0)
     and l.id not in (select o.id from opened as o)
)
select w.id::text as lesson_id, w.lesson_title, w.position,
       (select count(*) from waiting)::int as waiting_count,
       w.position = (select max(l2.position) from app.lessons as l2
                      where l2.course_id = %(course_id)s::uuid and l2.retired = false) as is_final
  from waiting as w
 order by w.position asc
 limit 1
"""


def build_lesson_url(lesson_id: str) -> str:
    """`{base}/#/lesson/{id}` — the guarded lesson route."""
    return app_url(f"/lesson/{quote(str(lesson_id).strip(), safe='')}")


async def _load_context(cur: Any, *, enrollment_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select ce.id::text as enrollment_id, ce.user_id::text as user_id,
               ce.course_id::text as course_id,
               ce.source::text as enrollment_source,
               ce.granted_at as enrolled_at,
               c.created_at as course_created_at,
               c.title as course_title,
               c.required_enrollment_source::text as course_enrollment_source,
               c.visibility::text as course_visibility,
               tp.display_name as teacher_name,
               u.email as learner_email,
               lp.display_name as learner_display_name,
               s.email as subject_email,
               coalesce(to_jsonb(s) ->> 'deletion_state', 'active') as deletion_state,
               m.status::text as membership_status,
               m.expires_at as membership_expires_at
          from app.course_enrollments as ce
          join app.courses as c on c.id = ce.course_id
          left join app.profiles as tp on tp.user_id = c.teacher_id
          left join auth.users as u on u.id = ce.user_id
          left join app.profiles as lp on lp.user_id = ce.user_id
          left join app.auth_subjects as s on s.user_id = ce.user_id
          left join app.memberships as m on m.user_id = ce.user_id
         where ce.id = %s::uuid
        """,
        (enrollment_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def _course_ended(cur: Any, *, user_id: str, course_id: str) -> bool:
    # The function returns a table; it is read with `from`, not in `where`.
    await cur.execute(
        """
        select 1
          from app.intro_enrollment_end_state(%s::uuid, %s::uuid) as es
         where es.ended_at is not null
        """,
        (user_id, course_id),
    )
    return await cur.fetchone() is not None


async def _event_unlocked_at(
    cur: Any,
    *,
    user_id: str,
    lesson_id: str,
) -> datetime | None:
    await cur.execute(
        """
        select granted_at
          from app.enrollment_lesson_access
         where user_id = %s::uuid
           and lesson_id = %s::uuid
         limit 1
        """,
        (user_id, lesson_id),
    )
    row = await cur.fetchone()
    return row["granted_at"] if row else None


async def _sent_letter_at(
    cur: Any,
    *,
    enrollment_id: str,
    lesson_id: str,
) -> datetime | None:
    await cur.execute(
        """
        select d.last_attempt_at
          from app.notifications as n
          join app.notification_deliveries as d
            on d.notification_id
               = coalesce((n.payload_json ->> 'grouped_into')::uuid, n.id)
           and d.channel = 'email'
           and d.status = 'sent'
         where n.dedup_key = %s
         limit 1
        """,
        (
            dedup_key(
                enrollment_id=enrollment_id,
                lesson_id=lesson_id,
                occasion=UNLOCKED_OCCASION,
            ),
        ),
    )
    row = await cur.fetchone()
    return row["last_attempt_at"] if row else None


async def _newer_drip_unlock_exists(
    cur: Any,
    *,
    user_id: str,
    course_id: str,
    after: datetime,
) -> bool:
    await cur.execute(
        """
        select 1
          from app.enrollment_lesson_access as x
          join app.lessons as l
            on l.id = x.lesson_id
           and l.retired = false
         where x.user_id = %(user_id)s::uuid
           and x.course_id = %(course_id)s::uuid
           and x.grant_source = any(%(drip_sources)s::text[])
           and x.granted_at > %(after)s::timestamptz
         limit 1
        """,
        {
            "user_id": user_id,
            "course_id": course_id,
            "drip_sources": list(DRIP_GRANT_SOURCES),
            "after": after,
        },
    )
    return await cur.fetchone() is not None


async def _been_in_course_since(
    cur: Any,
    *,
    user_id: str,
    course_id: str,
    since: datetime,
) -> bool:
    await cur.execute(
        """
        select (
                 exists (select 1 from app.lesson_first_opens as f
                          where f.user_id = %(user_id)s::uuid
                            and f.course_id = %(course_id)s::uuid
                            and f.first_opened_at >= %(since)s::timestamptz)
              or exists (select 1 from app.learner_continue_learning_state as st
                          where st.user_id = %(user_id)s::uuid
                            and st.course_id = %(course_id)s::uuid
                            and st.last_opened_at >= %(since)s::timestamptz)
               ) as been_in_course
        """,
        {"user_id": user_id, "course_id": course_id, "since": since},
    )
    row = await cur.fetchone()
    return bool(row and row["been_in_course"])


async def _load_target_lesson(
    cur: Any,
    *,
    user_id: str,
    course_id: str,
) -> dict[str, Any] | None:
    await cur.execute(_TARGET_LESSON_SQL, {"user_id": user_id, "course_id": course_id})
    row = await cur.fetchone()
    if row is None:
        return None
    target = dict(row)
    navigation = await lesson_progression_navigation_service.read_course_navigation_state(
        user_id=user_id,
        course_id=course_id,
        target_lesson_id=str(target["lesson_id"]),
        conn=cur.connection,
    )
    if navigation.target_progression_safe is True:
        return target

    resume = navigation.earliest_incomplete_lesson
    if resume is None or resume["lesson_id"] not in navigation.progression_safe_target_ids:
        return None
    return dict(resume) | {
        "waiting_count": 1,
        "is_final": False,
        "resume_incomplete": True,
    }


async def _load_catch_up_target_lesson(
    cur: Any,
    *,
    user_id: str,
    course_id: str,
) -> dict[str, Any] | None:
    """Resume a lesson the canonical lesson route actually allows to open."""
    navigation = await lesson_progression_navigation_service.read_course_navigation_state(
        user_id=user_id,
        course_id=course_id,
        conn=cur.connection,
    )
    target = navigation.earliest_incomplete_lesson
    if (
        navigation.state != "in_progress"
        or target is None
        or target["lesson_id"] not in navigation.progression_safe_target_ids
    ):
        return None
    return dict(target) | {"waiting_count": 1, "is_final": False}


def _resolved_texts(
    *,
    occasion: str,
    waiting_count: int,
    is_final: bool,
    learner_name: str | None,
    course_title: str,
    teacher_name: str,
    resume_incomplete: bool = False,
) -> dict[str, str]:
    args: dict[str, str] = {
        "namn": learner_name or "",
        "kurs": course_title,
        "lärare": teacher_name,
        "Antal": swedish_count_word_capitalized(waiting_count),
    }
    if resume_incomplete:
        # This is a rendering choice, never a new notification occasion or
        # a second delivery. The same plain continuation text fits the case.
        occasion = CATCH_UP_OCCASION
    if waiting_count >= 2:
        subject_id = f"intro_lesson_email.{occasion}.subject"
        primary_id = "intro_lesson_email.waiting.paragraph_primary"
    elif is_final and occasion == UNLOCKED_OCCASION:
        subject_id = "intro_lesson_email.unlocked_final.subject"
        primary_id = "intro_lesson_email.unlocked_final.paragraph_primary"
    else:
        subject_id = f"intro_lesson_email.{occasion}.subject"
        primary_id = f"intro_lesson_email.{occasion}.paragraph_primary"

    def _resolve(text_id: str) -> str:
        return resolve_intro_email_text(text_id=text_id, message_args=args)

    return {
        "subject": _resolve(subject_id),
        "heading": _resolve("intro_email.heading"),
        "paragraph_primary": _resolve(primary_id),
        "paragraph_secondary": _resolve(
            f"intro_lesson_email.{occasion}.paragraph_secondary"
        ),
        "cta_label": _resolve("intro_lesson_email.cta_label"),
        "footer_note": _resolve("intro_lesson_email.footer_note"),
        "unsubscribe_label": _resolve("intro_email.unsubscribe_link_label"),
        "footer_signature": _resolve("intro_email.footer_signature"),
    }


def render_letter(
    *,
    occasion: str,
    waiting_count: int,
    is_final: bool,
    learner_name: str | None,
    course_title: str,
    teacher_name: str,
    lesson_id: str,
    lesson_title: str,
    unsubscribe_url: str,
    resume_incomplete: bool = False,
) -> RenderedEmail:
    if occasion not in INTRO_LESSON_EMAIL_OCCASIONS:
        raise ValueError(f"unknown intro lesson email occasion: {occasion}")
    texts = _resolved_texts(
        occasion=occasion,
        waiting_count=waiting_count,
        is_final=is_final,
        learner_name=learner_name,
        course_title=course_title,
        teacher_name=teacher_name,
        resume_incomplete=resume_incomplete,
    )
    return render_intro_course_email(
        subject=texts["subject"],
        title=course_title,
        card_lines=[lesson_title],
        heading=texts["heading"],
        paragraph_primary=texts["paragraph_primary"],
        paragraph_secondary=texts["paragraph_secondary"],
        cta_label=texts["cta_label"],
        cta_url=build_lesson_url(lesson_id),
        footer_note=texts["footer_note"],
        unsubscribe_label=texts["unsubscribe_label"],
        unsubscribe_url=unsubscribe_url,
        footer_signature=texts["footer_signature"],
        logo_url=email_service.resolve_email_logo_url(),
    )


GROUP_CONTINUE_FAMILY = "continue"


def _group_texts(
    *,
    occasion: str,
    course_count: int,
    more_count: int,
    learner_name: str | None,
    resume_incomplete: bool = False,
) -> dict[str, str]:
    family = GROUP_CONTINUE_FAMILY if resume_incomplete else occasion
    args: dict[str, str] = {
        "namn": learner_name or "",
        "antal": swedish_count_word_capitalized(course_count).lower(),
        "fler": swedish_count_word_capitalized(more_count).lower(),
    }

    def _resolve(text_id: str) -> str:
        return resolve_intro_email_text(text_id=text_id, message_args=args)

    more_line = ""
    if more_count == 1:
        more_line = _resolve("intro_lesson_email.group.more_courses.one")
    elif more_count >= 2:
        more_line = _resolve("intro_lesson_email.group.more_courses.many")
    return {
        "subject": _resolve(f"intro_lesson_email.group.{family}.subject"),
        "title": _resolve("intro_lesson_email.group.title"),
        "heading": _resolve("intro_email.heading"),
        "paragraph_primary": _resolve(
            f"intro_lesson_email.group.{family}.paragraph_primary"
        ),
        "paragraph_secondary": _resolve(
            f"intro_lesson_email.group.{family}.paragraph_secondary"
        ),
        "more_line": more_line,
        # The single letter's button: it opens the first course's lesson,
        # and every course has its own link in the card above it.
        "cta_label": _resolve("intro_lesson_email.cta_label"),
        "footer_note": _resolve("intro_lesson_email.footer_note"),
        "unsubscribe_label": _resolve("intro_email.unsubscribe_link_label"),
        "footer_signature": _resolve("intro_email.footer_signature"),
    }


def render_group_letter(
    *,
    occasion: str,
    learner_name: str | None,
    courses: Sequence[Mapping[str, Any]],
    unsubscribe_url: str,
) -> RenderedEmail:
    if occasion not in INTRO_LESSON_EMAIL_OCCASIONS:
        raise ValueError(f"unknown intro lesson email occasion: {occasion}")
    if occasion == CATCH_UP_OCCASION:
        raise ValueError("a catch-up letter is never grouped")
    if len(courses) < 2:
        raise ValueError("a grouped letter covers at least two courses")
    listed = list(courses[:MAX_LISTED_COURSES])
    texts = _group_texts(
        occasion=occasion,
        course_count=len(courses),
        more_count=len(courses) - len(listed),
        learner_name=learner_name,
        resume_incomplete=any(bool(course.get("resume_incomplete")) for course in courses),
    )
    card_links = [
        (
            resolve_intro_email_text(
                text_id="intro_lesson_email.group.course_line",
                message_args={
                    "kurs": str(course["course_title"]),
                    "lärare": str(course["teacher_name"]),
                    "lektion": str(course["lesson_title"]),
                },
            ),
            build_lesson_url(str(course["lesson_id"])),
        )
        for course in listed
    ]
    return render_intro_course_email(
        subject=texts["subject"],
        title=texts["title"],
        card_lines=[texts["more_line"]] if texts["more_line"] else [],
        card_links=card_links,
        heading=texts["heading"],
        paragraph_primary=texts["paragraph_primary"],
        paragraph_secondary=texts["paragraph_secondary"],
        cta_label=texts["cta_label"],
        cta_url=build_lesson_url(str(listed[0]["lesson_id"])),
        footer_note=texts["footer_note"],
        unsubscribe_label=texts["unsubscribe_label"],
        unsubscribe_url=unsubscribe_url,
        footer_signature=texts["footer_signature"],
        logo_url=email_service.resolve_email_logo_url(),
    )


@dataclass(frozen=True)
class _Course:
    """One course of a letter, as the payload names it."""

    enrollment_id: str
    lesson_id: str


@dataclass
class _Candidate:
    """One course while its guards run: its context, then its target."""

    course: _Course
    context: dict[str, Any]
    target: dict[str, Any] | None = None


def _courses_of(payload: Mapping[str, Any], *, own: _Course) -> list[_Course] | None:
    """The letter's courses: its `group`, or its own course alone. None when
    the group is broken."""
    group = payload.get("group")
    if group is None:
        return [own]
    if not isinstance(group, list) or len(group) < 2:
        return None
    courses: list[_Course] = []
    for entry in group:
        if not isinstance(entry, Mapping):
            return None
        enrollment_id = str(entry.get("enrollment_id") or "").strip()
        lesson_id = str(entry.get("lesson_id") or "").strip()
        if not enrollment_id or not lesson_id:
            return None
        courses.append(_Course(enrollment_id=enrollment_id, lesson_id=lesson_id))
    if courses[0] != own:
        return None
    return courses


def _log_dropped(
    *,
    notification_id: str,
    course: _Course,
    status: str,
    reason: str,
) -> None:
    logger.info(
        "intro_lesson_email_group_course_dropped",
        extra={
            "intro_lesson_email": {
                "event_type": "group_course_dropped",
                "notification_id": notification_id,
                "enrollment_id": course.enrollment_id,
                "lesson_id": course.lesson_id,
                "status": status,
                "reason": reason,
            }
        },
    )


async def _course_guards(
    cur: Any,
    *,
    candidate: _Candidate,
    user_id: str,
    occasion: str,
    send_moment: datetime,
    notification_id: str,
) -> tuple[str, str] | None:
    """The guards of one course after the account's, in their fixed order.
    Returns (status, reason) when the course no longer belongs in the letter,
    else None with the target lesson set."""
    course_id = str(candidate.context["course_id"])
    lesson_id = candidate.course.lesson_id
    if await _course_ended(cur, user_id=user_id, course_id=course_id):
        return "suppressed", "intro course has ended"

    unlocked_at = await _event_unlocked_at(cur, user_id=user_id, lesson_id=lesson_id)
    if unlocked_at is None:
        return "failed", "unlock row is missing"
    if occasion == CATCH_UP_OCCASION:
        if not await catch_up_is_eligible(
            cur,
            now=send_moment,
            user_id=user_id,
            enrollment_id=candidate.course.enrollment_id,
            lesson_id=lesson_id,
            notification_id=notification_id,
        ):
            return "suppressed", "catch-up is no longer eligible"
    elif occasion == UNLOCKED_OCCASION:
        if send_moment > unlocked_at + UNLOCKED_FRESHNESS:
            return "suppressed", "unlock letter is stale"
    else:
        sent_at = await _sent_letter_at(
            cur,
            enrollment_id=candidate.course.enrollment_id,
            lesson_id=lesson_id,
        )
        if sent_at is None:
            return "suppressed", "no sent letter to remind about"
        if send_moment > sent_at + REMINDER_LATEST:
            return "suppressed", "reminder is stale"
        if await _newer_drip_unlock_exists(
            cur,
            user_id=user_id,
            course_id=course_id,
            after=unlocked_at,
        ):
            return "suppressed", "a newer lesson has unlocked"
    # Since the unlock, for every occasion: a sent letter never went out
    # after she had been in the course, and a course a grouped letter left
    # out for that reason is never reminded about.
    if await _been_in_course_since(
        cur,
        user_id=user_id,
        course_id=course_id,
        since=unlocked_at,
    ):
        return "suppressed", "learner has been in the course since"

    target = (
        await _load_catch_up_target_lesson(cur, user_id=user_id, course_id=course_id)
        if occasion == CATCH_UP_OCCASION
        else await _load_target_lesson(cur, user_id=user_id, course_id=course_id)
    )
    if target is None:
        return "suppressed", "no waiting lesson"
    candidate.target = target
    return None


def _keep(
    candidates: list[_Candidate],
    outcomes: list[tuple[str, str] | None],
    *,
    notification_id: str,
) -> tuple[list[_Candidate], tuple[str, str] | None]:
    """The candidates whose outcome is None, and the first refusal. A grouped
    letter logs each course it leaves out."""
    kept: list[_Candidate] = []
    first_refusal: tuple[str, str] | None = None
    for candidate, outcome in zip(candidates, outcomes):
        if outcome is None:
            kept.append(candidate)
            continue
        if first_refusal is None:
            first_refusal = outcome
        if len(candidates) > 1:
            _log_dropped(
                notification_id=notification_id,
                course=candidate.course,
                status=outcome[0],
                reason=outcome[1],
            )
    return kept, first_refusal


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, str | None]:
    """Compose and send one intro lesson letter. Returns (status, reason).

    This is the dispatcher's email channel for `intro_lesson_email`. Every
    guard reads current state at the actual send moment.
    """
    send_moment = now or datetime.now(timezone.utc)

    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type != INTRO_LESSON_EMAIL_NOTIFICATION_TYPE:
        return (
            "failed",
            f"no intro lesson email composition for type '{notification_type}'",
        )

    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, Mapping) else {}
    enrollment_id = str(payload_dict.get("enrollment_id") or "").strip()
    lesson_id = str(payload_dict.get("lesson_id") or "").strip()
    occasion = str(payload_dict.get("occasion") or "").strip()
    arm = str(payload_dict.get("arm") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    notification_id = str(delivery.get("notification_id") or "").strip()
    delivery_id = str(delivery.get("delivery_id") or "").strip()
    if (
        not enrollment_id
        or not lesson_id
        or not user_id
        or not notification_id
        or not delivery_id
        or occasion not in INTRO_LESSON_EMAIL_OCCASIONS
        or arm not in EXPERIMENT_ARMS
    ):
        return "failed", "intro lesson email payload is missing identity"

    # A row of a grouped letter: the letter speaks for it.
    grouped_into = str(payload_dict.get("grouped_into") or "").strip()
    if grouped_into:
        return "suppressed", f"{GROUPED_INTO_REASON_PREFIX}{grouped_into}"
    courses = _courses_of(
        payload_dict,
        own=_Course(enrollment_id=enrollment_id, lesson_id=lesson_id),
    )
    if courses is None:
        return "failed", "intro lesson email group is broken"
    if occasion == CATCH_UP_OCCASION and len(courses) != 1:
        return "failed", "a catch-up letter covers exactly one course"

    if not settings.intro_lesson_email_worker_enabled:
        return "suppressed", "intro lesson email is switched off"
    if occasion == CATCH_UP_OCCASION and not settings.intro_lesson_email_catch_up_enabled:
        return "suppressed", "intro lesson email catch-up is switched off"
    if arm == ARM_CONTROL:
        return "suppressed", "control_group"

    # Each course: its enrollment, and a public intro course.
    candidates: list[_Candidate] = []
    outcomes: list[tuple[str, str] | None] = []
    for course in courses:
        context = await _load_context(cur, enrollment_id=course.enrollment_id)
        if context is None:
            outcomes.append(("failed", "enrollment no longer exists"))
        elif str(context["user_id"]) != user_id:
            outcomes.append(("failed", "enrollment belongs to another learner"))
        elif (
            context.get("enrollment_source") != "intro"
            or context.get("course_enrollment_source") != "intro"
            or context.get("course_visibility") != "public"
        ):
            outcomes.append(("suppressed", "course is not a public intro course"))
        else:
            outcomes.append(None)
        candidates.append(_Candidate(course=course, context=context or {}))
    candidates, first_refusal = _keep(
        candidates, outcomes, notification_id=notification_id
    )
    if not candidates:
        return first_refusal or _NO_COURSE

    # The account, once: it is hers in every course.
    context = candidates[0].context
    if context.get("deletion_state") != "active":
        return "suppressed", "account is not active"
    if is_internal_address(context.get("subject_email"), context.get("learner_email")):
        return "suppressed", "internal account"
    if not is_membership_row_active(
        {
            "status": context.get("membership_status"),
            "expires_at": context.get("membership_expires_at"),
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

    # Each course: not ended, fresh, not visited since, a lesson waiting.
    outcomes = [
        await _course_guards(
            cur,
            candidate=candidate,
            user_id=user_id,
            occasion=occasion,
            send_moment=send_moment,
            notification_id=notification_id,
        )
        for candidate in candidates
    ]
    candidates, first_refusal = _keep(
        candidates, outcomes, notification_id=notification_id
    )
    if not candidates:
        return first_refusal or _NO_COURSE

    learner_email = str(context.get("learner_email") or "").strip()
    if not learner_email:
        return "failed", "learner email address is missing"
    outcomes = []
    for candidate in candidates:
        teacher_name = str(candidate.context.get("teacher_name") or "").strip()
        course_title = str(candidate.context.get("course_title") or "").strip()
        if not teacher_name or not course_title:
            outcomes.append(("failed", "course title or teacher name is missing"))
        else:
            outcomes.append(None)
    candidates, first_refusal = _keep(
        candidates, outcomes, notification_id=notification_id
    )
    if not candidates:
        return first_refusal or _NO_COURSE
    try:
        letter_unsubscribe_url = unsubscribe_url(notification_id)
    except UnsubscribeKeyUnavailableError:
        return "failed", "unsubscribe link cannot be signed"

    # Oldest enrollment first, the scheduler's own order.
    candidates.sort(
        key=lambda candidate: (
            candidate.context.get("enrolled_at") or datetime.max.replace(tzinfo=timezone.utc),
            candidate.context.get("course_created_at")
            or datetime.max.replace(tzinfo=timezone.utc),
            str(candidate.context.get("course_id") or ""),
        )
    )
    learner_name = str(context.get("learner_display_name") or "").strip() or None
    try:
        if len(candidates) == 1:
            (only,) = candidates
            target = only.target or {}
            rendered = render_letter(
                occasion=occasion,
                waiting_count=int(target["waiting_count"]),
                is_final=bool(target["is_final"]),
                learner_name=learner_name,
                course_title=str(only.context.get("course_title") or "").strip(),
                teacher_name=str(only.context.get("teacher_name") or "").strip(),
                lesson_id=str(target["lesson_id"]),
                lesson_title=str(target["lesson_title"] or ""),
                unsubscribe_url=letter_unsubscribe_url,
                resume_incomplete=bool(target.get("resume_incomplete")),
            )
        else:
            rendered = render_group_letter(
                occasion=occasion,
                learner_name=learner_name,
                courses=[
                    {
                        "course_title": str(
                            candidate.context.get("course_title") or ""
                        ).strip(),
                        "teacher_name": str(
                            candidate.context.get("teacher_name") or ""
                        ).strip(),
                        "lesson_id": str(candidate.target["lesson_id"]),
                        "lesson_title": str(candidate.target["lesson_title"] or ""),
                        "resume_incomplete": bool(
                            candidate.target.get("resume_incomplete")
                        ),
                    }
                    for candidate in candidates
                    if candidate.target is not None
                ],
                unsubscribe_url=letter_unsubscribe_url,
            )
    except Exception as exc:
        logger.exception(
            "Intro lesson email composition failed delivery_id=%s enrollment_id=%s",
            delivery_id,
            enrollment_id,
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
        "Intro lesson email sent notification_id=%s delivery_id=%s "
        "provider_message_id=%s",
        notification_id,
        delivery_id,
        getattr(sent, "provider_message_id", None),
    )
    return "sent", None


__all__ = [
    "GROUP_CONTINUE_FAMILY",
    "INTRO_LESSON_EMAIL_NOTIFICATION_TYPE",
    "MAX_LISTED_COURSES",
    "build_lesson_url",
    "deliver_email_for_notification",
    "render_group_letter",
    "render_letter",
]
