
from __future__ import annotations

from typing import Any

from ..repositories import auth_subjects as auth_subjects_repo
from ..repositories import profiles as profiles_repo
from ..utils.profile_media import profile_projection_with_avatar
from . import badge_projection_service, teacher_identity_service
from .conversation_author_display import TOMBSTONED_AUTHOR_DISPLAY_NAME

STATE_ACTIVE = "active"
STATE_ANONYMIZED = "anonymized"

SECTION_IDENTITY = "identity"
SECTION_TEACHER = "teacher"
SECTION_BADGES = "badges"

# What the window never says (PPW01 Surface Responsibility). Guarded on every answer.
FORBIDDEN_WINDOW_KEYS = frozenset(
    {
        "email",
        "role",
        "onboarding_state",
        "deletion_state",
        "membership",
        "tier",
        "enrollments",
        "lesson_completions",
        "completions",
        "attempts",
        "enrollment_source_provenance",
        "consents",
        "badges_visible",
        "show_badges",
    }
)

_ANONYMIZED_STATES = frozenset({"tombstoned", "anonymized"})


def _assert_allowed(payload: dict[str, Any]) -> dict[str, Any]:
    present = FORBIDDEN_WINDOW_KEYS & set(payload)
    if present:
        raise RuntimeError("profile window must never carry: " + ", ".join(sorted(present)))
    return payload


def _anonymized_window(*, subject_user_id: str, self_view: bool) -> dict[str, Any]:
    return _assert_allowed({
        "user_id": str(subject_user_id),
        "state": STATE_ANONYMIZED,
        "display_name": TOMBSTONED_AUTHOR_DISPLAY_NAME,
        "photo_url": None,
        "bio": None,
        "teacher": None,
        "sections": [SECTION_IDENTITY],
        "self_view": self_view,
    })


async def compose_window(*, subject_user_id: str, viewer_user_id: str) -> dict[str, Any] | None:
    """The window for one subject, or None when no such account exists."""
    subject = await auth_subjects_repo.get_auth_subject(subject_user_id)
    if subject is None:
        return None
    self_view = str(subject_user_id) == str(viewer_user_id)
    if str(subject.get("deletion_state") or STATE_ACTIVE) in _ANONYMIZED_STATES:
        return _anonymized_window(subject_user_id=subject_user_id, self_view=self_view)

    from ..repositories import profile_notices

    if not await profile_notices.has_current_information(user_id=subject_user_id):
        return None
    profile = await profiles_repo.get_profile(subject_user_id)
    projection = await profile_projection_with_avatar(dict(profile)) if profile else {}
    payload: dict[str, Any] = {
        "user_id": str(subject_user_id),
        "state": STATE_ACTIVE,
        "display_name": projection.get("display_name"),
        "photo_url": projection.get("photo_url"),
        "bio": projection.get("bio"),
        "teacher": None,
        "sections": [SECTION_IDENTITY],
        "self_view": self_view,
    }
    teacher = await teacher_identity_service.get_compact_public_projection(subject_user_id)
    if teacher is not None:
        payload["teacher"] = teacher.model_dump(mode="json")
        payload["sections"].append(SECTION_TEACHER)
    if await badge_projection_service.badges_visible(user_id=subject_user_id) is True:
        composed = await badge_projection_service.project_badges(user_id=subject_user_id)
        payload["badges"] = composed["badges"]
        payload["sections"].append(SECTION_BADGES)
    # A closure may commit while the separate projections above are read.
    # Recheck canonical identity before returning any earlier personal fields.
    current_subject = await auth_subjects_repo.get_auth_subject(subject_user_id)
    if current_subject is None:
        return None
    if str(current_subject.get("deletion_state") or STATE_ACTIVE) in _ANONYMIZED_STATES:
        return _anonymized_window(subject_user_id=subject_user_id, self_view=self_view)
    return _assert_allowed(payload)
