from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import quote

from ..repositories import learner_course_family_progression as progression_repo
from . import (
    courses_service,
    intro_course_progression_service,
    learner_course_family_progression_observability,
)


logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
POLICY_VERSION = "learner_course_family_progression.v1"
SOURCE_AUTHORITY = "learner_course_family_progression"

_ACTION_OPEN_LESSON = "open_lesson"
_ACTION_OPEN_COURSE_ENTRY = "open_course_entry"
_ACTION_OPEN_INTRO_SELECTION = "open_intro_selection"
_ACTION_NONE = "none"
_OPEN_LESSON_LABEL_TEXT_ID = "learner_course_family_progression.cta.open_lesson"
_OPEN_COURSE_ENTRY_LABEL_TEXT_ID = (
    "learner_course_family_progression.cta.open_course_entry"
)
_OPEN_INTRO_SELECTION_LABEL_TEXT_ID = (
    "learner_course_family_progression.cta.open_intro_selection"
)
_OPEN_INTRO_SELECTION_ROUTE = "/course-intro-redirect"
_COURSE_ENROLLMENT_SOURCE_INTRO = "intro"
_COURSE_ENROLLMENT_SOURCE_PURCHASE = "purchase"


async def evaluate_after_completion_safely(
    *,
    user_id: str,
    source_course_id: str,
    source_lesson_id: str,
    completion: Mapping[str, Any] | None,
    completion_status: str,
    app_entry_validated: bool,
    conn: Any,
) -> dict[str, Any]:
    try:
        outcome = await evaluate_after_completion(
            user_id=user_id,
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            completion=completion,
            completion_status=completion_status,
            app_entry_validated=app_entry_validated,
            conn=conn,
        )
    except Exception:
        logger.exception(
            "Learner course-family progression evaluation failed closed",
            extra={
                "source_authority": SOURCE_AUTHORITY,
                "user_id": user_id,
                "source_course_id": source_course_id,
                "source_lesson_id": source_lesson_id,
            },
        )
        outcome = _blocked_outcome(
            reason_code="progression_basis_incomplete",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=_completion_id(completion),
            evidence=_evidence(
                evaluated_at=_evaluated_at(),
                app_entry_status="valid" if app_entry_validated else "invalid",
                details={"completion_status": completion_status},
            ),
        )

    learner_course_family_progression_observability.record_evaluation(outcome)
    return outcome


async def evaluate_after_completion(
    *,
    user_id: str,
    source_course_id: str,
    source_lesson_id: str,
    completion: Mapping[str, Any] | None,
    completion_status: str,
    app_entry_validated: bool,
    conn: Any,
) -> dict[str, Any]:
    source_completion_id = _completion_id(completion)
    evaluated_at = _evaluated_at()
    evidence = _evidence(
        evaluated_at=evaluated_at,
        app_entry_status="valid" if app_entry_validated else "invalid",
        details={"completion_status": completion_status},
    )

    if not _completion_is_accepted(completion):
        return _not_applicable_outcome(
            reason_code="completion_not_accepted",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    if not app_entry_validated:
        return _blocked_outcome(
            reason_code="app_entry_invalid",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    basis = await progression_repo.get_source_lesson_basis(
        source_lesson_id,
        conn=conn,
    )
    if basis is None:
        return _blocked_outcome(
            reason_code="progression_basis_incomplete",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    evidence = _evidence(
        evaluated_at=evaluated_at,
        source_course_group_id=_string_or_none(basis.get("source_course_group_id")),
        source_group_position=_int_or_none(basis.get("source_group_position")),
        app_entry_status="valid",
        details={
            "completion_status": completion_status,
            "source_lesson_position": _int_or_none(basis.get("source_lesson_position")),
            "source_lesson_is_final": bool(basis.get("source_lesson_is_final")),
            "source_required_enrollment_source": _string_or_none(
                basis.get("source_required_enrollment_source")
            ),
        },
    )

    if (
        str(basis.get("source_course_id") or "").strip()
        != str(source_course_id).strip()
    ):
        return _not_applicable_outcome(
            reason_code="source_lesson_not_in_source_course",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    if not bool(basis.get("source_lesson_is_final")):
        return _not_applicable_outcome(
            reason_code="source_lesson_not_final",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    if (
        _string_or_none(basis.get("source_required_enrollment_source"))
        == _COURSE_ENROLLMENT_SOURCE_INTRO
    ):
        return await _intro_selection_outcome(
            user_id=user_id,
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
            conn=conn,
        )

    source_course_group_id = _string_or_none(basis.get("source_course_group_id"))
    if source_course_group_id is None:
        return _not_applicable_outcome(
            reason_code="source_course_not_in_family",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    source_group_position = _int_or_none(basis.get("source_group_position"))
    if source_group_position is None:
        return _blocked_outcome(
            reason_code="progression_basis_incomplete",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    successor = await progression_repo.get_immediate_successor_course(
        source_course_id=source_course_id,
        course_group_id=source_course_group_id,
        source_group_position=source_group_position,
        conn=conn,
    )
    successor_group_position = source_group_position + 1
    evidence = _merge_evidence(
        evidence,
        successor_group_position=successor_group_position,
        successor_course_id=_string_or_none(successor.get("id") if successor else None),
    )

    if successor is None:
        return _plain_outcome(
            outcome="complete_no_destination",
            reason_code="course_complete_no_successor",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=None,
            target_lesson_id=None,
            evidence=evidence,
        )

    successor_course_id = str(successor["id"])
    course_access = await courses_service.read_canonical_course_access(
        user_id,
        successor_course_id,
        conn=conn,
    )
    access_source = _access_source(course_access)
    course_renderable = _course_renderable(course_access.get("course") or successor)
    evidence = _merge_evidence(
        evidence,
        access_source=access_source,
        course_renderable=course_renderable,
    )

    if not course_renderable:
        return _blocked_outcome(
            reason_code="successor_course_not_renderable",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=successor_course_id,
            evidence=evidence,
        )

    if not bool(course_access.get("can_access")):
        reason_code = (
            "successor_not_owned"
            if course_access.get("enrollment") is None
            else "successor_course_access_denied"
        )
        action = (
            _open_course_entry_action(successor)
            if reason_code == "successor_not_owned"
            and _successor_course_entry_available(successor)
            else None
        )
        return _blocked_outcome(
            reason_code=reason_code,
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=successor_course_id,
            evidence=evidence,
            action=action,
        )

    target_lesson = await progression_repo.get_first_successor_lesson_candidate(
        successor_course_id,
        conn=conn,
    )
    if target_lesson is None:
        return _blocked_outcome(
            reason_code="successor_course_has_no_lessons",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=successor_course_id,
            evidence=evidence,
        )

    target_lesson_id = str(target_lesson["id"])
    lesson_renderable = await progression_repo.get_target_lesson_renderability(
        course_id=successor_course_id,
        lesson_id=target_lesson_id,
        conn=conn,
    )
    evidence = _merge_evidence(evidence, lesson_renderable=lesson_renderable)
    if not lesson_renderable:
        return _blocked_outcome(
            reason_code="target_lesson_not_renderable",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=successor_course_id,
            target_lesson_id=target_lesson_id,
            evidence=evidence,
        )

    lesson_access_evidence = (
        await progression_repo.get_enrollment_lesson_access_evidence(
            user_id=user_id,
            course_id=successor_course_id,
            lesson_id=target_lesson_id,
            conn=conn,
        )
    )
    lesson_access = await courses_service.read_canonical_lesson_access(
        user_id,
        target_lesson_id,
        conn=conn,
    )
    lesson_access_source = _string_or_none(
        lesson_access_evidence.get("grant_source")
        if lesson_access_evidence is not None
        else None
    )
    current_unlock_position = _int_or_none(lesson_access.get("current_unlock_position"))
    target_position = _int_or_none(target_lesson.get("position"))
    drip_status = _drip_status(
        can_access=bool(lesson_access.get("can_access")),
        current_unlock_position=current_unlock_position,
        target_position=target_position,
        has_identity_lesson_access=lesson_access_evidence is not None,
    )
    evidence = _merge_evidence(
        evidence,
        lesson_access_source=lesson_access_source,
        drip_status=drip_status,
    )

    if not bool(lesson_access.get("can_access")):
        reason_code = (
            "target_lesson_drip_blocked"
            if drip_status == "blocked"
            else "target_lesson_access_missing"
        )
        lesson_release = await courses_service.read_course_access_lesson_release_projection(
            user_id=user_id,
            course_id=successor_course_id,
            lesson_id=target_lesson_id,
            conn=conn,
        )
        retry_after = None
        if lesson_release is not None:
            retry_after = lesson_release.unlock_at
            evidence = _merge_evidence(
                evidence,
                details={
                    **evidence.get("details", {}),
                    "lesson_release_source_authority": (
                        lesson_release.source_authority
                    ),
                    "lesson_release_source_id": lesson_release.source_id,
                    "lesson_release_state": lesson_release.state,
                },
            )
        return _blocked_outcome(
            reason_code=reason_code,
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=successor_course_id,
            target_lesson_id=target_lesson_id,
            evidence=evidence,
            retry_after=retry_after,
        )

    return _plain_outcome(
        outcome="allowed",
        reason_code="successor_allowed",
        source_course_id=source_course_id,
        source_lesson_id=source_lesson_id,
        source_completion_id=source_completion_id,
        target_course_id=successor_course_id,
        target_lesson_id=target_lesson_id,
        evidence=evidence,
        action=_open_lesson_action(
            course_id=successor_course_id,
            lesson_id=target_lesson_id,
        ),
    )


async def _intro_selection_outcome(
    *,
    user_id: str,
    source_course_id: str,
    source_lesson_id: str,
    source_completion_id: str | None,
    evidence: dict[str, Any],
    conn: Any,
) -> dict[str, Any]:
    selection_state = await intro_course_progression_service.read_intro_selection_state(
        user_id=user_id,
        conn=conn,
    )
    selection_locked = bool(selection_state.get("selection_locked"))
    eligible_courses = selection_state.get("eligible_courses")
    eligible_course_count = (
        len(eligible_courses) if isinstance(eligible_courses, list) else 0
    )
    evidence = _merge_evidence(
        evidence,
        details={
            **evidence.get("details", {}),
            "intro_selection_locked": selection_locked,
            "intro_selection_lock_reason": _string_or_none(
                selection_state.get("selection_lock_reason")
            ),
            "intro_selection_eligible_course_count": eligible_course_count,
            "intro_selection_route": _OPEN_INTRO_SELECTION_ROUTE,
            "enrollment_side_effect": False,
        },
    )

    if selection_locked:
        return _blocked_outcome(
            reason_code="intro_selection_locked",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            evidence=evidence,
        )

    if eligible_course_count <= 0:
        return _plain_outcome(
            outcome="complete_no_destination",
            reason_code="intro_selection_no_eligible_courses",
            source_course_id=source_course_id,
            source_lesson_id=source_lesson_id,
            source_completion_id=source_completion_id,
            target_course_id=None,
            target_lesson_id=None,
            evidence=evidence,
        )

    return _plain_outcome(
        outcome="allowed",
        reason_code="intro_selection_available",
        source_course_id=source_course_id,
        source_lesson_id=source_lesson_id,
        source_completion_id=source_completion_id,
        target_course_id=None,
        target_lesson_id=None,
        evidence=evidence,
        action=_open_intro_selection_action(),
    )


def _completion_is_accepted(completion: Mapping[str, Any] | None) -> bool:
    if completion is None:
        return False
    return bool(_string_or_none(completion.get("id")))


def _completion_id(completion: Mapping[str, Any] | None) -> str | None:
    if completion is None:
        return None
    return _string_or_none(completion.get("id"))


def _evaluated_at() -> datetime:
    return datetime.now(timezone.utc)


def _plain_outcome(
    *,
    outcome: str,
    reason_code: str,
    source_course_id: str,
    source_lesson_id: str,
    source_completion_id: str | None,
    target_course_id: str | None,
    target_lesson_id: str | None,
    evidence: dict[str, Any],
    action: dict[str, Any] | None = None,
    recovery_action: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "source_authority": SOURCE_AUTHORITY,
        "outcome": outcome,
        "reason_code": reason_code,
        "source_course_id": source_course_id,
        "source_lesson_id": source_lesson_id,
        "source_completion_id": source_completion_id,
        "target_course_id": target_course_id,
        "target_lesson_id": target_lesson_id,
        "action": action or _none_action(),
        "recovery_action": recovery_action,
        "evidence": evidence,
        "blocked_reason": None,
    }


def _not_applicable_outcome(
    *,
    reason_code: str,
    source_course_id: str,
    source_lesson_id: str,
    source_completion_id: str | None,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    return _plain_outcome(
        outcome="not_applicable",
        reason_code=reason_code,
        source_course_id=source_course_id,
        source_lesson_id=source_lesson_id,
        source_completion_id=source_completion_id,
        target_course_id=None,
        target_lesson_id=None,
        evidence=evidence,
    )


def _blocked_outcome(
    *,
    reason_code: str,
    source_course_id: str,
    source_lesson_id: str,
    source_completion_id: str | None,
    evidence: dict[str, Any],
    target_course_id: str | None = None,
    target_lesson_id: str | None = None,
    retry_after: Any | None = None,
    action: dict[str, Any] | None = None,
    recovery_action: dict[str, Any] | None = None,
) -> dict[str, Any]:
    outcome = _plain_outcome(
        outcome="blocked",
        reason_code=reason_code,
        source_course_id=source_course_id,
        source_lesson_id=source_lesson_id,
        source_completion_id=source_completion_id,
        target_course_id=target_course_id,
        target_lesson_id=target_lesson_id,
        evidence=evidence,
        action=action,
        recovery_action=recovery_action,
    )
    outcome["blocked_reason"] = {
        "code": reason_code,
        "message_text_id": f"learner_course_family_progression.blocked.{reason_code}",
        "retry_after": retry_after,
        "details": {},
    }
    return outcome


def _none_action() -> dict[str, Any]:
    return {
        "type": _ACTION_NONE,
        "route": None,
        "lesson_id": None,
        "course_id": None,
        "course_slug": None,
        "course_title": None,
        "enabled": False,
        "label_text_id": None,
    }


def _open_lesson_action(*, course_id: str, lesson_id: str) -> dict[str, Any]:
    return {
        "type": _ACTION_OPEN_LESSON,
        "route": f"/lesson/{lesson_id}",
        "lesson_id": lesson_id,
        "course_id": course_id,
        "course_slug": None,
        "course_title": None,
        "enabled": True,
        "label_text_id": _OPEN_LESSON_LABEL_TEXT_ID,
    }


def _open_course_entry_action(successor: Mapping[str, Any]) -> dict[str, Any]:
    course_id = str(successor["id"])
    course_slug = _string_or_none(successor.get("slug")) or ""
    course_title = _string_or_none(successor.get("title")) or ""
    return {
        "type": _ACTION_OPEN_COURSE_ENTRY,
        "route": f"/course/{quote(course_slug, safe='')}",
        "lesson_id": None,
        "course_id": course_id,
        "course_slug": course_slug,
        "course_title": course_title,
        "enabled": True,
        "label_text_id": _OPEN_COURSE_ENTRY_LABEL_TEXT_ID,
    }


def _open_intro_selection_action() -> dict[str, Any]:
    return {
        "type": _ACTION_OPEN_INTRO_SELECTION,
        "route": _OPEN_INTRO_SELECTION_ROUTE,
        "lesson_id": None,
        "course_id": None,
        "course_slug": None,
        "course_title": None,
        "enabled": True,
        "label_text_id": _OPEN_INTRO_SELECTION_LABEL_TEXT_ID,
    }


def _evidence(
    *,
    evaluated_at: datetime,
    source_course_group_id: str | None = None,
    source_group_position: int | None = None,
    successor_group_position: int | None = None,
    successor_course_id: str | None = None,
    access_source: str | None = None,
    app_entry_status: str | None = None,
    membership_status: str | None = None,
    lesson_access_source: str | None = None,
    drip_status: str | None = None,
    course_renderable: bool | None = None,
    lesson_renderable: bool | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "source_course_group_id": source_course_group_id,
        "source_group_position": source_group_position,
        "successor_group_position": successor_group_position,
        "successor_course_id": successor_course_id,
        "access_source": access_source,
        "app_entry_status": app_entry_status,
        "membership_status": membership_status,
        "lesson_access_source": lesson_access_source,
        "drip_status": drip_status,
        "course_renderable": course_renderable,
        "lesson_renderable": lesson_renderable,
        "evaluated_at": evaluated_at,
        "details": details or {},
    }


def _merge_evidence(evidence: dict[str, Any], **updates: Any) -> dict[str, Any]:
    merged = dict(evidence)
    merged.update(updates)
    return merged


def _course_renderable(course: Any) -> bool:
    if not isinstance(course, Mapping):
        return False
    visibility = str(course.get("visibility") or "").strip().lower()
    return bool(visibility == "public" and course.get("content_ready") is True)


def _successor_course_entry_available(successor: Mapping[str, Any]) -> bool:
    if not _course_renderable(successor):
        return False
    if _string_or_none(successor.get("slug")) is None:
        return False
    if _string_or_none(successor.get("title")) is None:
        return False
    if not isinstance(successor.get("description"), str):
        return False
    if _string_or_none(successor.get("required_enrollment_source")) != (
        _COURSE_ENROLLMENT_SOURCE_PURCHASE
    ):
        return False
    if successor.get("sellable") is not True:
        return False
    if _string_or_none(successor.get("active_stripe_price_id")) is None:
        return False
    if _normalized_price_currency(successor.get("price_currency")) is None:
        return False
    amount_cents = _int_or_none(successor.get("price_amount_cents"))
    return bool(amount_cents is not None and amount_cents > 0)


def _access_source(access: Mapping[str, Any]) -> str | None:
    enrollment = access.get("enrollment")
    if not isinstance(enrollment, Mapping):
        return None
    return _string_or_none(enrollment.get("source"))


def _drip_status(
    *,
    can_access: bool,
    current_unlock_position: int | None,
    target_position: int | None,
    has_identity_lesson_access: bool,
) -> str:
    if can_access:
        return "available"
    if (
        current_unlock_position is not None
        and target_position is not None
        and current_unlock_position < target_position
    ):
        return "blocked"
    if not has_identity_lesson_access:
        return "missing_identity_lesson_access"
    return "blocked"


def _string_or_none(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalized_price_currency(value: Any) -> str | None:
    currency = str(value or "").strip().lower()
    if len(currency) != 3:
        return None
    if not all("a" <= char <= "z" for char in currency):
        return None
    return currency


__all__ = [
    "POLICY_VERSION",
    "SCHEMA_VERSION",
    "SOURCE_AUTHORITY",
    "evaluate_after_completion",
    "evaluate_after_completion_safely",
]
