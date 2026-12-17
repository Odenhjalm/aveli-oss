from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from collections.abc import Sequence as SequenceABC
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final, Literal, Mapping, Sequence, cast, NoReturn
from urllib.parse import quote
from uuid import UUID, uuid4

from .. import stripe_client_facade as stripe
from fastapi import HTTPException, status
from psycopg import DataError, Error as PsycopgError, IntegrityError
from psycopg import errors as psycopg_errors
from starlette.concurrency import run_in_threadpool

from .. import schemas
from ..config import settings
from ..db import pool
from ..logging_context import get_request_context
from .. import stripe_account_guard, stripe_mode
from ..media_control_plane.services.media_resolver_service import (
    LessonMediaPlaybackMode,
    media_resolver_service as canonical_media_resolver,
)
from ..repositories import courses as courses_repo
from ..repositories import lesson_completions as lesson_completions_repo
from ..repositories import media_assets as media_assets_repo
from ..repositories import memberships as memberships_repo
from ..repositories import runtime_media as runtime_media_repo
from ..utils import lesson_document_validator
from ..utils import media_paths
from ..utils import money as money_utils
from . import lesson_playback_service
from . import media_cleanup
from . import notification_service
from . import product_mapping
from . import studio_authority
from . import storage_service
from . import intro_selection_state
from . import intro_transition_milestone_service
from . import lesson_access_authority_observability
from . import lesson_progression_navigation_service
from .lesson_preview_description_service import learner_lesson_title
from . import text_catalog_service
from .swedish_time import format_swedish_date

logger = logging.getLogger(__name__)
_COURSE_ENROLLMENT_SOURCE_PURCHASE = "purchase"
_COURSE_ENROLLMENT_SOURCE_INTRO = "intro"
_COURSE_ENROLLMENT_SOURCE_INVITATION = "invitation"
_COURSE_ENROLLMENT_SOURCE_TEACHER_MANUAL_GRANT = "teacher_manual_grant"
_COURSE_DELETE_BLOCKED_DETAIL = "Course delete blocked by dependent rows"
COURSE_CREATE_SLUG_CONFLICT_DETAIL = "Kursens identifierare är redan upptagen"
COURSE_CREATE_INVALID_DATA_DETAIL = "Kursen kunde inte skapas"
COURSE_CREATE_TECHNICAL_DETAIL = "Ett tekniskt fel uppstod vid skapande av kurs"
_COURSE_SLUG_UNIQUE_CONSTRAINT = "courses_slug_key"
_INVALID_LESSON_DOCUMENT_DETAIL = (
    "Invalid lesson document. Content must be corrected before saving."
)
_EMPTY_LESSON_DOCUMENT = lesson_document_validator.EMPTY_LESSON_DOCUMENT

_LEARNER_MEDIA_TYPES = frozenset({"audio", "image", "video", "document"})
LESSON_VIEW_PROTECTED_CONTENT_TIMEOUT_SECONDS = 12.0
_LEARNER_MEDIA_STATES = frozenset(
    {"pending_upload", "uploaded", "processing", "ready", "failed"}
)
_LESSON_VIDEO_DISPLAY_ORIENTATIONS = frozenset({"landscape", "portrait"})
_LEARNER_EXERCISE_MEDIA_TYPES = frozenset({"audio", "image", "video", "document"})
_PLAYABLE_EXERCISE_MEDIA_TYPES = frozenset({"audio", "image", "document"})
_COURSE_COVER_FORBIDDEN_PUBLIC_FIELDS = frozenset(
    {
        "cover_url",
        "coverUrl",
        "resolved_cover_url",
        "resolvedCoverUrl",
        "signed_cover_url",
        "signedCoverUrl",
        "signed_cover_url_expires_at",
        "signedCoverUrlExpiresAt",
    }
)
_COURSE_PROGRESSION_FORBIDDEN_PUBLIC_FIELDS = frozenset({"step"})
_STUDIO_COURSE_DRIP_MODES = frozenset(
    {
        "custom_lesson_offsets",
        "legacy_uniform_drip",
        "no_drip_immediate_access",
    }
)
_STUDIO_COURSE_LOCK_REASON = "first_enrollment_exists"
_COURSE_CTA_LOCALE = text_catalog_service.DEFAULT_LOCALE
_COURSE_CTA_BUNDLE_ID = text_catalog_service.COURSE_CTA_BUNDLE_ID
_COURSE_CTA_CONTINUE_TEXT_ID = "course.cta.continue"
_COURSE_CTA_ENROLL_TEXT_ID = "course.cta.enroll"
_COURSE_CTA_BUY_TEXT_ID = "course.cta.buy"
_COURSE_CTA_UNAVAILABLE_TEXT_ID = "course.cta.unavailable"
_COURSE_CTA_ENDED_TEXT_ID = "course.cta.ended"
_LESSON_CTA_CONTINUE_TEXT_ID = "lesson.cta.continue"
_LESSON_CTA_START_TEXT_ID = "lesson.cta.start"
_LESSON_CTA_BUY_TEXT_ID = "lesson.cta.buy"
_LESSON_CTA_UNAVAILABLE_TEXT_ID = "lesson.cta.unavailable"
_LESSON_RELEASE_PROJECTION_VERSION: Final = "course_access_lesson_release_v1"
_LESSON_RELEASE_SOURCE_AUTHORITY: Final = "course_access"
_LESSON_RELEASE_DRIP_LOCKED_TEXT_ID = (
    text_catalog_service.LESSON_RELEASE_DRIP_LOCKED_TEXT_ID
)


@dataclass(frozen=True)
class CoursePublishReadiness:
    requires_monetization: bool
    amount_cents: int | None
    price_currency: str | None
    product_key: str | None = None


@dataclass(frozen=True)
class CoursePublishOutcome:
    course: dict[str, Any]
    already_published: bool
    stripe_required: bool
    stripe_mapping_verified: bool


class CoursePublishFailure(RuntimeError):
    def __init__(
        self,
        detail: str,
        *,
        phase: str,
        error_code: str,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.phase = phase
        self.error_code = error_code
        self.status_code = status_code


class CourseSetDraftFailure(RuntimeError):
    def __init__(
        self,
        detail: str,
        *,
        phase: str,
        error_code: str,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.phase = phase
        self.error_code = error_code
        self.status_code = status_code


class LessonViewProtectedContentTimeout(TimeoutError):
    def __init__(self, *, lesson_id: str, timeout_seconds: float) -> None:
        super().__init__(
            "protected lesson-content load timed out "
            f"after {timeout_seconds:g}s for lesson {lesson_id}"
        )
        self.lesson_id = lesson_id
        self.timeout_seconds = timeout_seconds
        self.stage = "protected_lesson_content"


_COURSE_PUBLISH_OPERATION = "course_publish"
_COURSE_SET_DRAFT_OPERATION = "course_set_draft"
_COURSE_WITHDRAWN_NOTIFICATION_TYPE = "course_withdrawn"


def get_course_cta_text_bundle() -> dict[str, object]:
    return text_catalog_service.get_bundle(_COURSE_CTA_BUNDLE_ID, _COURSE_CTA_LOCALE)


def _catalog_text_id(text_bundle: Mapping[str, Any], text_id: str) -> str:
    texts = text_bundle.get("texts")
    if not isinstance(texts, Mapping) or text_id not in texts:
        bundle_id = text_bundle.get("bundle_id", _COURSE_CTA_BUNDLE_ID)
        raise text_catalog_service.TextCatalogError(
            f"Missing text catalog value: {bundle_id}:{text_id}"
        )
    return text_id


def _catalog_text_value(text_bundle: Mapping[str, Any], text_id: str) -> str:
    texts = text_bundle.get("texts")
    value = texts.get(text_id) if isinstance(texts, Mapping) else None
    normalized = str(value or "").strip()
    if not normalized:
        bundle_id = text_bundle.get("bundle_id", _COURSE_CTA_BUNDLE_ID)
        raise text_catalog_service.TextCatalogError(
            f"Missing text catalog value: {bundle_id}:{text_id}"
        )
    return normalized


class CourseCreationError(Exception):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    def __init__(self, detail: str, *, status_code: int | None = None) -> None:
        super().__init__(detail)
        if status_code is not None:
            self.status_code = status_code
        self.detail = detail


class StudioCourseScheduleLockedError(Exception):
    def __init__(self, course_id: str) -> None:
        super().__init__("Schedule-affecting edits are locked after first enrollment.")
        self.course_id = course_id
        self.detail = "Schedule-affecting edits are locked after first enrollment."


class StudioDestructiveDeleteBlockedError(Exception):
    def __init__(
        self,
        *,
        target: str,
        target_id: str,
        course_id: str,
        reason_code: str,
    ) -> None:
        super().__init__("studio_destructive_delete_blocked")
        self.target = target
        self.target_id = target_id
        self.course_id = course_id
        self.reason_code = reason_code
        self.detail = "studio_destructive_delete_blocked"


class StudioSafeRemovalBlockedError(Exception):
    def __init__(
        self,
        *,
        target: str,
        target_id: str,
        course_id: str,
        reason_code: str,
    ) -> None:
        super().__init__("studio_correction_remove_blocked")
        self.target = target
        self.target_id = target_id
        self.course_id = course_id
        self.reason_code = reason_code
        self.detail = "studio_correction_remove_blocked"


class LessonContentPreconditionRequired(Exception):
    pass


class LessonContentPreconditionFailed(Exception):
    pass


class ExerciseContentPreconditionRequired(Exception):
    pass


class ExerciseContentPreconditionFailed(Exception):
    pass


class IntroCourseSelectionLockedByIncompleteDripError(RuntimeError):
    reason = "incomplete_drip"

    def __init__(self) -> None:
        super().__init__("intro course selection locked by incomplete drip")


class IntroCourseSelectionLockedByInactiveTransitionWindowError(RuntimeError):
    reason = "inactive_transition_window"

    def __init__(self) -> None:
        super().__init__("intro course selection locked by inactive transition window")


INTRO_ENROLLMENT_REQUIRES_ACTIVE_MEMBERSHIP_ERROR_CODE = (
    "intro_enrollment_requires_active_membership"
)
_INTRO_ENROLLMENT_PAYMENT_PENDING_MESSAGE = (
    "Den senaste betalningen för ditt medlemskap har inte gått igenom ännu. Du "
    "kan börja en ny introduktionskurs när fakturan är betald."
)
_INTRO_ENROLLMENT_MEMBERSHIP_REQUIRED_MESSAGE = (
    "Du behöver ett aktivt medlemskap för att börja en introduktionskurs."
)


class IntroEnrollmentRequiresActiveMembershipError(RuntimeError):

    error_code = INTRO_ENROLLMENT_REQUIRES_ACTIVE_MEMBERSHIP_ERROR_CODE

    def __init__(self, *, payment_pending: bool) -> None:
        self.message = (
            _INTRO_ENROLLMENT_PAYMENT_PENDING_MESSAGE
            if payment_pending
            else _INTRO_ENROLLMENT_MEMBERSHIP_REQUIRED_MESSAGE
        )
        super().__init__("intro enrollment requires an active membership")


def _is_intro_membership_required_db_error(exc: BaseException) -> bool:
    return _db_message_primary(exc).startswith(
        "intro enrollment requires an active membership"
    )


def _intro_selection_lock_error(
    lock_state: Mapping[str, Any],
) -> RuntimeError | PermissionError | None:
    if not bool(lock_state.get("selection_locked")):
        return None
    reason = str(lock_state.get("selection_lock_reason") or "").strip()
    if reason == "incomplete_drip":
        return IntroCourseSelectionLockedByIncompleteDripError()
    if reason == "inactive_transition_window":
        return IntroCourseSelectionLockedByInactiveTransitionWindowError()
    return PermissionError("intro course selection locked")


def _safe_course_create_log_value(value: Any, *, limit: int = 160) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _course_create_db_constraint_name(exc: BaseException) -> str | None:
    diag = getattr(exc, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None)
    if isinstance(constraint_name, str) and constraint_name:
        return constraint_name
    return None


def _db_message_primary(exc: BaseException) -> str:
    diag = getattr(exc, "diag", None)
    message_primary = getattr(diag, "message_primary", None)
    if isinstance(message_primary, str) and message_primary:
        return message_primary
    return str(exc)


def _map_intro_selection_lock_error(exc: PsycopgError) -> RuntimeError | None:
    message = _db_message_primary(exc)
    if message.startswith("intro course selection locked by incomplete drip"):
        return IntroCourseSelectionLockedByIncompleteDripError()
    if message.startswith(
        "intro course selection locked by inactive transition window"
    ):
        return IntroCourseSelectionLockedByInactiveTransitionWindowError()
    return None


def _course_create_db_log_context(
    payload: Mapping[str, Any],
    exc: BaseException,
    *,
    mapped_detail: str | None = None,
    repository_title: str | None = None,
    repository_slug: str | None = None,
) -> dict[str, Any]:
    return {
        "course_create_title": repository_title
        if repository_title is not None
        else _safe_course_create_log_value(payload.get("title")),
        "course_create_slug": repository_slug
        if repository_slug is not None
        else _safe_course_create_log_value(payload.get("slug")),
        "db_error_type": exc.__class__.__name__,
        "db_sqlstate": getattr(exc, "sqlstate", None),
        "db_constraint_name": _course_create_db_constraint_name(exc),
        "db_mapped_detail": mapped_detail,
    }


def _is_course_slug_conflict(exc: BaseException) -> bool:
    if not isinstance(exc, psycopg_errors.UniqueViolation):
        return False
    constraint_name = _course_create_db_constraint_name(exc)
    if constraint_name == _COURSE_SLUG_UNIQUE_CONSTRAINT:
        return True
    return _COURSE_SLUG_UNIQUE_CONSTRAINT in str(exc)


def map_course_create_database_error(exc: PsycopgError) -> CourseCreationError:
    if _is_course_slug_conflict(exc):
        return CourseCreationError(
            COURSE_CREATE_SLUG_CONFLICT_DETAIL,
            status_code=status.HTTP_409_CONFLICT,
        )
    if isinstance(exc, (DataError, IntegrityError)):
        return CourseCreationError(
            COURSE_CREATE_INVALID_DATA_DETAIL,
            status_code=422,
        )
    return CourseCreationError(
        COURSE_CREATE_TECHNICAL_DETAIL,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def _canonical_lesson_document(content_document: Any) -> dict[str, Any]:
    return lesson_document_validator.canonicalize_lesson_document_json(content_document)


def _canonical_lesson_document_bytes(content_document: Mapping[str, Any]) -> bytes:
    return lesson_document_validator.canonical_lesson_document_bytes(content_document)


def build_lesson_content_etag(
    lesson_id: str,
    content_document: Mapping[str, Any],
) -> str:
    payload = f"{str(lesson_id).strip()}\0".encode(
        "utf-8"
    ) + _canonical_lesson_document_bytes(content_document)
    digest = hashlib.sha256(payload).hexdigest()
    return f'"lesson-content:{digest}"'


def build_exercise_content_etag(
    exercise_id: str,
    content_document: Mapping[str, Any],
) -> str:
    payload = f"{str(exercise_id).strip()}\0".encode(
        "utf-8"
    ) + _canonical_lesson_document_bytes(content_document)
    digest = hashlib.sha256(payload).hexdigest()
    return f'"exercise-content:{digest}"'


def _if_match_contains_etag(if_match: str | None, expected_etag: str) -> bool:
    value = str(if_match or "").strip()
    if not value:
        return False
    return expected_etag in {candidate.strip() for candidate in value.split(",")}


def _course_required_enrollment_source(course: Mapping[str, Any] | None) -> str | None:
    if not course:
        return None
    required_source = (
        str(course.get("required_enrollment_source") or "").strip().lower()
    )
    if required_source in {
        _COURSE_ENROLLMENT_SOURCE_PURCHASE,
        _COURSE_ENROLLMENT_SOURCE_INTRO,
    }:
        return required_source
    return None


def _course_is_public_for_learner(course: Mapping[str, Any] | None) -> bool:
    if not course:
        return False
    return str(course.get("visibility") or "").strip().lower() == "public"


def build_course_access_model(course: Mapping[str, Any] | None) -> dict[str, Any]:
    required_source = _course_required_enrollment_source(course)
    return {
        "required_enrollment_source": required_source,
        "enrollable": required_source == _COURSE_ENROLLMENT_SOURCE_INTRO,
        "purchasable": required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE,
    }


def _course_enrollment_source_grants_access(
    enrollment: Mapping[str, Any] | None,
    required_source: str | None,
) -> bool:
    if enrollment is None or required_source is None:
        return False

    enrollment_source = str(enrollment.get("source") or "").strip().lower()
    if enrollment_source == required_source:
        return True

    return required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE and enrollment_source in {
        _COURSE_ENROLLMENT_SOURCE_INVITATION,
        _COURSE_ENROLLMENT_SOURCE_TEACHER_MANUAL_GRANT,
    }


def attach_course_access_model(
    courses: dict[str, Any] | list[dict[str, Any]] | None,
) -> None:
    if courses is None:
        return
    rows = [courses] if isinstance(courses, dict) else courses
    for row in rows:
        row.update(build_course_access_model(row))


def _course_teacher_payload(course: Mapping[str, Any]) -> dict[str, Any] | None:
    existing = course.get("teacher")
    if isinstance(existing, Mapping):
        return dict(existing)

    teacher_id = course.get("teacher_id")
    if teacher_id is None:
        return None

    display_name = course.get("teacher_display_name")
    if isinstance(display_name, str):
        display_name = display_name.strip() or None
    elif display_name is not None:
        display_name = None

    return {
        "user_id": teacher_id,
        "display_name": display_name,
    }


def attach_course_teacher_read_contract(
    courses: dict[str, Any] | list[dict[str, Any]] | None,
) -> None:
    if courses is None:
        return
    rows = [courses] if isinstance(courses, dict) else courses
    for row in rows:
        row["teacher"] = _course_teacher_payload(row)


def _normalized_studio_course_drip_mode(course: Mapping[str, Any]) -> str:
    mode = str(course.get("drip_mode") or "").strip()
    if mode not in _STUDIO_COURSE_DRIP_MODES:
        raise ValueError("studio course drip mode is unavailable")
    return mode


def _studio_course_lock_reason(*, schedule_locked: bool) -> str | None:
    if not schedule_locked:
        return None
    return _STUDIO_COURSE_LOCK_REASON


def _studio_course_legacy_uniform_payload(
    course: Mapping[str, Any],
    *,
    mode: str,
) -> dict[str, Any] | None:
    if mode != "legacy_uniform_drip":
        return None
    try:
        drip_interval_days_value = course.get("drip_interval_days")
        if drip_interval_days_value is None:
            raise TypeError("Missing integer value")
        drip_interval_days = int(drip_interval_days_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("legacy uniform drip interval is unavailable") from exc
    if drip_interval_days <= 0:
        raise ValueError("legacy uniform drip interval is unavailable")
    return {"drip_interval_days": drip_interval_days}


def _studio_course_drip_authoring_summary_payload(
    course: Mapping[str, Any],
) -> dict[str, Any]:
    mode = _normalized_studio_course_drip_mode(course)
    schedule_locked = bool(course.get("schedule_locked"))
    return {
        "mode": mode,
        "schedule_locked": schedule_locked,
        "lock_reason": _studio_course_lock_reason(schedule_locked=schedule_locked),
        "legacy_uniform": _studio_course_legacy_uniform_payload(course, mode=mode),
    }


def attach_studio_course_drip_authoring_summary(
    courses: dict[str, Any] | list[dict[str, Any]] | None,
) -> None:
    if courses is None:
        return
    rows = [courses] if isinstance(courses, dict) else courses
    for row in rows:
        row["drip_authoring"] = _studio_course_drip_authoring_summary_payload(row)


def attach_studio_course_drip_authoring_detail(
    course: dict[str, Any],
    *,
    custom_schedule_rows: Sequence[Mapping[str, Any]] | None = None,
) -> None:
    payload = _studio_course_drip_authoring_summary_payload(course)
    mode = str(payload["mode"])
    rows_payload = [
        {
            "lesson_id": row["lesson_id"],
            "unlock_offset_days": int(row["unlock_offset_days"]),
        }
        for row in (custom_schedule_rows or [])
    ]
    if mode == "custom_lesson_offsets":
        payload["custom_schedule"] = {"rows": rows_payload}
    else:
        payload["custom_schedule"] = None
    from . import text_catalog_service

    first_offset = None
    if mode == "custom_lesson_offsets" and payload["schedule_locked"] and rows_payload:
        first = rows_payload[0]["unlock_offset_days"]
        if first > 0:
            first_offset = first
    payload["presentation"] = text_catalog_service.studio_living_course_presentation(
        first_unlock_offset_days=first_offset,
    )
    course["drip_authoring"] = payload


def _validate_course_drip_configuration(
    *,
    drip_enabled: bool,
    drip_interval_days: int | None,
) -> None:
    if drip_enabled and drip_interval_days is None:
        raise ValueError("drip_interval_days is required when drip_enabled is true")
    if not drip_enabled and drip_interval_days is not None:
        raise ValueError("drip_interval_days must be null when drip_enabled is false")


def _reject_legacy_cover_url_write(payload: Mapping[str, Any]) -> None:
    if "cover_url" in payload:
        raise ValueError("cover_url is deprecated")


def strip_legacy_course_cover_output_fields(row: dict[str, Any]) -> None:
    for field in _COURSE_COVER_FORBIDDEN_PUBLIC_FIELDS:
        row.pop(field, None)


def reject_legacy_course_cover_output_fields(row: Mapping[str, Any]) -> None:
    forbidden = sorted(
        field for field in _COURSE_COVER_FORBIDDEN_PUBLIC_FIELDS if field in row
    )
    if forbidden:
        raise ValueError(
            "legacy course cover public fields are forbidden: " + ", ".join(forbidden)
        )


def reject_legacy_course_progression_output_fields(row: Mapping[str, Any]) -> None:
    forbidden = sorted(
        field for field in _COURSE_PROGRESSION_FORBIDDEN_PUBLIC_FIELDS if field in row
    )
    if forbidden:
        raise ValueError(
            "legacy course progression public fields are forbidden: "
            + ", ".join(forbidden)
        )


def _course_requires_stripe_mapping(course: Mapping[str, Any]) -> bool:
    try:
        group_position_value = course.get("group_position")
        if group_position_value is None:
            raise TypeError("Missing integer value")
        group_position = int(group_position_value)
    except (TypeError, ValueError):
        return False
    return group_position >= 1


def _is_course_sellable_subject(course: Mapping[str, Any]) -> bool:
    teacher_id = str(course.get("teacher_id") or "").strip()
    visibility = str(course.get("visibility") or "").strip()
    content_ready = course.get("content_ready") is True
    try:
        amount_cents = int(course.get("price_amount_cents") or 0)
    except (TypeError, ValueError):
        return False
    price_currency = _normalized_price_currency(course.get("price_currency"))
    stripe_product_id = str(course.get("stripe_product_id") or "").strip()
    active_price_id = str(course.get("active_stripe_price_id") or "").strip()
    required_source = _course_required_enrollment_source(course)
    return (
        bool(teacher_id)
        and visibility == "public"
        and content_ready
        and amount_cents > 0
        and price_currency is not None
        and bool(stripe_product_id)
        and bool(active_price_id)
        and required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE
    )


def course_publish_operation_id(course_id: str, request_id: str) -> str:
    normalized_course_id = str(course_id or "").strip()
    normalized_request_id = str(request_id or "").strip()
    return (
        f"{_COURSE_PUBLISH_OPERATION}:"
        f"{normalized_course_id}:{normalized_request_id}"
    )


def course_set_draft_operation_id(course_id: str, request_id: str) -> str:
    normalized_course_id = str(course_id or "").strip()
    normalized_request_id = str(request_id or "").strip()
    return (
        f"{_COURSE_SET_DRAFT_OPERATION}:"
        f"{normalized_course_id}:{normalized_request_id}"
    )


def _course_set_draft_notification_dedup_key(
    *,
    course_id: str,
    operation_id: str,
    learner_id: UUID,
) -> str:
    normalized_course_id = str(course_id or "").strip()
    normalized_operation_id = str(operation_id or "").strip()
    return (
        f"{_COURSE_WITHDRAWN_NOTIFICATION_TYPE}:"
        f"{normalized_course_id}:{learner_id}:{normalized_operation_id}"
    )


def _course_publish_visibility(course: Mapping[str, Any]) -> str:
    return str(course.get("visibility") or "").strip()


def _course_publish_amount_cents(course: Mapping[str, Any]) -> int:
    try:
        return int(course.get("price_amount_cents") or 0)
    except (TypeError, ValueError):
        return 0


def _course_publish_intro_state_completed(course: Mapping[str, Any]) -> bool:
    return (
        _course_publish_visibility(course) == "public"
        and course.get("content_ready") is True
        and bool(course.get("sellable")) is False
        and _course_required_enrollment_source(course)
        == _COURSE_ENROLLMENT_SOURCE_INTRO
    )


def _course_publish_state_completed(course: Mapping[str, Any]) -> bool:
    required_source = _course_required_enrollment_source(course)
    if required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE:
        return _is_course_sellable_subject(course)
    if required_source == _COURSE_ENROLLMENT_SOURCE_INTRO:
        return _course_publish_intro_state_completed(course)
    return False


def _course_publish_matches_target(
    course: Mapping[str, Any],
    readiness: CoursePublishReadiness,
) -> bool:
    if readiness.requires_monetization:
        return _is_course_sellable_subject(course)
    return _course_publish_intro_state_completed(course)


def _course_publish_catalog_eligible(course: Mapping[str, Any]) -> bool:
    visibility = _course_publish_visibility(course)
    content_ready = course.get("content_ready") is True
    sellable = bool(course.get("sellable"))
    amount_cents = _course_publish_amount_cents(course)
    return (
        visibility == "public"
        and content_ready
        and (sellable or (not sellable and amount_cents <= 0))
    )


def _course_publish_home_entry_eligible(course: Mapping[str, Any]) -> bool:
    return (
        _course_publish_visibility(course) == "public"
        and course.get("content_ready") is True
    )


def _course_publish_db_mapping_verified(
    course: Mapping[str, Any],
    *,
    stripe_required: bool,
) -> bool:
    if not stripe_required:
        return True
    return _is_course_sellable_subject(course)


def build_course_publish_result(
    outcome: CoursePublishOutcome,
    *,
    course_id: str,
    request_id: str,
) -> dict[str, Any]:
    course = outcome.course
    completed = _course_publish_state_completed(course)
    visibility = _course_publish_visibility(course)
    product_id = str(course.get("stripe_product_id") or "").strip() or None
    price_id = str(course.get("active_stripe_price_id") or "").strip() or None
    mapping_verified = bool(outcome.stripe_mapping_verified) and (
        not outcome.stripe_required
        or _course_publish_db_mapping_verified(
            course,
            stripe_required=outcome.stripe_required,
        )
    )
    return {
        "operation": _COURSE_PUBLISH_OPERATION,
        "request_id": str(request_id or "").strip(),
        "operation_id": course_publish_operation_id(course_id, request_id),
        "course_id": str(course.get("id") or course_id),
        "status": "completed" if completed else "not_completed",
        "phase": "published" if completed else "not_published",
        "already_published": outcome.already_published,
        "db_committed": completed,
        "visibility": visibility,
        "content_ready": course.get("content_ready") is True,
        "sellable": bool(course.get("sellable")),
        "stripe": {
            "required": outcome.stripe_required,
            "product_id": product_id,
            "price_id": price_id,
            "mapping_verified": mapping_verified,
        },
        "discovery": {
            "catalog_eligible": _course_publish_catalog_eligible(course),
            "home_entry_eligible": _course_publish_home_entry_eligible(course),
        },
    }


def _log_course_publish_event(
    event: str,
    *,
    course_id: str,
    teacher_id: str | None,
    request_id: str | None,
    phase: str,
    **fields: Any,
) -> None:
    logger.info(
        "%s course_id=%s phase=%s",
        event,
        course_id,
        phase,
        extra={
            "event": event,
            "operation": _COURSE_PUBLISH_OPERATION,
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            **fields,
        },
    )


def _log_course_set_draft_event(
    event: str,
    *,
    course_id: str,
    teacher_id: str | None,
    request_id: str | None,
    phase: str,
    **fields: Any,
) -> None:
    logger.info(
        "%s course_id=%s phase=%s",
        event,
        course_id,
        phase,
        extra={
            "event": event,
            "operation": _COURSE_SET_DRAFT_OPERATION,
            "course_id": course_id,
            "teacher_id": teacher_id,
            "request_id": request_id,
            "phase": phase,
            **fields,
        },
    )


def _course_publish_product_idempotency_key(course_id: str) -> str:
    return f"course:{course_id}:product"


def _course_publish_price_idempotency_key(
    *,
    course_id: str,
    product_id: str,
    amount_cents: int,
    price_currency: str,
) -> str:
    return f"course:{course_id}:price:" f"{product_id}:{amount_cents}:{price_currency}"


def _require_stripe_for_course_mapping() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise RuntimeError(str(exc)) from exc
    return context


async def _stripe_create_course_product(
    course: Mapping[str, Any],
    *,
    teacher_id: str,
    idempotency_key: str | None = None,
) -> str:
    course_id = str(course.get("id") or "").strip()
    title = str(course.get("title") or "").strip() or "Course"
    create_kwargs: dict[str, Any] = {
        "name": title,
        "metadata": {
            "course_id": course_id,
            "teacher_id": teacher_id,
            "type": "course",
        },
    }
    if idempotency_key:
        create_kwargs["idempotency_key"] = idempotency_key

    context = _require_stripe_for_course_mapping()
    try:
        product = await run_in_threadpool(
            lambda: stripe_account_guard.call(context, stripe.Product.create, **create_kwargs)
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise RuntimeError("Failed to create Stripe product for course") from exc

    product_id = product.get("id")
    if not isinstance(product_id, str) or not product_id.strip():
        raise RuntimeError("Stripe did not return a course product id")
    return product_id


async def _stripe_retrieve_course_product(product_id: str) -> Mapping[str, Any]:
    context = _require_stripe_for_course_mapping()
    try:
        product = await run_in_threadpool(lambda: stripe_account_guard.call(context, stripe.Product.retrieve, product_id))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise RuntimeError("Failed to load Stripe product for course") from exc
    if not isinstance(product, Mapping):
        raise RuntimeError("Stripe returned an invalid course product payload")
    return product


async def _stripe_create_course_price(
    *,
    product_id: str,
    amount_cents: int,
    price_currency: str,
    idempotency_key: str | None = None,
) -> str:
    create_kwargs: dict[str, Any] = {
        "product": product_id,
        "unit_amount": amount_cents,
        "currency": price_currency,
    }
    if idempotency_key:
        create_kwargs["idempotency_key"] = idempotency_key

    context = _require_stripe_for_course_mapping()
    try:
        price = await run_in_threadpool(lambda: stripe_account_guard.call(context, stripe.Price.create, **create_kwargs))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise RuntimeError("Failed to create Stripe price for course") from exc

    price_id = price.get("id")
    if not isinstance(price_id, str) or not price_id.strip():
        raise RuntimeError("Stripe did not return a course price id")
    return price_id


async def _stripe_retrieve_price(price_id: str) -> Mapping[str, Any]:
    context = _require_stripe_for_course_mapping()
    try:
        price = await run_in_threadpool(lambda: stripe_account_guard.call(context, stripe.Price.retrieve, price_id))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise RuntimeError("Failed to load Stripe price for course") from exc
    if not isinstance(price, Mapping):
        raise RuntimeError("Stripe returned an invalid course price payload")
    return price


async def fetch_courses_by_ids(
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    rows = await courses_repo.list_courses_by_ids(course_ids, conn=conn)
    courses = [dict(row) for row in rows]
    if not courses:
        return {}
    for course in courses:
        attach_course_access_model(course)
        attach_course_teacher_read_contract(course)
    if conn is None:
        await attach_course_cover_read_contract(courses)
    else:
        await attach_course_cover_read_contract(courses, conn=conn)
    return {str(course.get("id") or ""): course for course in courses}


async def fetch_course(
    *,
    course_id: str | None = None,
    slug: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    if course_id and not slug:
        by_id = await fetch_courses_by_ids([course_id], conn=conn)
        return by_id.get(str(course_id).strip())
    if conn is None:
        row = await courses_repo.get_course(course_id=course_id, slug=slug)
    else:
        row = await courses_repo.get_course(course_id=course_id, slug=slug, conn=conn)
    course = dict(row) if row else None
    if course is not None:
        attach_course_access_model(course)
        attach_course_teacher_read_contract(course)
        if conn is None:
            await attach_course_cover_read_contract(course)
        else:
            await attach_course_cover_read_contract(course, conn=conn)
    return course


async def fetch_course_pricing(slug: str) -> dict[str, Any] | None:
    row = await courses_repo.get_course_pricing_by_slug(slug)
    return dict(row) if row else None


async def fetch_course_public_content(course_id: str) -> dict[str, Any]:
    row = await courses_repo.get_course_public_content(course_id)
    return dict(row)


async def upsert_course_public_content(
    course_id: str,
    *,
    description: str,
) -> dict[str, Any]:
    row = await courses_repo.upsert_course_public_content(
        course_id,
        description=description,
    )
    return dict(row)


async def fetch_course_access_subject(course_id: str) -> dict[str, Any] | None:
    return await fetch_course(course_id=course_id)


async def list_courses(
    *,
    teacher_id: str | None = None,
    limit: int | None = None,
    search: str | None = None,
) -> Sequence[dict[str, Any]]:
    rows = [
        dict(row)
        for row in await courses_repo.list_courses(
            teacher_id=teacher_id,
            limit=limit,
            search=search,
        )
    ]
    attach_course_access_model(rows)
    attach_course_teacher_read_contract(rows)
    await attach_course_cover_read_contract(rows)
    return rows


async def list_studio_courses(
    *,
    teacher_id: str | None = None,
    limit: int | None = None,
    search: str | None = None,
) -> Sequence[dict[str, Any]]:
    rows = [
        dict(row)
        for row in await courses_repo.list_studio_courses(
            teacher_id=teacher_id,
            limit=limit,
            search=search,
        )
    ]
    attach_course_access_model(rows)
    attach_course_teacher_read_contract(rows)
    await attach_course_cover_read_contract(rows)
    attach_studio_course_drip_authoring_summary(rows)
    return rows


async def fetch_studio_course(course_id: str) -> dict[str, Any] | None:
    row = await courses_repo.get_studio_course(course_id)
    if row is None:
        return None

    course = dict(row)
    attach_course_access_model(course)
    attach_course_teacher_read_contract(course)
    await attach_course_cover_read_contract(course)

    custom_schedule_rows: Sequence[Mapping[str, Any]] = ()
    if _normalized_studio_course_drip_mode(course) == "custom_lesson_offsets":
        custom_schedule_rows = (
            await courses_repo.list_course_custom_drip_lesson_offsets(course_id)
        )
    attach_studio_course_drip_authoring_detail(
        course,
        custom_schedule_rows=custom_schedule_rows,
    )
    return course


async def list_public_courses(
    *,
    search: str | None = None,
    limit: int | None = None,
    group_position: int | None = None,
    required_enrollment_source: str | None = None,
    order_mode: str = "slug",
    teacher_id: str | None = None,
) -> Sequence[dict[str, Any]]:
    normalized_teacher_id = str(teacher_id or "").strip() or None
    rows = [
        dict(row)
        for row in await courses_repo.list_public_course_discovery(
            search=search,
            limit=limit,
            group_position=group_position,
            required_enrollment_source=required_enrollment_source,
            order_mode=order_mode,
            teacher_id=normalized_teacher_id,
        )
    ]
    attach_course_access_model(rows)
    attach_course_teacher_read_contract(rows)
    await attach_course_cover_read_contract(rows)
    if normalized_teacher_id:
        logger.info(
            "teacher_catalog_course_projection_isolation_audit",
            extra={
                "teacher_id": normalized_teacher_id,
                "course_count": len(rows),
                "order_mode": order_mode,
                "required_enrollment_source": required_enrollment_source,
            },
        )
    return rows


async def fetch_public_course_detail_rows(
    *,
    course_id: str | None = None,
    slug: str | None = None,
) -> Sequence[dict[str, Any]]:
    rows = list(
        await courses_repo.get_public_course_detail_rows(
            course_id=course_id,
            slug=slug,
        )
    )
    attach_course_access_model(rows)
    attach_course_teacher_read_contract(rows)
    return rows


async def list_my_courses(user_id: str) -> Sequence[dict[str, Any]]:
    rows = [dict(row) for row in await courses_repo.list_my_courses(str(user_id))]
    attach_course_access_model(rows)
    attach_course_teacher_read_contract(rows)
    await attach_course_cover_read_contract(rows)
    return rows


async def list_course_lessons(course_id: str) -> Sequence[dict[str, Any]]:
    return list(await courses_repo.list_course_lessons(course_id))


async def list_course_lesson_structure(course_id: str) -> Sequence[dict[str, Any]]:
    return list(await courses_repo.list_lesson_structure_surface(course_id))


async def list_studio_course_lessons(course_id: str) -> Sequence[dict[str, Any]]:
    return list(await courses_repo.list_studio_course_lessons(course_id))


async def fetch_lesson(
    lesson_id: str,
    *,
    conn: Any | None = None,
    include_content: bool = True,
) -> dict[str, Any] | None:
    lesson_kwargs: dict[str, Any] = {}
    if conn is not None:
        lesson_kwargs["conn"] = conn
    if not include_content:
        lesson_kwargs["include_content"] = False
    row = await courses_repo.get_lesson(lesson_id, **lesson_kwargs)
    return dict(row) if row else None


def _normalized_uuid_text(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return str(UUID(text))
    except (TypeError, ValueError):
        return None


def _current_request_id() -> str | None:
    request_id = get_request_context().get("request_id")
    return str(request_id or "").strip() or None


async def _read_identity_lesson_access(
    user_id: str,
    course_id: str,
    lesson_id: str,
    *,
    conn: Any | None = None,
) -> bool:
    normalized_user_id = _normalized_uuid_text(user_id)
    normalized_course_id = _normalized_uuid_text(course_id)
    normalized_lesson_id = _normalized_uuid_text(lesson_id)
    if (
        normalized_user_id is None
        or normalized_course_id is None
        or normalized_lesson_id is None
    ):
        return False

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select exists (
                  select 1
                  from app.enrollment_lesson_access as ela
                  where ela.user_id = %s::uuid
                    and ela.course_id = %s::uuid
                    and ela.lesson_id = %s::uuid
                ) as has_identity_access
                """,
                (
                    normalized_user_id,
                    normalized_course_id,
                    normalized_lesson_id,
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return False
        if isinstance(row, Mapping):
            return bool(row.get("has_identity_access"))
        return bool(row[0])

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def _observe_lesson_access_authority_comparison(
    *,
    surface: str,
    user_id: str,
    course_id: str,
    lesson_id: str,
    ordinal_result: bool,
    course_access_can_access: bool,
    conn: Any | None = None,
) -> bool | None:
    try:
        identity_row_exists = await _read_identity_lesson_access(
            user_id,
            course_id,
            lesson_id,
            conn=conn,
        )
    except Exception:
        lesson_access_authority_observability.record_comparison_error(
            surface=surface,
            reason="identity_read_failed",
        )
        return None

    identity_result = bool(course_access_can_access and identity_row_exists)

    lesson_access_authority_observability.record_comparison(
        surface=surface,
        user_id=user_id,
        course_id=course_id,
        lesson_id=lesson_id,
        ordinal_result=bool(ordinal_result),
        identity_result=identity_result,
        request_id=_current_request_id(),
    )
    return identity_result


def _course_access_current_unlock_position(
    course_access: Mapping[str, Any],
) -> int:
    enrollment = course_access.get("enrollment")
    if enrollment is None:
        return 0
    try:
        return int(enrollment.get("current_unlock_position") or 0)
    except (AttributeError, TypeError, ValueError):
        return 0


def _ordinal_lesson_access_result(
    *,
    course_access: Mapping[str, Any],
    lesson_position: int,
) -> bool:
    return bool(
        course_access.get("can_access")
        and lesson_position >= 1
        and lesson_position <= _course_access_current_unlock_position(course_access)
    )


def _normalized_surface_media_type(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _LEARNER_MEDIA_TYPES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical lesson media type is unavailable",
        )
    return normalized


def _normalized_surface_media_state(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _LEARNER_MEDIA_STATES:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical lesson media state is unavailable",
        )
    return normalized


def _normalized_lesson_video_display_orientation(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in _LESSON_VIDEO_DISPLAY_ORIENTATIONS:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Canonical lesson video display orientation is unavailable",
        )
    return normalized


def _canonical_lesson_surface_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Canonical lesson content is unavailable",
    )


def _require_lesson_surface_string(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise _canonical_lesson_surface_unavailable()
    return normalized


def _require_lesson_surface_position(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise _canonical_lesson_surface_unavailable()
    try:
        position = int(value)
    except (TypeError, ValueError) as exc:
        raise _canonical_lesson_surface_unavailable() from exc
    if position < 1:
        raise _canonical_lesson_surface_unavailable()
    return position


def _canonical_lesson_surface_lesson(row: Mapping[str, Any]) -> dict[str, Any]:
    try:
        content_document = _canonical_lesson_document(row.get("content_document"))
    except lesson_document_validator.LessonDocumentValidationError as exc:
        raise _canonical_lesson_surface_unavailable() from exc

    return {
        "id": _require_lesson_surface_string(row.get("id")),
        "course_id": _require_lesson_surface_string(row.get("course_id")),
        "lesson_title": _require_lesson_surface_string(row.get("lesson_title")),
        "position": _require_lesson_surface_position(row.get("position")),
        "content_document": content_document,
    }


async def read_protected_lesson_content_surface(
    lesson_id: str,
    *,
    user_id: str,
) -> dict[str, Any] | None:
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("user_id is required for protected lesson-content reads")

    rows = [
        dict(row)
        for row in await courses_repo.get_lesson_content_surface_rows(
            lesson_id=lesson_id,
            user_id=normalized_user_id,
        )
    ]
    if not rows:
        return None

    lesson = _canonical_lesson_surface_lesson(rows[0])

    media_rows: list[dict[str, Any]] = []
    seen_lesson_media_ids: set[str] = set()
    for row in rows:
        lesson_media_id = row.get("lesson_media_id")
        if lesson_media_id is None:
            continue

        normalized_lesson_media_id = _require_lesson_surface_string(lesson_media_id)
        if normalized_lesson_media_id in seen_lesson_media_ids:
            continue
        seen_lesson_media_ids.add(normalized_lesson_media_id)

        resolution = await canonical_media_resolver.resolve_lesson_media(
            normalized_lesson_media_id,
            emit_logs=False,
        )
        if (
            not resolution.is_playable
            or resolution.playback_mode != LessonMediaPlaybackMode.PIPELINE_ASSET
            or not resolution.media_asset_id
            or resolution.media_state != "ready"
        ):
            continue

        media_type = _normalized_surface_media_type(resolution.media_type)
        media_state = _normalized_surface_media_state(resolution.media_state)
        playback = await lesson_playback_service.resolve_lesson_media_playback(
            lesson_media_id=normalized_lesson_media_id,
            user_id=normalized_user_id,
        )
        resolved_url = str(playback.get("resolved_url") or "").strip()
        if not resolved_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Canonical media composition is unavailable",
            )

        media_row = {
            "id": normalized_lesson_media_id,
            "lesson_id": lesson["id"],
            "media_asset_id": str(resolution.media_asset_id),
            "position": _require_lesson_surface_position(
                row.get("lesson_media_position")
            ),
            "media_type": media_type,
            "state": media_state,
            "media": {
                "media_id": str(resolution.media_asset_id),
                "state": media_state,
                "resolved_url": resolved_url,
            },
        }
        if media_type == "video":
            media_row["display_orientation"] = (
                _normalized_lesson_video_display_orientation(
                    row.get("lesson_media_display_orientation")
                )
            )
        media_rows.append(media_row)

    return {
        "lesson": lesson,
        "media": media_rows,
    }


def _lesson_view_string(value: Any) -> str:
    return _require_lesson_surface_string(value)


def _lesson_view_position(value: Any) -> int:
    return _require_lesson_surface_position(value)


def _normalized_price_currency(value: Any) -> str | None:
    currency = str(value or "").strip().lower()
    if len(currency) != 3:
        return None
    if not all("a" <= char <= "z" for char in currency):
        return None
    return currency


def _format_lesson_view_price(*, amount_cents: int, price_currency: str) -> str:
    # Learner-facing price: "1 499 kr", the same shape the special-offer
    # surfaces already use, so a course and a package never read differently.
    return money_utils.format_amount(amount_cents, price_currency)


def _lesson_view_pricing_projection(
    course_pricing: Mapping[str, Any] | None,
) -> schemas.LessonViewPricing | None:
    if course_pricing is None:
        return None
    try:
        price_amount_value = course_pricing.get("price_amount_cents")
        if price_amount_value is None:
            raise TypeError("Missing integer value")
        amount_cents = int(price_amount_value)
    except (TypeError, ValueError):
        return None
    if amount_cents <= 0:
        return None

    price_currency = _normalized_price_currency(course_pricing.get("price_currency"))
    if price_currency is None:
        return None

    return schemas.LessonViewPricing(
        price_amount_cents=amount_cents,
        price_currency=price_currency,
        formatted=_format_lesson_view_price(
            amount_cents=amount_cents,
            price_currency=price_currency,
        ),
    )


def _lesson_view_sellable_course(
    *,
    course_pricing: Mapping[str, Any],
    pricing: schemas.LessonViewPricing | None,
    is_premium: bool,
) -> bool:
    active_price_id = str(course_pricing.get("active_stripe_price_id") or "").strip()
    return bool(
        is_premium
        and pricing is not None
        and course_pricing.get("sellable") is True
        and active_price_id
    )


def _course_entry_subject_id(user_id_or_subject: Any | None) -> str | None:
    if user_id_or_subject is None:
        return None
    if isinstance(user_id_or_subject, Mapping):
        for key in ("id", "user_id", "subject_id", "sub"):
            value = user_id_or_subject.get(key)
            normalized = str(value or "").strip()
            if normalized:
                return normalized
        return None
    normalized = str(user_id_or_subject or "").strip()
    return normalized or None


def _course_entry_price_amount(value: Any) -> int | None:
    try:
        amount_cents = int(value)
    except (TypeError, ValueError):
        return None
    if amount_cents < 0:
        return None
    return amount_cents


def _course_entry_pricing_projection(
    course: Mapping[str, Any],
) -> schemas.CourseEntryPricing | None:
    amount_cents = _course_entry_price_amount(course.get("price_amount_cents"))
    if amount_cents is None or amount_cents <= 0:
        return None
    price_currency = _normalized_price_currency(course.get("price_currency"))
    if price_currency is None:
        return None
    return schemas.CourseEntryPricing(
        price_amount_cents=amount_cents,
        price_currency=price_currency,
        formatted_price=_format_lesson_view_price(
            amount_cents=amount_cents,
            price_currency=price_currency,
        ),
        sellable=bool(course.get("sellable")),
    )


def _course_entry_sellable_course(
    *,
    course: Mapping[str, Any],
    pricing: schemas.CourseEntryPricing | None,
    is_premium: bool,
) -> bool:
    active_price_id = str(course.get("active_stripe_price_id") or "").strip()
    return bool(
        is_premium
        and pricing is not None
        and course.get("sellable") is True
        and active_price_id
    )


async def _course_entry_cover_projection(
    course: Mapping[str, Any],
) -> schemas.CourseEntryCover | None:
    cover_media_id = str(course.get("cover_media_id") or "").strip()
    if not cover_media_id:
        return None
    cover = await resolve_course_cover(
        course_id=str(course.get("id") or "").strip(),
        cover_media_id=cover_media_id,
    )
    if cover is None:
        return None
    url = str(cover.get("resolved_url") or "").strip()
    if not url:
        return None
    title = str(course.get("title") or "").strip()
    return schemas.CourseEntryCover(
        url=url,
        alt=f"{title} cover" if title else None,
    )


def _course_entry_lesson_position(lesson: Mapping[str, Any]) -> int:
    try:
        return int(lesson.get("position") or 0)
    except (TypeError, ValueError):
        return 0


def _course_entry_lesson_identity_granted(
    lesson: Mapping[str, Any],
    *,
    is_enrolled: bool,
) -> bool:
    return bool(is_enrolled and lesson.get("identity_access_granted") is True)


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _lesson_release_display_unlock_at(unlock_at: datetime) -> datetime:
    return unlock_at.replace(hour=5, minute=30, second=0, microsecond=0)


def _lesson_release_unlock_at(row: Mapping[str, Any]) -> datetime | None:
    return _coerce_datetime(row.get("lesson_release_unlock_at") or row.get("unlock_at"))


def _course_access_lesson_release_enrollment_id(
    course_access: Mapping[str, Any],
) -> str | None:
    enrollment = course_access.get("enrollment")
    if not isinstance(enrollment, Mapping):
        return None
    return _normalized_uuid_text(enrollment.get("id") or enrollment.get("enrollment_id"))


def _course_access_locked_lesson_release_projection(
    *,
    course_id: str,
    enrollment_id: str | None,
    lesson_id: str,
    lesson_position: int,
    lesson_title: str | None,
    unlock_at: Any,
) -> schemas.CourseAccessLessonReleaseProjection | None:
    normalized_course_id = _normalized_uuid_text(course_id)
    normalized_enrollment_id = _normalized_uuid_text(enrollment_id)
    normalized_lesson_id = _normalized_uuid_text(lesson_id)
    release_unlock_at = _coerce_datetime(unlock_at)
    if (
        normalized_course_id is None
        or normalized_enrollment_id is None
        or normalized_lesson_id is None
        or release_unlock_at is None
    ):
        return None
    try:
        normalized_position = int(lesson_position)
    except (TypeError, ValueError):
        return None
    display_unlock_at = _lesson_release_display_unlock_at(release_unlock_at)
    message_args = text_catalog_service.lesson_release_message_args(
        display_unlock_at=display_unlock_at,
    )
    message = text_catalog_service.resolve_lesson_release_message(
        text_id=_LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
        message_args=message_args,
    )
    return schemas.CourseAccessLessonReleaseProjection.model_validate(dict(
        projection_version=_LESSON_RELEASE_PROJECTION_VERSION,
        source_authority=_LESSON_RELEASE_SOURCE_AUTHORITY,
        source_id=(
            "course_access:lesson_release:"
            f"{normalized_enrollment_id}:{normalized_lesson_id}"
        ),
        course_id=normalized_course_id,
        enrollment_id=normalized_enrollment_id,
        lesson_id=normalized_lesson_id,
        lesson_position=normalized_position,
        lesson_title=learner_lesson_title(normalized_lesson_id, lesson_title or "") or None,
        state="locked_by_drip",
        reason_code="drip_locked",
        unlock_at=release_unlock_at,
        display_unlock_at=display_unlock_at,
        message_text_id=_LESSON_RELEASE_DRIP_LOCKED_TEXT_ID,
        message_args=message_args,
        message=message,
        action=schemas.CourseAccessLessonReleaseAction(
            type="none",
            enabled=False,
            target=None,
        ),
    ))


async def read_course_access_lesson_release_projection(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> schemas.CourseAccessLessonReleaseProjection | None:
    release_kwargs: dict[str, Any] = {
        "user_id": user_id,
        "course_id": course_id,
        "lesson_id": lesson_id,
    }
    if conn is not None:
        release_kwargs["conn"] = conn
    release_row = await courses_repo.get_course_access_lesson_release(**release_kwargs)
    if not isinstance(release_row, Mapping):
        return None
    try:
        lesson_position = int(release_row.get("lesson_position") or 0)
    except (TypeError, ValueError):
        return None
    return _course_access_locked_lesson_release_projection(
        course_id=str(release_row.get("course_id") or course_id),
        enrollment_id=str(release_row.get("enrollment_id") or ""),
        lesson_id=str(release_row.get("lesson_id") or lesson_id),
        lesson_position=lesson_position,
        lesson_title=str(release_row.get("lesson_title") or "") or None,
        unlock_at=_lesson_release_unlock_at(release_row),
    )


def _course_entry_lesson_projections(
    *,
    course_id: str,
    lessons: Sequence[Mapping[str, Any]],
    enrollment: Mapping[str, Any] | None,
    navigation_state: lesson_progression_navigation_service.LessonProgressionNavigationState,
) -> tuple[
    list[schemas.CourseEntryLessonShell],
    schemas.CourseEntryNextRecommendedLesson | None,
    int,
    int,
]:
    is_enrolled = enrollment is not None
    current_unlock_position = navigation_state.current_unlock_position
    max_required_lesson_position = navigation_state.max_required_lesson_position
    next_raw = navigation_state.earliest_incomplete_lesson
    next_lesson_id = (
        str(next_raw.get("lesson_id") or "") if next_raw is not None else None
    )
    progression_safe_target_ids = navigation_state.progression_safe_target_ids

    projected_lessons: list[schemas.CourseEntryLessonShell] = []
    for lesson in lessons:
        position = _course_entry_lesson_position(lesson)
        unlocked = _course_entry_lesson_identity_granted(
            lesson,
            is_enrolled=is_enrolled,
        )
        completed_at = lesson.get("completed_at")
        has_completion_evidence = completed_at is not None
        is_optional = lesson_progression_navigation_service.lesson_optional_for_enrollment(
            lesson,
            enrollment,
        )
        reason_code = None
        reason_text = None
        lesson_id = str(lesson.get("id") or "")
        progression_safe = lesson_id in progression_safe_target_ids
        if not unlocked:
            reason_code = "not_enrolled" if not is_enrolled else "drip"
        elif not progression_safe:
            reason_code = "completion_order_blocked"
        can_open = bool(unlocked and progression_safe)
        is_next = bool(next_lesson_id and lesson_id == next_lesson_id)
        lesson_release = None
        if not unlocked and enrollment is not None and not is_optional:
            lesson_release = _course_access_locked_lesson_release_projection(
                course_id=course_id,
                enrollment_id=str(
                    enrollment.get("enrollment_id") or enrollment.get("id") or ""
                ),
                lesson_id=str(lesson.get("id") or ""),
                lesson_position=position,
                lesson_title=str(lesson.get("lesson_title") or "") or None,
                unlock_at=_lesson_release_unlock_at(lesson),
            )
        progression_state: Literal["current", "upcoming", "available", "completed"] = "upcoming"
        if has_completion_evidence:
            progression_state = "completed"
        elif is_next and not is_optional:
            progression_state = "current"
        elif can_open:
            progression_state = "available"
        projected_lessons.append(
            schemas.CourseEntryLessonShell.model_validate(dict(
                id=lesson_id,
                lesson_title=learner_lesson_title(
                    lesson_id, str(lesson.get("lesson_title") or "")
                ),
                position=position,
                availability=schemas.CourseEntryLessonAvailability(
                    state="unlocked" if can_open else "locked",
                    can_open=can_open,
                    reason_code=reason_code,
                    reason_text=reason_text,
                    next_unlock_at=None,
                    lesson_release=lesson_release,
                ),
                progression=schemas.CourseEntryLessonProgression(
                    state=progression_state,
                    completed_at=completed_at,
                    is_next_recommended=is_next,
                    is_optional=is_optional,
                ),
            ))
        )

    next_recommended = None
    if next_raw is not None:
        next_recommended = schemas.CourseEntryNextRecommendedLesson.model_validate(dict(
            id=str(next_raw.get("lesson_id") or ""),
            lesson_title=learner_lesson_title(
                next_lesson_id, str(next_raw.get("lesson_title") or "")
            ),
            position=_course_entry_lesson_position(next_raw),
        ))
    return (
        projected_lessons,
        next_recommended,
        current_unlock_position,
        max_required_lesson_position,
    )


def _course_entry_active_intro_drip_in_other_course(
    *,
    course_id: str,
    is_intro: bool,
    intro_drip_state: Mapping[str, Any],
) -> bool:
    active_course_id = str(intro_drip_state.get("active_course_id") or "").strip()
    return bool(
        is_intro
        and intro_drip_state.get("is_in_any_intro_drip") is True
        and active_course_id
        and active_course_id != course_id
    )


def _course_entry_access_projection(
    *,
    course_id: str,
    required_source: str | None,
    enrollment: Mapping[str, Any] | None,
    intro_drip_state: Mapping[str, Any],
    has_locked_required_lessons: bool,
    has_request_user: bool,
    sellable_course: bool,
) -> tuple[schemas.CourseEntryAccess, bool]:
    is_intro = required_source == _COURSE_ENROLLMENT_SOURCE_INTRO
    is_premium = required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE
    is_enrolled = enrollment is not None
    active_intro_drip_other_course = _course_entry_active_intro_drip_in_other_course(
        course_id=course_id,
        is_intro=is_intro,
        intro_drip_state=intro_drip_state,
    )
    is_in_drip = bool(
        is_enrolled
        and has_locked_required_lessons
    )
    can_enroll = bool(
        has_request_user
        and is_intro
        and not is_enrolled
        and not active_intro_drip_other_course
    )
    can_purchase = bool(
        has_request_user and is_premium and not is_enrolled and sellable_course
    )
    return (
        schemas.CourseEntryAccess(
            is_enrolled=is_enrolled,
            is_in_drip=is_in_drip,
            is_in_any_intro_drip=bool(intro_drip_state.get("is_in_any_intro_drip")),
            can_enroll=can_enroll,
            can_purchase=can_purchase,
        ),
        active_intro_drip_other_course,
    )


def _course_entry_latest_accessible_lesson(
    lessons: Sequence[schemas.CourseEntryLessonShell],
) -> schemas.CourseEntryNextRecommendedLesson | None:
    accessible_lessons = [
        lesson for lesson in lessons if lesson.availability.can_open is True
    ]
    if not accessible_lessons:
        return None
    latest = max(
        accessible_lessons,
        key=lambda lesson: (lesson.position, str(lesson.id)),
    )
    return schemas.CourseEntryNextRecommendedLesson.model_validate(dict(
        id=latest.id,
        lesson_title=latest.lesson_title,
        position=latest.position,
    ))


def _course_entry_course_end_projection(
    *,
    course_title: str,
    lesson_shells: list[schemas.CourseEntryLessonShell],
    end_state: Mapping[str, Any] | None,
) -> schemas.CourseEntryCourseEnd | None:
    if end_state is None:
        return None
    ended_at = end_state.get("ended_at")
    cause = str(end_state.get("end_cause") or "").strip()
    if ended_at is None or cause not in (
        "opened_final_lesson",
        "final_unlock_timeout",
    ):
        return None

    if cause == "opened_final_lesson":
        heading = text_catalog_service.resolve_course_end_text(
            text_id="course.end.opened.heading",
            message_args={"course_title": course_title},
        )
        # Count required lessons only when describing the learning path.
        required_lesson_count = sum(
            1
            for lesson in lesson_shells
            if lesson.progression.is_optional is not True
        )
        if required_lesson_count == 1:
            body = text_catalog_service.resolve_course_end_text(
                text_id="course.end.opened.body_single_lesson",
                message_args={},
            )
        else:
            body = text_catalog_service.resolve_course_end_text(
                text_id="course.end.opened.body",
                message_args={
                    "lesson_count": text_catalog_service.swedish_count_word_capitalized(
                        required_lesson_count
                    ),
                },
            )
    else:
        heading = text_catalog_service.resolve_course_end_text(
            text_id="course.end.timeout.heading",
            message_args={"course_title": course_title},
        )
        body = text_catalog_service.resolve_course_end_text(
            text_id="course.end.timeout.body",
            message_args={},
        )

    return schemas.CourseEntryCourseEnd.model_validate(dict(
        ended_at=ended_at,
        cause=cause,
        heading=heading,
        body=body,
    ))


def _active_intro_drip_reason_text(intro_drip_state: Mapping[str, Any]) -> str | None:
    course_title = str(intro_drip_state.get("active_course_title") or "").strip()
    if not course_title:
        return None
    available_at = intro_drip_state.get("selection_available_at")
    if isinstance(available_at, datetime) and available_at.tzinfo is not None:
        return text_catalog_service.resolve_intro_selection_lock_text(
            text_id="course.cta.blocked.active_intro_dated",
            message_args={
                "kurs": course_title,
                "datum": format_swedish_date(available_at),
            },
        )
    return text_catalog_service.resolve_intro_selection_lock_text(
        text_id="course.cta.blocked.active_intro_undated",
        message_args={"kurs": course_title},
    )


def _course_entry_cta_projection(
    *,
    required_source: str | None,
    access: schemas.CourseEntryAccess,
    active_intro_drip_other_course: bool,
    next_recommended_lesson: schemas.CourseEntryNextRecommendedLesson | None,
    fallback_continue_lesson: schemas.CourseEntryNextRecommendedLesson | None,
    pricing: schemas.CourseEntryPricing | None,
    has_request_user: bool,
    sellable_course: bool,
    text_bundle: Mapping[str, Any],
    course_ended: bool = False,
    active_intro_drip_reason_text: str | None = None,
) -> schemas.CourseEntryCTA:
    secondary = None
    if (
        access.is_enrolled
        and required_source == _COURSE_ENROLLMENT_SOURCE_INTRO
        and course_ended
    ):
        secondary = schemas.CourseEntrySecondaryCTA(
            text_id=_catalog_text_id(text_bundle, _COURSE_CTA_ENDED_TEXT_ID),
            enabled=True,
            action={"type": "open_intro_selection"},
        )
    continue_lesson = next_recommended_lesson or fallback_continue_lesson
    if access.is_enrolled and continue_lesson is not None:
        return schemas.CourseEntryCTA(
            type="continue",
            label=_catalog_text_id(text_bundle, _COURSE_CTA_CONTINUE_TEXT_ID),
            enabled=True,
            action={
                "type": "lesson",
                "lesson_id": str(continue_lesson.id),
            },
            secondary=secondary,
        )
    if not has_request_user:
        # The anonymous CTA can request identity; only an authenticated
        # projection may authorize enrollment, purchase or lesson access.
        authentication = None
        if required_source == _COURSE_ENROLLMENT_SOURCE_INTRO:
            authentication = schemas.CourseEntryAuthenticationCTA(
                intent="enroll",
                text_id=_catalog_text_id(text_bundle, _COURSE_CTA_ENROLL_TEXT_ID),
            )
        elif required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE and sellable_course:
            authentication = schemas.CourseEntryAuthenticationCTA(
                intent="purchase",
                text_id=_catalog_text_id(text_bundle, _COURSE_CTA_BUY_TEXT_ID),
            )
        return schemas.CourseEntryCTA(
            type="unavailable",
            label=_catalog_text_id(text_bundle, _COURSE_CTA_UNAVAILABLE_TEXT_ID),
            enabled=False,
            reason_code="auth_required",
            authentication=authentication,
            reason_text=None,
            price=pricing.model_dump(mode="json") if pricing is not None else None,
            action=None,
        )
    if required_source == _COURSE_ENROLLMENT_SOURCE_INTRO:
        if active_intro_drip_other_course:
            return schemas.CourseEntryCTA(
                type="blocked",
                label=_catalog_text_id(text_bundle, _COURSE_CTA_UNAVAILABLE_TEXT_ID),
                enabled=False,
                reason_code="active_intro_drip",
                reason_text=active_intro_drip_reason_text,
                price=None,
                action=None,
            )
        if access.can_enroll:
            return schemas.CourseEntryCTA(
                type="enroll",
                label=_catalog_text_id(text_bundle, _COURSE_CTA_ENROLL_TEXT_ID),
                enabled=True,
                action={"type": "enroll"},
            )
    if required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE:
        if access.can_purchase:
            return schemas.CourseEntryCTA(
                type="buy",
                label=_catalog_text_id(text_bundle, _COURSE_CTA_BUY_TEXT_ID),
                enabled=True,
                price=pricing.model_dump(mode="json") if pricing is not None else None,
                action={"type": "checkout"},
            )
        return schemas.CourseEntryCTA(
            type="unavailable",
            label=_catalog_text_id(text_bundle, _COURSE_CTA_UNAVAILABLE_TEXT_ID),
            enabled=False,
            reason_code="premium_unavailable",
            reason_text=None,
            price=pricing.model_dump(mode="json") if pricing is not None else None,
            action=None,
        )
    return schemas.CourseEntryCTA(
        type="unavailable",
        label=_catalog_text_id(text_bundle, _COURSE_CTA_UNAVAILABLE_TEXT_ID),
        enabled=False,
        reason_code="classification_unavailable",
        reason_text=None,
        price=None,
        action=None,
        secondary=secondary,
    )


async def read_course_entry_view_surface(
    course_id_or_slug: str,
    user_id_or_subject: Any | None = None,
    *,
    intro_drip_reader: Any | None = None,
    entry_base_reader: Any | None = None,
    lessons_reader: Any | None = None,
    entry_enrollment_reader: Any | None = None,
    intro_end_state_reader: Any | None = None,
) -> schemas.CourseEntryViewResponse | None:
    if entry_base_reader is not None:
        course = await entry_base_reader(course_id_or_slug)
    else:
        course = await courses_repo.get_course_entry_view_base(course_id_or_slug)
    if course is None:
        return None
    if not _course_is_public_for_learner(course):
        return None
    if course.get("content_ready") is not True:
        return None

    course_id = str(course.get("id") or "").strip()
    if not course_id:
        return None
    user_id = _course_entry_subject_id(user_id_or_subject)
    if lessons_reader is not None:
        lessons = list(await lessons_reader(course_id, user_id))
    else:
        lessons = list(
            await courses_repo.list_course_entry_lessons(
                course_id,
                user_id=user_id,
            )
        )
    if not user_id:
        enrollment = None
    elif entry_enrollment_reader is not None:
        enrollment = await entry_enrollment_reader(user_id, course_id)
    else:
        enrollment = await courses_repo.get_course_entry_enrollment(user_id, course_id)
    if not user_id:
        intro_drip_state: Mapping[str, Any] = {
            "is_in_any_intro_drip": False,
            "active_course_id": None,
        }
    elif intro_drip_reader is not None:
        intro_drip_state = await intro_drip_reader(user_id)
    else:
        intro_drip_state = await courses_repo.get_active_intro_drip_state(user_id)
    required_source = _course_required_enrollment_source(course)
    # steg 7a: has HER course ended? Read THE derivation (V2_0146) — the same
    # verdict the gate and every selection surface consume. Intro-scoped in
    # the repository; None means "not ended", legitimately.
    if (
        user_id is not None
        and enrollment is not None
        and required_source == _COURSE_ENROLLMENT_SOURCE_INTRO
    ):
        if intro_end_state_reader is not None:
            course_end_state = await intro_end_state_reader(user_id, course_id)
        else:
            course_end_state = await courses_repo.get_intro_enrollment_end_state(
                user_id=user_id,
                course_id=course_id,
            )
    else:
        course_end_state = None
    is_premium = required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE
    pricing = _course_entry_pricing_projection(course)
    sellable_course = _course_entry_sellable_course(
        course=course,
        pricing=pricing,
        is_premium=is_premium,
    )
    navigation_state = lesson_progression_navigation_service.build_navigation_state_from_lessons(
        course_id=course_id,
        lessons=lessons,
        enrollment=enrollment,
    )
    (
        lesson_shells,
        next_recommended_lesson,
        current_unlock_position,
        max_lesson_position,
    ) = _course_entry_lesson_projections(
        course_id=course_id,
        lessons=lessons,
        enrollment=enrollment,
        navigation_state=navigation_state,
    )
    access, active_intro_drip_other_course = _course_entry_access_projection(
        course_id=course_id,
        required_source=required_source,
        enrollment=enrollment,
        intro_drip_state=intro_drip_state,
        has_locked_required_lessons=any(
            lesson.availability.can_open is False
            and lesson.progression.is_optional is False
            and lesson.availability.reason_code == "drip"
            for lesson in lesson_shells
        ),
        has_request_user=user_id is not None,
        sellable_course=sellable_course,
    )
    course_end = _course_entry_course_end_projection(
        course_title=str(course.get("title") or ""),
        lesson_shells=lesson_shells,
        end_state=course_end_state,
    )
    cta_text_bundle = get_course_cta_text_bundle()
    cta = _course_entry_cta_projection(
        required_source=required_source,
        access=access,
        active_intro_drip_other_course=active_intro_drip_other_course,
        next_recommended_lesson=next_recommended_lesson,
        fallback_continue_lesson=_course_entry_latest_accessible_lesson(
            lesson_shells,
        ),
        pricing=pricing,
        has_request_user=user_id is not None,
        sellable_course=sellable_course,
        text_bundle=cta_text_bundle,
        course_ended=course_end is not None,
        active_intro_drip_reason_text=(
            _active_intro_drip_reason_text(intro_drip_state)
            if active_intro_drip_other_course
            else None
        ),
    )
    cover = await _course_entry_cover_projection(course)
    from . import teacher_identity_service

    teacher_identity = await teacher_identity_service.get_compact_public_projection(
        course.get("teacher_id")
    )
    price_amount_cents = _course_entry_price_amount(course.get("price_amount_cents"))
    price_currency = _normalized_price_currency(course.get("price_currency"))
    formatted_price = pricing.formatted_price if pricing is not None else None
    return schemas.CourseEntryViewResponse(
        course=schemas.CourseEntryCourse.model_validate(dict(
            id=course_id,
            slug=str(course.get("slug") or ""),
            title=str(course.get("title") or ""),
            description=course.get("description"),
            cover=cover,
            required_enrollment_source=required_source,
            is_premium=is_premium,
            price_amount_cents=price_amount_cents,
            price_currency=price_currency,
            formatted_price=formatted_price,
            sellable=bool(course.get("sellable")),
            teacher_identity=teacher_identity,
        )),
        lessons=lesson_shells,
        access=access,
        cta=cta,
        pricing=pricing,
        next_recommended_lesson=next_recommended_lesson,
        course_end=course_end,
        assessment_rows_available=course.get("assessment_rows_available") is True,
    )


def _course_entry_summary_cover_projection(
    cover: schemas.CourseEntryCover | None,
) -> schemas.CourseEntrySummaryCover | None:
    if cover is None:
        return None
    return schemas.CourseEntrySummaryCover(
        url=cover.url,
        alt=cover.alt,
    )


def _course_entry_summary_continue_lesson(
    entry_view: schemas.CourseEntryViewResponse,
) -> schemas.CourseEntryLessonShell | None:
    cta_action = entry_view.cta.action
    if entry_view.cta.type != "continue" or not isinstance(cta_action, Mapping):
        return None
    if str(cta_action.get("type") or "").strip() != "lesson":
        return None
    target_lesson_id = str(cta_action.get("lesson_id") or "").strip()
    if not target_lesson_id:
        return None
    for lesson in entry_view.lessons:
        if str(lesson.id) == target_lesson_id:
            return lesson
    return None


def _course_entry_summary_lesson_label(
    lesson: schemas.CourseEntryLessonShell,
) -> str | None:
    try:
        position = int(lesson.position)
    except (TypeError, ValueError):
        return None
    if position <= 0:
        return None
    if position == 1:
        return "Introduktion"
    return f"Steg {position - 1}"


def _course_entry_summary_cta_projection(
    entry_view: schemas.CourseEntryViewResponse,
) -> schemas.CourseEntrySummaryCTA | None:
    if entry_view.cta.enabled is not True:
        return None
    course_slug = str(entry_view.course.slug or "").strip()
    if not course_slug:
        return None
    text_bundle = get_course_cta_text_bundle()
    label = _catalog_text_value(text_bundle, entry_view.cta.label)
    return schemas.CourseEntrySummaryCTA(
        label=label,
        reason_code=entry_view.cta.reason_code,
        reason_text=entry_view.cta.reason_text,
        action=schemas.CourseEntrySummaryCTAAction(
            route=f"/course/{quote(course_slug, safe='')}",
            course_id=entry_view.course.id,
            course_slug=course_slug,
        ),
    )


def _course_entry_summary_last_openable_lesson(
    entry_view: schemas.CourseEntryViewResponse,
) -> schemas.CourseEntryLessonShell | None:
    for lesson in reversed(entry_view.lessons):
        if lesson.availability.can_open:
            return lesson
    return None


async def read_course_entry_summary(
    course_id_or_slug: str,
    user_id_or_subject: Any | None = None,
    *,
    intro_drip_reader: Any | None = None,
    entry_base_reader: Any | None = None,
    lessons_reader: Any | None = None,
    entry_enrollment_reader: Any | None = None,
    intro_end_state_reader: Any | None = None,
) -> schemas.CourseEntrySummary | None:
    entry_view = await read_course_entry_view_surface(
        course_id_or_slug,
        user_id_or_subject,
        intro_drip_reader=intro_drip_reader,
        entry_base_reader=entry_base_reader,
        lessons_reader=lessons_reader,
        entry_enrollment_reader=entry_enrollment_reader,
        intro_end_state_reader=intro_end_state_reader,
    )
    if entry_view is None:
        return None
    lesson = _course_entry_summary_continue_lesson(entry_view)
    if lesson is None and entry_view.course_end is not None:
        # steg 7a: an ENDED course has no continue target — its CTA is the
        # guidance forward — but the course is still hers and must keep
        # fronting her classroom card. The closure texts promise the learner
        # that the classroom and course material remain; a summary that fails
        # closed here would silently break that promise (found as a real
        # classroom-access denial, not hypothetically). The summary lesson is
        # the last lesson she can open.
        lesson = _course_entry_summary_last_openable_lesson(entry_view)
    if lesson is None:
        return None
    lesson_label = _course_entry_summary_lesson_label(lesson)
    if lesson_label is None:
        return None
    try:
        cta = _course_entry_summary_cta_projection(entry_view)
    except text_catalog_service.TextCatalogError:
        logger.exception(
            "Course Entry summary failed closed because CTA text was unresolved",
            extra={
                "course_id": str(entry_view.course.id),
                "course_slug": entry_view.course.slug,
            },
        )
        return None
    if cta is None:
        return None
    return schemas.CourseEntrySummary(
        cover=_course_entry_summary_cover_projection(entry_view.course.cover),
        lesson_title=lesson.lesson_title,
        lesson_label=lesson_label,
        cta=cta,
    )


def _lesson_view_lesson_shell(
    shell: Mapping[str, Any],
    *,
    content_document: Mapping[str, Any] | None = None,
) -> schemas.LessonViewLesson:
    return schemas.LessonViewLesson.model_validate(dict(
        id=_lesson_view_string(shell.get("id")),
        course_id=_lesson_view_string(shell.get("course_id")),
        lesson_title=learner_lesson_title(
            shell.get("id"), _lesson_view_string(shell.get("lesson_title"))
        ),
        position=_lesson_view_position(shell.get("position")),
        content_document=dict(content_document)
        if content_document is not None
        else None,
    ))


def _lesson_view_navigation_projection(
    navigation: Mapping[str, Any],
) -> schemas.LessonViewNavigation:
    previous_lesson_id = navigation.get("previous_lesson_id")
    next_lesson_id = navigation.get("next_lesson_id")
    return schemas.LessonViewNavigation.model_validate(dict(
        previous_lesson_id=(
            _lesson_view_string(previous_lesson_id)
            if previous_lesson_id is not None
            else None
        ),
        next_lesson_id=(
            _lesson_view_string(next_lesson_id) if next_lesson_id is not None else None
        ),
    ))


def _lesson_view_access_projection(
    *,
    course_pricing: Mapping[str, Any],
    course_access: Mapping[str, Any],
    lesson_position: int,
    identity_learner_unlocked: bool | None,
    pricing: schemas.LessonViewPricing | None,
    preview: bool,
    has_request_user: bool,
) -> tuple[schemas.LessonViewAccess, schemas.LessonViewProgression]:
    required_source = _course_required_enrollment_source(course_pricing)
    is_premium = required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE
    is_intro = required_source == _COURSE_ENROLLMENT_SOURCE_INTRO
    enrollment = course_access.get("enrollment")
    is_enrolled = bool(enrollment) and not preview
    course_has_access = bool(course_access.get("can_access")) and not preview

    preview_unlocked = bool(preview)
    ordinal_learner_unlocked = _ordinal_lesson_access_result(
        course_access=course_access,
        lesson_position=lesson_position,
    )
    learner_unlocked = bool(
        identity_learner_unlocked
        if identity_learner_unlocked is not None and not preview
        else ordinal_learner_unlocked
    )
    has_access = bool(preview_unlocked or learner_unlocked)
    selection_locked = bool(course_access.get("selection_locked")) and not preview
    drip_locked = bool(
        (course_has_access and not learner_unlocked) or (is_intro and selection_locked)
    )
    can_enroll = bool(
        has_request_user
        and not preview
        and is_intro
        and not is_enrolled
        and not selection_locked
    )
    sellable_course = _lesson_view_sellable_course(
        course_pricing=course_pricing,
        pricing=pricing,
        is_premium=is_premium,
    )
    can_purchase = bool(
        has_request_user and not preview and sellable_course and not course_has_access
    )

    access = schemas.LessonViewAccess(
        has_access=has_access,
        is_enrolled=is_enrolled,
        is_in_drip=drip_locked,
        is_premium=is_premium,
        can_enroll=can_enroll,
        can_purchase=can_purchase,
    )
    if has_access:
        progression = schemas.LessonViewProgression(
            unlocked=True,
            reason="available",
        )
    elif drip_locked:
        progression = schemas.LessonViewProgression(
            unlocked=False,
            reason="drip",
        )
    else:
        progression = schemas.LessonViewProgression(
            unlocked=False,
            reason="no_access",
        )
    return access, progression


def _lesson_view_cta_projection(
    *,
    access: schemas.LessonViewAccess,
    progression: schemas.LessonViewProgression,
    pricing: schemas.LessonViewPricing | None,
    text_bundle: Mapping[str, Any],
) -> schemas.LessonViewCTA | None:
    if access.has_access and not progression.unlocked:
        return schemas.LessonViewCTA(
            type="blocked",
            label=_catalog_text_id(text_bundle, _LESSON_CTA_UNAVAILABLE_TEXT_ID),
            enabled=False,
            reason_code=progression.reason,
            reason_text=None,
            price=None,
            action=None,
        )
    if access.has_access:
        return schemas.LessonViewCTA(
            type="continue",
            label=_catalog_text_id(text_bundle, _LESSON_CTA_CONTINUE_TEXT_ID),
            enabled=True,
            reason_code=None,
            reason_text=None,
            price=None,
            action={"type": "continue"},
        )
    if access.can_enroll:
        return schemas.LessonViewCTA(
            type="enroll",
            label=_catalog_text_id(text_bundle, _LESSON_CTA_START_TEXT_ID),
            enabled=True,
            reason_code=None,
            reason_text=None,
            price=None,
            action={"type": "enroll"},
        )
    if access.can_purchase:
        return schemas.LessonViewCTA(
            type="buy",
            label=_catalog_text_id(text_bundle, _LESSON_CTA_BUY_TEXT_ID),
            enabled=True,
            reason_code=None,
            reason_text=None,
            price=pricing.model_dump(mode="json") if pricing is not None else None,
            action={"type": "purchase"},
        )
    if progression.reason == "drip":
        return schemas.LessonViewCTA(
            type="blocked",
            label=_catalog_text_id(text_bundle, _LESSON_CTA_UNAVAILABLE_TEXT_ID),
            enabled=False,
            reason_code="drip",
            reason_text=None,
            price=None,
            action=None,
        )
    return schemas.LessonViewCTA(
        type="unavailable",
        label=_catalog_text_id(text_bundle, _LESSON_CTA_UNAVAILABLE_TEXT_ID),
        enabled=False,
        reason_code="no_access",
        reason_text=None,
        price=pricing.model_dump(mode="json")
        if access.is_premium and pricing
        else None,
        action=None,
    )


def _lesson_view_media_item(row: Mapping[str, Any]) -> schemas.LessonViewMediaItem:
    media_payload = row.get("media")
    if not isinstance(media_payload, Mapping):
        raise _canonical_lesson_surface_unavailable()

    media_id = _lesson_view_string(media_payload.get("media_id"))
    media_state = _normalized_surface_media_state(
        media_payload.get("state") or row.get("state")
    )
    resolved_url = str(media_payload.get("resolved_url") or "").strip()
    if not resolved_url:
        raise _canonical_lesson_surface_unavailable()
    media_type = _normalized_surface_media_type(row.get("media_type"))
    display_orientation = (
        _normalized_lesson_video_display_orientation(row.get("display_orientation"))
        if media_type == "video"
        else None
    )

    return schemas.LessonViewMediaItem.model_validate(dict(
        lesson_media_id=_lesson_view_string(
            row.get("lesson_media_id") or row.get("id")
        ),
        position=_lesson_view_position(row.get("position")),
        media_type=media_type,
        display_orientation=display_orientation,
        media=schemas.LessonViewMedia(
            media_id=media_id,
            state=media_state,
            resolved_url=resolved_url,
        ),
    ))


def _lesson_view_exercise_id(row: Mapping[str, Any]) -> str:
    return _lesson_view_string(row.get("exercise_id") or row.get("id"))


def _lesson_view_exercise_item(
    row: Mapping[str, Any],
    *,
    progression: schemas.LessonViewExerciseProgression,
    content_document: Mapping[str, Any] | None = None,
    media: Sequence[schemas.LessonViewExerciseMediaItem] | None = None,
) -> schemas.LessonViewExercise:
    return schemas.LessonViewExercise.model_validate(dict(
        exercise_id=_lesson_view_exercise_id(row),
        lesson_id=_lesson_view_string(row.get("lesson_id")),
        exercise_title=_lesson_view_string(row.get("exercise_title")),
        position=_lesson_view_position(row.get("position")),
        progression=progression,
        content_document=(
            dict(content_document) if content_document is not None else None
        ),
        media=list(media or []),
    ))


def _lesson_view_locked_exercise_reason(
    *,
    access: schemas.LessonViewAccess,
    progression: schemas.LessonViewProgression,
) -> Literal["no_access", "parent_locked"]:
    if progression.reason == "no_access":
        return "no_access"
    return "parent_locked"


def _utc_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        candidate = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            candidate = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if candidate.tzinfo is None:
        return candidate.replace(tzinfo=timezone.utc)
    return candidate.astimezone(timezone.utc)


def _lesson_view_exercise_optional_for_enrollment(
    row: Mapping[str, Any],
    enrollment: Mapping[str, Any] | None,
) -> bool:
    if enrollment is None:
        return False
    exercise_created_at = _utc_datetime(row.get("created_at"))
    enrollment_granted_at = _utc_datetime(enrollment.get("granted_at"))
    if exercise_created_at is None or enrollment_granted_at is None:
        return False
    return exercise_created_at > enrollment_granted_at


def _lesson_view_parent_unlock_at(
    *,
    course_access: Mapping[str, Any],
    parent_unlock_offset_days: int,
) -> datetime | None:
    enrollment = course_access.get("enrollment")
    if not isinstance(enrollment, Mapping):
        return None
    drip_started_at = _utc_datetime(enrollment.get("drip_started_at"))
    if drip_started_at is None:
        return None
    return drip_started_at + timedelta(days=max(parent_unlock_offset_days, 0))


def _lesson_view_exercise_unlocked(
    row: Mapping[str, Any],
    *,
    parent_unlock_at: datetime | None,
    now: datetime,
) -> bool:
    try:
        unlock_offset_days = int(row.get("unlock_offset_days") or 0)
    except (TypeError, ValueError):
        return False
    if unlock_offset_days <= 0:
        return True
    if parent_unlock_at is None:
        return False
    return now >= parent_unlock_at + timedelta(days=unlock_offset_days)


def _exercise_media_resolver_context_value(
    user_context: Mapping[str, Any],
    key: str,
) -> str:
    return _lesson_view_string(user_context.get(key))


def _exercise_media_playback_format(
    *,
    media_type: str,
    playback_format: str,
) -> str | None:
    normalized_type = str(media_type or "").strip().lower()
    normalized_format = str(playback_format or "").strip().lower()
    if normalized_type == "audio" and normalized_format == "mp3":
        return normalized_format
    if normalized_type == "image" and normalized_format in {"jpg", "png"}:
        return normalized_format
    if normalized_type == "document" and normalized_format == "pdf":
        return normalized_format
    return None


async def _resolve_exercise_media_row(
    row: Mapping[str, Any],
    *,
    user_context: Mapping[str, Any],
) -> schemas.LessonViewExerciseMediaItem:
    if not bool(user_context.get("unlocked")):
        raise _canonical_lesson_surface_unavailable()

    exercise_media_id = _lesson_view_string(row.get("exercise_media_id"))
    exercise_id = _lesson_view_string(row.get("exercise_id"))
    lesson_id = _lesson_view_string(row.get("lesson_id"))
    course_id = _lesson_view_string(row.get("course_id"))

    if (
        exercise_id
        != _exercise_media_resolver_context_value(
            user_context,
            "exercise_id",
        )
        or lesson_id
        != _exercise_media_resolver_context_value(
            user_context,
            "lesson_id",
        )
        or course_id
        != _exercise_media_resolver_context_value(
            user_context,
            "course_id",
        )
    ):
        raise _canonical_lesson_surface_unavailable()

    if str(row.get("purpose") or "").strip().lower() != "lesson_exercise_media":
        raise _canonical_lesson_surface_unavailable()
    if str(row.get("asset_exercise_id") or "").strip() != exercise_id:
        raise _canonical_lesson_surface_unavailable()

    media_type = _normalized_surface_media_type(row.get("media_type"))
    if media_type not in _LEARNER_EXERCISE_MEDIA_TYPES:
        raise _canonical_lesson_surface_unavailable()

    media_state = _normalized_surface_media_state(row.get("state"))
    resolved_url: str | None = None

    if media_state == "ready" and media_type in _PLAYABLE_EXERCISE_MEDIA_TYPES:
        playback_object_path = (
            str(row.get("playback_object_path") or "").strip().lstrip("/")
        )
        playback_format = str(row.get("playback_format") or "").strip().lower()
        if playback_object_path and _exercise_media_playback_format(
            media_type=media_type,
            playback_format=playback_format,
        ):
            try:
                storage = storage_service.get_storage_service(
                    storage_service.canonical_source_bucket_for_media_asset(row)
                )
                presigned = await storage.get_presigned_url(
                    playback_object_path,
                    ttl=settings.media_playback_url_ttl_seconds,
                    filename=Path(playback_object_path).name,
                    download=False,
                )
                resolved_url = str(presigned.url or "").strip() or None
            except storage_service.StorageServiceError:
                logger.warning(
                    "EXERCISE_LEARNER_MEDIA_RESOLUTION_FAILED",
                    extra={
                        "exercise_media_id": exercise_media_id,
                    },
                )

    return schemas.LessonViewExerciseMediaItem.model_validate(dict(
        exercise_media_id=exercise_media_id,
        position=_lesson_view_position(row.get("position")),
        media_type=media_type,
        media=schemas.LessonViewMedia(
            media_id=exercise_media_id,
            state=media_state,
            resolved_url=resolved_url,
        ),
    ))


async def resolve_exercise_media(
    exercise_media_id: str,
    user_context: Mapping[str, Any],
) -> schemas.LessonViewExerciseMediaItem | None:
    row = await courses_repo.get_lesson_exercise_media_by_id_for_playback(
        exercise_media_id
    )
    if row is None:
        return None
    return await _resolve_exercise_media_row(row, user_context=user_context)


async def _lesson_view_exercise_media_items(
    *,
    exercise_id: str,
    lesson_id: str,
    course_id: str,
    unlocked: bool,
) -> list[schemas.LessonViewExerciseMediaItem]:
    if not unlocked:
        return []

    rows = [
        dict(row)
        for row in await courses_repo.list_lesson_exercise_media_for_playback(
            exercise_id
        )
    ]
    media: list[schemas.LessonViewExerciseMediaItem] = []
    user_context = {
        "exercise_id": exercise_id,
        "lesson_id": lesson_id,
        "course_id": course_id,
        "unlocked": unlocked,
    }
    for row in rows:
        item = await _resolve_exercise_media_row(row, user_context=user_context)
        media.append(item)
    return media


async def _lesson_view_exercises_projection(
    *,
    lesson_id: str,
    course_id: str,
    access: schemas.LessonViewAccess,
    progression: schemas.LessonViewProgression,
    course_access: Mapping[str, Any],
    preview: bool,
) -> list[schemas.LessonViewExercise]:
    parent_unlocked = bool(access.has_access and progression.unlocked)
    enrollment = course_access.get("enrollment")
    enrollment_row = enrollment if isinstance(enrollment, Mapping) else None
    if not parent_unlocked:
        reason = _lesson_view_locked_exercise_reason(
            access=access,
            progression=progression,
        )
        return [
            _lesson_view_exercise_item(
                row,
                progression=schemas.LessonViewExerciseProgression(
                    unlocked=False,
                    reason=reason,
                    is_optional=_lesson_view_exercise_optional_for_enrollment(
                        row,
                        enrollment_row,
                    ),
                ),
            )
            for row in await courses_repo.list_lesson_exercises(lesson_id)
        ]

    rows = [
        dict(row)
        for row in await courses_repo.list_lesson_view_exercise_content_rows(lesson_id)
    ]
    if not rows:
        return []

    parent_unlock_at: datetime | None = None
    now = datetime.now(timezone.utc)
    if not preview:
        parent_offset_days = (
            await courses_repo.get_lesson_view_parent_unlock_offset_days(
                lesson_id=lesson_id,
                course_id=course_id,
            )
        )
        if parent_offset_days is None:
            raise _canonical_lesson_surface_unavailable()
        parent_unlock_at = _lesson_view_parent_unlock_at(
            course_access=course_access,
            parent_unlock_offset_days=parent_offset_days,
        )

    exercises: list[schemas.LessonViewExercise] = []
    for row in rows:
        row_course_id = str(row.get("course_id") or "").strip()
        if row_course_id and row_course_id != course_id:
            raise _canonical_lesson_surface_unavailable()
        is_optional = _lesson_view_exercise_optional_for_enrollment(
            row,
            enrollment_row,
        )

        unlocked = bool(
            preview
            or _lesson_view_exercise_unlocked(
                row,
                parent_unlock_at=parent_unlock_at,
                now=now,
            )
        )
        if unlocked:
            progression_payload = schemas.LessonViewExerciseProgression(
                unlocked=True,
                reason="available",
                is_optional=is_optional,
            )
            content_document = _canonical_lesson_document(row.get("content_document"))
            media_items = await _lesson_view_exercise_media_items(
                exercise_id=_lesson_view_exercise_id(row),
                lesson_id=_lesson_view_string(row.get("lesson_id")),
                course_id=course_id,
                unlocked=True,
            )
        else:
            progression_payload = schemas.LessonViewExerciseProgression(
                unlocked=False,
                reason="exercise_drip",
                is_optional=is_optional,
            )
            content_document = None
            media_items = []
        exercises.append(
            _lesson_view_exercise_item(
                row,
                progression=progression_payload,
                content_document=content_document,
                media=media_items,
            )
        )
    return exercises


async def _lesson_view_lesson_release_projection(
    *,
    lesson_id: str,
    course_id: str,
    user_id: str,
    course_access: Mapping[str, Any],
    access: schemas.LessonViewAccess,
    progression: schemas.LessonViewProgression,
    preview: bool,
) -> schemas.CourseAccessLessonReleaseProjection | None:
    if preview or not user_id:
        return None
    if not access.is_in_drip or progression.reason != "drip":
        return None
    if not bool(course_access.get("can_access")) or not access.is_enrolled:
        return None
    if _course_access_lesson_release_enrollment_id(course_access) is None:
        return None
    return await read_course_access_lesson_release_projection(
        user_id=user_id,
        course_id=course_id,
        lesson_id=lesson_id,
    )


async def _lesson_view_authorize_preview(
    *,
    course_id: str,
    teacher_id: str | None,
) -> str:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("teacher/studio authorization is required for preview")
    if not await is_course_owner(normalized_teacher_id, course_id):
        raise PermissionError("teacher/studio preview is not authorized")
    return normalized_teacher_id


async def _repair_overdue_lesson_access_safely(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> bool:
    if not user_id:
        return False
    try:
        granted = await courses_repo.repair_overdue_lesson_access(
            user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
        )
    except Exception:
        logger.exception(
            "Read-path lesson access repair failed",
            extra={
                "user_id": user_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
            },
        )
        return False

    if not granted:
        return False

    # WARNING, not INFO, and counted: every one of these is a lesson the drip
    # worker owed and did not deliver. If this number climbs, the worker is
    # failing and the unlock-debt alarm cannot see it — learners browsing drive
    # the debt to zero and make a dead worker look healthy.
    logger.warning(
        "READ_PATH_LESSON_ACCESS_REPAIR",
        extra={
            "user_id": user_id,
            "course_id": course_id,
            "requested_lesson_id": lesson_id,
            "granted_lesson_ids": [row["lesson_id"] for row in granted],
            "granted_lesson_count": len(granted),
            "grant_source": courses_repo.REPAIR_GRANT_SOURCE,
        },
    )
    return True


async def read_lesson_view_surface(
    lesson_id: str,
    *,
    user_id: str | None = None,
    preview: bool = False,
    teacher_id: str | None = None,
) -> schemas.LessonViewResponse | None:
    shell = await courses_repo.get_lesson_view_lesson_shell(
        lesson_id,
        learner_visible_only=not preview,
    )
    if shell is None:
        return None

    lesson_shell = _lesson_view_lesson_shell(shell)
    course_id = str(lesson_shell.course_id)
    navigation_row = await courses_repo.get_lesson_view_navigation(lesson_id)
    if (
        navigation_row is None
        or str(navigation_row.get("course_id") or "") != course_id
    ):
        raise _canonical_lesson_surface_unavailable()
    navigation = _lesson_view_navigation_projection(navigation_row)

    course_pricing = await courses_repo.get_lesson_view_course_pricing(course_id)
    if course_pricing is None:
        raise _canonical_lesson_surface_unavailable()
    pricing = _lesson_view_pricing_projection(course_pricing)

    normalized_user_id = str(user_id or "").strip()
    preview_subject_id: str | None = None
    if preview:
        preview_subject_id = await _lesson_view_authorize_preview(
            course_id=course_id,
            teacher_id=teacher_id,
        )
        course_access: Mapping[str, Any] = {
            "course": None,
            "enrollment": None,
            "required_enrollment_source": _course_required_enrollment_source(
                course_pricing
            ),
            "selection_locked": False,
            "can_access": False,
        }
    else:
        course_access = await read_canonical_course_access(
            normalized_user_id,
            course_id,
        )
        if await _repair_overdue_lesson_access_safely(
            user_id=normalized_user_id,
            course_id=course_id,
            lesson_id=lesson_id,
        ):
            # Re-read so this same response reflects the repair. The learner
            # must not have to reload to see a lesson they were already owed.
            course_access = await read_canonical_course_access(
                normalized_user_id,
                course_id,
            )

    identity_learner_unlocked: bool | None = None
    if not preview and normalized_user_id:
        ordinal_learner_unlocked = _ordinal_lesson_access_result(
            course_access=course_access,
            lesson_position=lesson_shell.position,
        )
        identity_learner_unlocked = bool(
            await _observe_lesson_access_authority_comparison(
                surface="lesson_view_surface",
                user_id=normalized_user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                ordinal_result=ordinal_learner_unlocked,
                course_access_can_access=bool(course_access.get("can_access")),
            )
        )

    access, progression = _lesson_view_access_projection(
        course_pricing=course_pricing,
        course_access=course_access,
        lesson_position=lesson_shell.position,
        identity_learner_unlocked=identity_learner_unlocked,
        pricing=pricing,
        preview=preview,
        has_request_user=bool(normalized_user_id),
    )
    if (
        not preview
        and normalized_user_id
        and access.has_access
        and progression.unlocked
    ):
        navigation_state = (
            await lesson_progression_navigation_service.read_course_navigation_state(
                user_id=normalized_user_id,
                course_id=course_id,
                target_lesson_id=lesson_id,
            )
        )
        if navigation_state.target_progression_safe is not True:
            progression = schemas.LessonViewProgression(
                unlocked=False,
                reason="completion_order_blocked",
            )
    cta_text_bundle = get_course_cta_text_bundle()
    cta = _lesson_view_cta_projection(
        access=access,
        progression=progression,
        pricing=pricing,
        text_bundle=cta_text_bundle,
    )
    exercises = await _lesson_view_exercises_projection(
        lesson_id=lesson_id,
        course_id=course_id,
        access=access,
        progression=progression,
        course_access=course_access,
        preview=preview,
    )
    lesson_release = await _lesson_view_lesson_release_projection(
        lesson_id=lesson_id,
        course_id=course_id,
        user_id=normalized_user_id,
        course_access=course_access,
        access=access,
        progression=progression,
        preview=preview,
    )
    completion = None
    if not preview and normalized_user_id and access.has_access:
        evidence = await lesson_completions_repo.get_lesson_completion(
            user_id=normalized_user_id,
            lesson_id=lesson_id,
        )
        completion = schemas.LessonViewCompletion(
            completed=evidence is not None,
            completed_at=evidence["completed_at"] if evidence is not None else None,
        )

    if not access.has_access or not progression.unlocked:
        return schemas.LessonViewResponse(
            lesson=lesson_shell,
            navigation=navigation,
            access=access,
            cta=cta,
            pricing=pricing,
            progression=progression,
            media=[],
            exercises=exercises,
            lesson_release=lesson_release,
            completion=completion,
        )

    content_user_id = preview_subject_id if preview else normalized_user_id
    if not content_user_id:
        raise _canonical_lesson_surface_unavailable()
    try:
        protected_content = await asyncio.wait_for(
            read_protected_lesson_content_surface(
                lesson_id,
                user_id=content_user_id,
            ),
            timeout=LESSON_VIEW_PROTECTED_CONTENT_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise LessonViewProtectedContentTimeout(
            lesson_id=lesson_id,
            timeout_seconds=LESSON_VIEW_PROTECTED_CONTENT_TIMEOUT_SECONDS,
        ) from exc
    if protected_content is None:
        raise _canonical_lesson_surface_unavailable()
    protected_lesson = protected_content.get("lesson")
    if not isinstance(protected_lesson, Mapping):
        raise _canonical_lesson_surface_unavailable()
    protected_course_id = str(protected_lesson.get("course_id") or "").strip()
    if protected_course_id != course_id:
        raise _canonical_lesson_surface_unavailable()

    content_document = _canonical_lesson_document(
        protected_lesson.get("content_document")
    )
    unlocked_lesson = _lesson_view_lesson_shell(
        protected_lesson,
        content_document=content_document,
    )
    media_rows = protected_content.get("media")
    if not isinstance(media_rows, list):
        raise _canonical_lesson_surface_unavailable()

    return schemas.LessonViewResponse(
        lesson=unlocked_lesson,
        navigation=navigation,
        access=access,
        cta=cta,
        pricing=pricing,
        progression=progression,
        media=[_lesson_view_media_item(row) for row in media_rows],
        exercises=exercises,
        lesson_release=lesson_release,
        completion=completion,
    )


async def fetch_studio_lesson(lesson_id: str) -> dict[str, Any] | None:
    row = await courses_repo.get_studio_lesson(lesson_id)
    return dict(row) if row else None


def _studio_content_media_item(row: Mapping[str, Any]) -> dict[str, Any]:
    media_type = str(row.get("media_type") or "").strip().lower()
    item = {
        "lesson_media_id": row["lesson_media_id"],
        "media_asset_id": row.get("media_asset_id"),
        "position": row["position"],
        "media_type": media_type,
        "state": row["state"],
    }
    if media_type == "video":
        item["display_orientation"] = _normalized_lesson_video_display_orientation(
            row.get("display_orientation")
        )
    return item


async def read_studio_lesson_content(
    lesson_id: str,
    *,
    teacher_id: str,
) -> dict[str, Any] | None:
    row = await courses_repo.get_studio_lesson_content(lesson_id)
    if row is None:
        return None

    course_id = str(row.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")

    content_document = _canonical_lesson_document(row.get("content_document"))
    media_rows = await list_studio_lesson_media(lesson_id)
    body = {
        "lesson_id": row["lesson_id"],
        "content_document": content_document,
        "media": [_studio_content_media_item(item) for item in media_rows],
    }
    return {
        "body": body,
        "etag": build_lesson_content_etag(str(row["lesson_id"]), content_document),
    }


def _studio_lesson_exercise_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "lesson_id": row["lesson_id"],
        "exercise_title": row["exercise_title"],
        "position": row["position"],
        "unlock_offset_days": row["unlock_offset_days"],
    }


async def _exercise_parent_lesson_for_teacher(
    lesson_id: str,
    teacher_id: str,
) -> dict[str, Any] | None:
    lesson = await courses_repo.get_lesson_structure(lesson_id)
    if lesson is None:
        return None
    course_id = str(lesson.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")
    return dict(lesson)


async def _lesson_exercise_for_teacher(
    exercise_id: str,
    teacher_id: str,
) -> dict[str, Any] | None:
    exercise = await courses_repo.get_lesson_exercise(exercise_id)
    if exercise is None:
        return None
    course_id = str(exercise.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")
    return dict(exercise)


async def list_studio_lesson_exercises(
    lesson_id: str,
    *,
    teacher_id: str,
) -> Sequence[dict[str, Any]] | None:
    lesson = await _exercise_parent_lesson_for_teacher(lesson_id, teacher_id)
    if lesson is None:
        return None
    rows = await courses_repo.list_lesson_exercises(str(lesson["id"]))
    return [_studio_lesson_exercise_payload(row) for row in rows]


async def create_lesson_exercise_structure(
    lesson_id: str,
    *,
    exercise_title: str,
    requested_position: int | None = None,
    unlock_offset_days: int,
    teacher_id: str,
) -> dict[str, Any] | None:
    lesson = await _exercise_parent_lesson_for_teacher(lesson_id, teacher_id)
    if lesson is None:
        return None
    try:
        row = await courses_repo.create_lesson_exercise(
            lesson_id=str(lesson["id"]),
            exercise_title=exercise_title,
            position=requested_position,
            unlock_offset_days=unlock_offset_days,
            allow_locked_tail_append=True,
        )
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc
    return _studio_lesson_exercise_payload(row) if row else None


async def update_lesson_exercise_structure(
    exercise_id: str,
    patch: Mapping[str, Any],
    *,
    teacher_id: str,
) -> dict[str, Any] | None:
    current = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if current is None:
        return None
    if "exercise_title" not in patch:
        return _studio_lesson_exercise_payload(current)
    exercise_title = patch["exercise_title"]
    if exercise_title is None:
        raise ValueError("Exercise title is required")
    row = await courses_repo.update_lesson_exercise_title(
        exercise_id,
        str(exercise_title),
    )
    return _studio_lesson_exercise_payload(row) if row else None


async def update_lesson_exercise_timing(
    exercise_id: str,
    *,
    unlock_offset_days: int,
    teacher_id: str,
) -> dict[str, Any] | None:
    current = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if current is None:
        return None
    try:
        row = await courses_repo.update_lesson_exercise_timing(
            exercise_id,
            unlock_offset_days,
        )
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc
    return _studio_lesson_exercise_payload(row) if row else None


async def reorder_lesson_exercises(
    lesson_id: str,
    ordered_exercise_ids: Sequence[str],
    *,
    teacher_id: str,
) -> Sequence[dict[str, Any]] | None:
    lesson = await _exercise_parent_lesson_for_teacher(lesson_id, teacher_id)
    if lesson is None:
        return None

    existing = await courses_repo.list_lesson_exercises(str(lesson["id"]))
    existing_ids = {
        str(row.get("id")).strip()
        for row in existing
        if row.get("id") is not None and str(row.get("id")).strip()
    }
    requested_ids = [
        str(exercise_id).strip()
        for exercise_id in ordered_exercise_ids
        if str(exercise_id).strip()
    ]
    if (
        len(requested_ids) != len(ordered_exercise_ids)
        or len(set(requested_ids)) != len(requested_ids)
        or set(requested_ids) != existing_ids
    ):
        raise ValueError(
            "Reorder payload must include every exercise in the lesson exactly once"
        )

    try:
        rows = await courses_repo.reorder_lesson_exercises(
            str(lesson["id"]),
            requested_ids,
        )
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc
    return [_studio_lesson_exercise_payload(row) for row in rows]


async def delete_lesson_exercise(
    exercise_id: str,
    *,
    teacher_id: str,
) -> bool | None:
    current = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if current is None:
        return None
    try:
        return await courses_repo.delete_lesson_exercise(exercise_id)
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc


def _safe_removal_reason(reason: str | None) -> str:
    normalized = str(reason or "").strip()
    if not normalized:
        raise ValueError("Safe removal reason is required")
    return normalized[:500]


async def correction_remove_lesson(
    lesson_id: str,
    *,
    teacher_id: str,
    reason: str,
) -> dict[str, Any] | None:
    current = await courses_repo.get_studio_lesson(lesson_id)
    if current is None:
        return None
    course_id = str(current.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")
    try:
        return await courses_repo.correction_remove_lesson_immediately(
            lesson_id,
            actor_user_id=teacher_id,
            reason=_safe_removal_reason(reason),
        )
    except courses_repo.SafeRemovalBlockedError as exc:
        raise StudioSafeRemovalBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc


async def correction_remove_lesson_exercise(
    exercise_id: str,
    *,
    teacher_id: str,
    reason: str,
) -> dict[str, Any] | None:
    current = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if current is None:
        return None
    try:
        return await courses_repo.correction_remove_exercise_immediately(
            exercise_id,
            actor_user_id=teacher_id,
            reason=_safe_removal_reason(reason),
        )
    except courses_repo.SafeRemovalBlockedError as exc:
        raise StudioSafeRemovalBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc


async def retire_lesson(
    lesson_id: str,
    *,
    teacher_id: str,
    reason: str,
) -> dict[str, Any] | None:
    current = await courses_repo.get_studio_lesson(lesson_id)
    if current is None:
        return None
    course_id = str(current.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")
    try:
        return await courses_repo.mark_lesson_retired(
            lesson_id,
            actor_user_id=teacher_id,
            reason=_safe_removal_reason(reason),
        )
    except courses_repo.SafeRemovalBlockedError as exc:
        raise StudioSafeRemovalBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc


async def retire_lesson_exercise(
    exercise_id: str,
    *,
    teacher_id: str,
    reason: str,
) -> dict[str, Any] | None:
    """The exercise twin of `retire_lesson`; see LR-J1."""
    current = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if current is None:
        return None
    try:
        return await courses_repo.mark_exercise_retired(
            exercise_id,
            actor_user_id=teacher_id,
            reason=_safe_removal_reason(reason),
        )
    except courses_repo.SafeRemovalBlockedError as exc:
        raise StudioSafeRemovalBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc


async def read_studio_exercise_content(
    exercise_id: str,
    *,
    teacher_id: str,
) -> dict[str, Any] | None:
    row = await courses_repo.get_studio_exercise_content(exercise_id)
    if row is None:
        return None

    course_id = str(row.get("course_id") or "").strip()
    if not await is_course_owner(teacher_id, course_id):
        raise PermissionError("Not course owner")

    content_document = _canonical_lesson_document(row.get("content_document"))
    media_rows = (
        await list_studio_exercise_media(
            exercise_id,
            teacher_id=teacher_id,
            include_resolved=False,
        )
        or []
    )
    body = {
        "exercise_id": row["exercise_id"],
        "content_document": content_document,
        "media": media_rows,
    }
    return {
        "body": body,
        "etag": build_exercise_content_etag(
            str(row["exercise_id"]),
            content_document,
        ),
    }


async def update_exercise_content(
    exercise_id: str,
    *,
    content_document: Mapping[str, Any],
    if_match: str | None,
    teacher_id: str,
) -> dict[str, Any] | None:
    current = await read_studio_exercise_content(
        exercise_id,
        teacher_id=teacher_id,
    )
    if current is None:
        return None

    current_body = current["body"]
    current_etag = current["etag"]
    if not str(if_match or "").strip():
        raise ExerciseContentPreconditionRequired("If-Match is required")
    if not _if_match_contains_etag(if_match, current_etag):
        raise ExerciseContentPreconditionFailed("Exercise content is stale")

    try:
        media_rows = (
            await list_studio_exercise_media(
                exercise_id,
                teacher_id=teacher_id,
                include_resolved=False,
            )
            or []
        )
        canonical_document = lesson_document_validator.validate_lesson_document(
            content_document,
            media_rows=media_rows,
            target_type="exercise",
        )
    except lesson_document_validator.LessonDocumentValidationError as exc:
        logger.warning(
            "EXERCISE_DOCUMENT_VALIDATION_FAILED",
            extra={
                "exercise_id": exercise_id,
                "failure_detail": str(exc),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_LESSON_DOCUMENT_DETAIL,
        ) from exc

    row = await courses_repo.update_exercise_document_if_current(
        exercise_id,
        canonical_document,
        expected_content_document=current_body["content_document"],
    )
    if row is None:
        raise ExerciseContentPreconditionFailed("Exercise content is stale")

    persisted_document = _canonical_lesson_document(row["content_document"])
    updated_body = {
        "exercise_id": row["exercise_id"],
        "content_document": persisted_document,
    }
    return {
        "body": updated_body,
        "etag": build_exercise_content_etag(
            str(row["exercise_id"]),
            persisted_document,
        ),
    }


async def lesson_content_references_lesson_media(
    lesson_id: str,
    lesson_media_id: str,
    teacher_id: str,
) -> bool:
    target_lesson_media_id = str(lesson_media_id or "").strip()
    if not target_lesson_media_id:
        return False

    current = await read_studio_lesson_content(lesson_id, teacher_id=teacher_id)
    if current is None:
        return False

    body = current.get("body")
    if not isinstance(body, Mapping):
        return False
    content_document = body.get("content_document")
    if not isinstance(content_document, Mapping):
        return False

    return target_lesson_media_id in _referenced_lesson_media_ids_from_document(
        content_document
    )


async def exercise_content_references_exercise_media(
    exercise_id: str,
    exercise_media_id: str,
    teacher_id: str,
) -> bool:
    target_exercise_media_id = str(exercise_media_id or "").strip()
    if not target_exercise_media_id:
        return False

    current = await read_studio_exercise_content(exercise_id, teacher_id=teacher_id)
    if current is None:
        return False

    body = current.get("body")
    if not isinstance(body, Mapping):
        return False
    content_document = body.get("content_document")
    if not isinstance(content_document, Mapping):
        return False

    return target_exercise_media_id in _referenced_exercise_media_ids_from_document(
        content_document
    )


async def lesson_course_ids(lesson_id: str) -> tuple[str | None, str | None]:
    return await courses_repo.get_lesson_course_ids(lesson_id)


async def list_lesson_media(
    lesson_id: str,
    *,
    mode: str | None = None,
    user_id: str | None = None,
) -> Sequence[dict[str, Any]]:
    rows = [dict(row) for row in await courses_repo.list_lesson_media(lesson_id)]
    normalized_rows: list[dict[str, Any]] = []
    for row in rows:
        media_type = str(row.get("media_type") or row.get("kind") or "").strip().lower()
        item = {
            "id": row["id"],
            "lesson_id": row["lesson_id"],
            "media_asset_id": row.get("media_asset_id"),
            "position": row["position"],
            "media_type": media_type,
            "kind": media_type,
            "state": row["state"],
            "media": None,
        }
        if media_type == "video":
            item["display_orientation"] = _normalized_lesson_video_display_orientation(
                row.get("display_orientation")
            )
        if "preview_ready" in row:
            item["preview_ready"] = bool(row.get("preview_ready"))
        if "original_name" in row:
            item["original_name"] = row.get("original_name")
        normalized_rows.append(item)

    if mode != "student_render":
        return normalized_rows

    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("user_id is required for student_render lesson media")

    learner_rows: list[dict[str, Any]] = []
    for item in normalized_rows:
        lesson_media_id = str(item["id"])
        resolution = await canonical_media_resolver.resolve_lesson_media(
            lesson_media_id,
            emit_logs=False,
        )
        media_asset_id = str(resolution.media_asset_id or "").strip()
        if (
            not resolution.is_playable
            or resolution.playback_mode != LessonMediaPlaybackMode.PIPELINE_ASSET
            or not media_asset_id
        ):
            learner_rows.append(item)
            continue

        try:
            playback = await lesson_playback_service.resolve_lesson_media_playback(
                lesson_media_id=lesson_media_id,
                user_id=normalized_user_id,
            )
        except HTTPException as exc:
            if exc.status_code == status.HTTP_403_FORBIDDEN:
                raise
            learner_rows.append(item)
            continue
        resolved_url = str(playback.get("resolved_url") or "").strip()
        if not resolved_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Canonical media composition is unavailable",
            )
        item["media"] = {
            "media_id": media_asset_id,
            "state": item["state"],
            "resolved_url": resolved_url,
        }

        learner_rows.append(item)

    return learner_rows


async def list_studio_lesson_media(lesson_id: str) -> Sequence[dict[str, Any]]:
    rows = [
        dict(row) for row in await courses_repo.list_lesson_media_for_studio(lesson_id)
    ]
    return [
        (
            {
                "lesson_media_id": row["lesson_media_id"],
                "lesson_id": row["lesson_id"],
                "media_asset_id": row.get("media_asset_id"),
                "position": row["position"],
                "media_type": row["media_type"],
                "state": row["state"],
                "preview_ready": bool(row.get("preview_ready")),
                "original_name": row.get("original_name"),
            }
            | (
                {
                    "display_orientation": _normalized_lesson_video_display_orientation(
                        row.get("display_orientation")
                    )
                }
                if str(row.get("media_type") or "").strip().lower() == "video"
                else {}
            )
        )
        for row in rows
    ]


def _studio_exercise_media_item(
    row: Mapping[str, Any],
    *,
    media: schemas.ResolvedMedia | None = None,
) -> dict[str, Any]:
    return {
        "exercise_media_id": row["exercise_media_id"],
        "exercise_id": row["exercise_id"],
        "position": row["position"],
        "media_type": row["media_type"],
        "state": row["state"],
        "media": media,
        "preview_ready": bool(row.get("preview_ready")),
        "original_name": row.get("original_name"),
    }


def _exercise_studio_media_format(
    *,
    media_type: str,
    playback_format: str,
) -> str | None:
    normalized_type = str(media_type or "").strip().lower()
    normalized_format = str(playback_format or "").strip().lower()
    if normalized_type == "audio" and normalized_format == "mp3":
        return normalized_format
    if normalized_type == "image" and normalized_format in {"jpg", "png"}:
        return normalized_format
    if normalized_type == "document" and normalized_format == "pdf":
        return normalized_format
    return None


async def resolve_exercise_media_for_studio(
    row: Mapping[str, Any],
) -> schemas.ResolvedMedia | None:
    media_asset_id = str(row.get("media_asset_id") or "").strip()
    if not media_asset_id:
        return None
    state = str(row.get("state") or "").strip().lower()
    if state != "ready":
        return None

    media_type = str(row.get("media_type") or "").strip().lower()
    if media_type == "video":
        return None

    playback_object_path = (
        str(row.get("playback_object_path") or "").strip().lstrip("/")
    )
    playback_format = str(row.get("playback_format") or "").strip().lower()
    if not playback_object_path or not _exercise_studio_media_format(
        media_type=media_type,
        playback_format=playback_format,
    ):
        return None

    try:
        storage = storage_service.get_storage_service(
            storage_service.canonical_source_bucket_for_media_asset(row)
        )
        presigned = await storage.get_presigned_url(
            playback_object_path,
            ttl=settings.media_playback_url_ttl_seconds,
            filename=Path(playback_object_path).name,
            download=False,
        )
    except storage_service.StorageServiceError:
        logger.warning(
            "EXERCISE_STUDIO_MEDIA_RESOLUTION_FAILED",
            extra={
                "exercise_media_id": str(row.get("exercise_media_id") or ""),
                "media_asset_id": media_asset_id,
            },
        )
        return None

    return schemas.ResolvedMedia(
        media_id=UUID(media_asset_id),
        state=state,
        resolved_url=presigned.url,
    )


async def list_studio_exercise_media(
    exercise_id: str,
    *,
    teacher_id: str,
    include_resolved: bool = True,
) -> Sequence[dict[str, Any]] | None:
    exercise = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if exercise is None:
        return None

    rows = [
        dict(row)
        for row in await courses_repo.list_lesson_exercise_media_for_studio(
            str(exercise["id"])
        )
    ]
    items: list[dict[str, Any]] = []
    for row in rows:
        media = (
            await resolve_exercise_media_for_studio(row) if include_resolved else None
        )
        items.append(_studio_exercise_media_item(row, media=media))
    return items


async def create_exercise_media_placement(
    exercise_id: str,
    *,
    media_asset_id: str,
    teacher_id: str,
) -> dict[str, Any] | None:
    exercise = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if exercise is None:
        return None

    media_asset = await media_assets_repo.get_media_asset(media_asset_id)
    if media_asset is None:
        raise ValueError("Media asset not found")
    if str(media_asset.get("purpose") or "").strip().lower() != "lesson_exercise_media":
        raise ValueError("Media asset is not exercise media")
    if str(media_asset.get("exercise_id") or "").strip() != str(exercise["id"]):
        raise ValueError("Media asset is bound to a different exercise")
    asset_lesson_id = str(media_asset.get("lesson_id") or "").strip()
    if asset_lesson_id and asset_lesson_id != str(exercise["lesson_id"]):
        raise ValueError("Media asset is bound to a different lesson")
    asset_course_id = str(media_asset.get("course_id") or "").strip()
    if asset_course_id and asset_course_id != str(exercise["course_id"]):
        raise ValueError("Media asset is bound to a different course")

    asset_state = str(media_asset.get("state") or "").strip().lower()
    if asset_state in {"pending_upload", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset cannot be placed from its current state",
        )
    if asset_state not in {"uploaded", "processing", "ready"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset has an unsupported lifecycle state",
        )
    if await courses_repo.lesson_exercise_media_asset_is_linked(media_asset_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Media asset is already attached to exercise media",
        )

    row = await courses_repo.create_lesson_exercise_media(
        exercise_id=str(exercise["id"]),
        media_asset_id=media_asset_id,
    )
    return _studio_exercise_media_item(row)


async def read_exercise_media_placement(
    exercise_media_id: str,
    *,
    teacher_id: str,
    include_resolved: bool = True,
) -> dict[str, Any] | None:
    row = await courses_repo.get_lesson_exercise_media_by_id_for_studio(
        exercise_media_id
    )
    if row is None:
        return None
    await _lesson_exercise_for_teacher(str(row["exercise_id"]), teacher_id)
    media = await resolve_exercise_media_for_studio(row) if include_resolved else None
    return _studio_exercise_media_item(row, media=media)


async def reorder_exercise_media_placements(
    exercise_id: str,
    ordered_exercise_media_ids: Sequence[str],
    *,
    teacher_id: str,
) -> Sequence[dict[str, Any]] | None:
    exercise = await _lesson_exercise_for_teacher(exercise_id, teacher_id)
    if exercise is None:
        return None

    existing = await courses_repo.list_lesson_exercise_media_for_studio(
        str(exercise["id"])
    )
    existing_ids = {
        str(row.get("exercise_media_id")).strip()
        for row in existing
        if row.get("exercise_media_id") is not None
        and str(row.get("exercise_media_id")).strip()
    }
    requested_ids = [
        str(exercise_media_id).strip()
        for exercise_media_id in ordered_exercise_media_ids
        if str(exercise_media_id).strip()
    ]
    if (
        len(requested_ids) != len(ordered_exercise_media_ids)
        or len(set(requested_ids)) != len(requested_ids)
        or set(requested_ids) != existing_ids
    ):
        raise ValueError(
            "Reorder payload must include every exercise media row exactly once"
        )

    await courses_repo.reorder_lesson_exercise_media(
        str(exercise["id"]),
        requested_ids,
    )
    return await list_studio_exercise_media(
        str(exercise["id"]),
        teacher_id=teacher_id,
        include_resolved=False,
    )


async def delete_exercise_media_placement(
    exercise_media_id: str,
    *,
    teacher_id: str,
) -> bool | None:
    row = await courses_repo.get_lesson_exercise_media_by_id_for_studio(
        exercise_media_id
    )
    if row is None:
        return None
    exercise = await _lesson_exercise_for_teacher(str(row["exercise_id"]), teacher_id)
    if exercise is None:
        return None

    if await exercise_content_references_exercise_media(
        str(exercise["id"]),
        exercise_media_id,
        teacher_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Exercise media is still referenced by exercise content",
        )

    asset_state = str(row.get("state") or "").strip().lower()
    if asset_state not in {"pending_upload", "uploaded", "failed"}:
        if asset_state == "processing":
            detail = "Media asset is still processing and cannot be deleted"
        elif asset_state == "ready":
            detail = "Ready media deletion is handled by media lifecycle cleanup"
        else:
            detail = "Media asset cannot be deleted from its current state"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    deleted = await courses_repo.delete_lesson_exercise_media(
        str(exercise["id"]),
        exercise_media_id,
    )
    if not deleted:
        return None
    await media_cleanup.request_lifecycle_evaluation(
        media_asset_ids=[str(deleted.get("media_asset_id") or "")],
        trigger_source="exercise_placement_delete",
        subject_type="lesson_exercise_media",
        subject_id=exercise_media_id,
    )
    return True


async def list_home_audio_media(
    user_id: str,
    *,
    limit: int = 30,
) -> Sequence[dict[str, Any]]:
    from . import home_audio_service

    return await home_audio_service.list_home_audio_media(user_id, limit=limit)


def _normalize_cover_media_id(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _canonical_course_cover_source_prefix(course_id: str) -> str:
    return (Path("media") / "source" / "cover" / "courses" / course_id).as_posix() + "/"


def _canonical_course_cover_derived_prefix(course_id: str) -> str:
    return (
        Path("media") / "derived" / "cover" / "courses" / course_id
    ).as_posix() + "/"


def _course_cover_asset_course_scope(asset: Mapping[str, Any]) -> str | None:
    metadata_course_id = str(asset.get("course_id") or "").strip()
    if metadata_course_id:
        return metadata_course_id

    original_object_path = (
        str(asset.get("original_object_path") or "").strip().lstrip("/")
    )
    prefix = "media/source/cover/courses/"
    if original_object_path.startswith(prefix):
        suffix = original_object_path[len(prefix) :]
        course_id = suffix.split("/", 1)[0].strip()
        return course_id or None
    return None


def _course_cover_asset_has_ready_output_path(
    asset: Mapping[str, Any],
    *,
    course_id: str,
) -> bool:
    playback_object_path = (
        str(asset.get("playback_object_path") or "").strip().lstrip("/")
    )
    if not playback_object_path:
        return False

    media_id = str(asset.get("id") or "").strip()
    if media_id:
        try:
            if (
                playback_object_path
                == media_paths.build_media_asset_playback_object_path(
                    media_id,
                    ext="jpg",
                )
            ):
                return True
        except ValueError:
            pass

    return playback_object_path.startswith(
        _canonical_course_cover_derived_prefix(course_id)
    )


def _exact_cover_media_id(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        raise ValueError("cover_media_id must be a UUID or null")
    try:
        return str(UUID(normalized))
    except (TypeError, ValueError) as exc:
        raise ValueError("cover_media_id must be a UUID or null") from exc


def _require_course_cover_asset_contract(
    *,
    course_id: str,
    media_id: str,
    asset: Mapping[str, Any] | None,
) -> Mapping[str, Any]:
    if asset is None:
        raise ValueError("cover_media_id does not reference an existing media asset")

    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    state = str(asset.get("state") or "").strip().lower()
    playback_format = str(asset.get("playback_format") or "").strip().lower()
    playback_object_path = (
        str(asset.get("playback_object_path") or "").strip().lstrip("/")
    )

    if media_type != "image":
        raise ValueError("cover_media_id must reference image media")
    if purpose != "course_cover":
        raise ValueError("cover_media_id must reference course cover media")
    if _course_cover_asset_course_scope(asset) != course_id:
        raise ValueError("cover_media_id is not scoped to this course")
    if state != "ready":
        raise ValueError("cover_media_id must reference ready media")
    if not playback_object_path:
        raise ValueError("cover_media_id is missing ready media output")
    if playback_format != "jpg":
        raise ValueError("cover_media_id ready media output must be jpg")
    if not _course_cover_asset_has_ready_output_path(asset, course_id=course_id):
        raise ValueError("cover_media_id ready output is not scoped to this course")

    return asset


def _course_cover_payload_from_ready_asset(
    *,
    media_id: str,
    asset: Mapping[str, Any],
) -> dict[str, Any] | None:
    state = str(asset.get("state") or "").strip().lower()
    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    playback_object_path = str(asset.get("playback_object_path") or "").strip()
    playback_format = str(asset.get("playback_format") or "").strip().lower()
    if (
        state != "ready"
        or media_type != "image"
        or purpose != "course_cover"
        or not playback_object_path
        or playback_format != "jpg"
    ):
        return None
    resolved_url = _resolve_course_cover_delivery_url(playback_object_path)
    if not str(resolved_url or "").strip():
        return None
    return {
        "media_id": media_id,
        "state": "ready",
        "resolved_url": resolved_url,
    }


def _course_cover_local_mode_enabled() -> bool:
    app_env = (
        (
            os.environ.get("APP_ENV")
            or os.environ.get("ENVIRONMENT")
            or os.environ.get("ENV")
            or ""
        )
        .strip()
        .lower()
    )
    return (
        app_env == "local"
        and str(settings.mcp_mode).strip().lower() == "local"
        and not settings.cloud_runtime
    )


def _course_cover_local_relative_path(storage_path: str) -> str | None:
    normalized_path = str(storage_path or "").strip().replace("\\", "/").lstrip("/")
    bucket = str(settings.media_public_bucket or "").strip().strip("/")
    if not normalized_path or not bucket:
        return None
    relative_path = Path(normalized_path)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        return None
    return (Path(bucket) / relative_path).as_posix()


def _course_cover_local_file_path(storage_path: str) -> Path | None:
    relative_path = _course_cover_local_relative_path(storage_path)
    if relative_path is None:
        return None
    media_root = Path(settings.media_root).expanduser().resolve(strict=False)
    candidate = (media_root / relative_path).resolve(strict=False)
    if not str(candidate).startswith(str(media_root)):
        return None
    return candidate


def _local_backend_base_url() -> str | None:
    # Local course-cover delivery only. API_BASE_URL remains a local/frontend
    # compatibility fallback here, not Fly backend runtime authority.
    for key in ("BACKEND_BASE_URL", "API_BASE_URL", "QA_API_BASE_URL", "QA_BASE_URL"):
        value = str(os.environ.get(key) or "").strip().rstrip("/")
        if value:
            return value
    raw_port = str(os.environ.get("PORT") or "8080").strip() or "8080"
    try:
        port = int(raw_port)
    except ValueError:
        return None
    if port <= 0:
        return None
    return f"http://127.0.0.1:{port}"


def _resolve_course_cover_delivery_url(storage_path: str) -> str | None:
    normalized_path = str(storage_path or "").strip()
    if not normalized_path:
        return None

    if _course_cover_local_mode_enabled():
        local_file_path = _course_cover_local_file_path(normalized_path)
        relative_path = _course_cover_local_relative_path(normalized_path)
        if (
            local_file_path is not None
            and relative_path is not None
            and local_file_path.is_file()
        ):
            base_url = _local_backend_base_url()
            if not base_url:
                logger.error(
                    "COURSE_COVER_LOCAL_BASE_URL_MISSING path=%s",
                    normalized_path,
                )
                return None
            return (
                f"{base_url}/community/meditations/audio"
                f"?path={quote(relative_path, safe='/')}"
            )

    try:
        resolved_url = storage_service.get_storage_service(
            settings.media_public_bucket
        ).public_url(normalized_path)
    except storage_service.StorageServiceError:
        return None
    resolved_value = str(resolved_url or "").strip()
    return resolved_value or None


async def _validate_course_cover_assignment(
    *,
    course_id: str,
    cover_media_id: Any,
) -> str | None:
    media_id = _exact_cover_media_id(cover_media_id)
    if media_id is None:
        return None
    asset = await media_assets_repo.get_course_cover_pipeline_asset(media_id)
    ready_asset = _require_course_cover_asset_contract(
        course_id=course_id,
        media_id=media_id,
        asset=asset,
    )
    cover = _course_cover_payload_from_ready_asset(
        media_id=media_id,
        asset=ready_asset,
    )
    if cover is None or cover.get("state") != "ready" or not cover.get("resolved_url"):
        raise ValueError("cover_media_id does not resolve to a renderable cover")
    return media_id


async def _resolve_course_cover_runtime_media(
    *,
    course_id: str,
    media_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    if conn is None:
        runtime_row = await runtime_media_repo.get_course_cover_runtime_media(
            course_id=course_id,
            media_asset_id=media_id,
        )
    else:
        runtime_row = await runtime_media_repo.get_course_cover_runtime_media(
            course_id=course_id,
            media_asset_id=media_id,
            conn=conn,
        )
    if runtime_row is None:
        return None

    asset_state = str(runtime_row.get("state") or "").strip().lower() or "placeholder"
    if asset_state != "ready":
        logger.error(
            "COURSE_COVER_RESOLVED_ASSET_NOT_READY media_id=%s state=%s",
            media_id,
            asset_state,
        )
        return None

    asset_media_type = str(runtime_row.get("media_type") or "").strip().lower()
    asset_purpose = str(runtime_row.get("purpose") or "").strip().lower()
    storage_path = str(runtime_row.get("playback_object_path") or "").strip()
    playback_format = str(runtime_row.get("playback_format") or "").strip().lower()

    if asset_media_type != "image":
        logger.error(
            "COURSE_COVER_RESOLVED_ASSET_INVALID media_id=%s media_type=%s",
            media_id,
            asset_media_type or "<missing>",
        )
        return None

    if asset_purpose != "course_cover":
        logger.error(
            "COURSE_COVER_RESOLVED_ASSET_INVALID_PURPOSE media_id=%s purpose=%s",
            media_id,
            asset_purpose or "<missing>",
        )
        return None

    if not storage_path:
        logger.error(
            "COURSE_COVER_RESOLVED_STORAGE_IDENTITY_MISSING media_id=%s path=%s",
            media_id,
            storage_path or "<missing>",
        )
        return None

    if playback_format != "jpg":
        logger.error(
            "COURSE_COVER_RESOLVED_FORMAT_INVALID media_id=%s playback_format=%s",
            media_id,
            playback_format or "<missing>",
        )
        return None

    resolved_url = _resolve_course_cover_delivery_url(storage_path)
    if not str(resolved_url or "").strip():
        logger.error(
            "COURSE_COVER_RESOLVED_URL_MISSING media_id=%s path=%s",
            media_id,
            storage_path,
        )
        return None
    return {
        "media_id": media_id,
        "state": "ready",
        "resolved_url": resolved_url,
    }


def _course_cover_payload(
    *,
    media_id: str,
    cover: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if cover is None:
        return None
    state = str(cover.get("state") or "").strip().lower()
    resolved_url = str(cover.get("resolved_url") or "").strip()
    if state != "ready" or not resolved_url:
        return None
    return {
        "media_id": media_id,
        "state": "ready",
        "resolved_url": resolved_url,
    }


async def resolve_course_cover(
    *,
    course_id: str | None = None,
    cover_media_id: str | None,
) -> dict[str, Any] | None:
    media_id = _normalize_cover_media_id(cover_media_id)
    exact_course_id = str(course_id or "").strip()
    if media_id is None or not exact_course_id:
        return None

    cover = await _resolve_course_cover_runtime_media(
        course_id=exact_course_id,
        media_id=media_id,
    )
    return _course_cover_payload(media_id=media_id, cover=cover)


async def attach_course_cover_read_contract(
    courses: dict[str, Any] | list[dict[str, Any]] | None,
    *,
    conn: Any | None = None,
) -> None:
    if courses is None:
        return

    rows = [courses] if isinstance(courses, dict) else list(courses)
    if not rows:
        return

    for row in rows:
        strip_legacy_course_cover_output_fields(row)
        media_id = _normalize_cover_media_id(row.get("cover_media_id"))
        if media_id is None:
            row["cover"] = None
            continue
        row["cover"] = _course_cover_payload(
            media_id=media_id,
            cover=await _resolve_course_cover_runtime_media(
                course_id=str(row.get("id") or "").strip(),
                media_id=media_id,
                conn=conn,
            ),
        )


async def create_course(
    payload: dict[str, Any],
    *,
    teacher_id: str | None = None,
) -> dict[str, Any]:
    _reject_legacy_cover_url_write(payload)
    if "group_position" in payload:
        raise ValueError(
            "group_position is not accepted for course create; courses append within the family automatically"
        )
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise ValueError("teacher_id is required")

    _validate_course_drip_configuration(
        drip_enabled=bool(payload["drip_enabled"]),
        drip_interval_days=payload["drip_interval_days"],
    )
    create_payload = dict(payload)
    create_payload.pop("teacher_id", None)
    create_payload["teacher_id"] = normalized_teacher_id
    target_course_group_id = str(create_payload.get("course_group_id") or "").strip()
    if not target_course_group_id:
        raise ValueError("course_group_id is required")
    target_family = await courses_repo.get_course_family(target_course_group_id)
    if target_family is None:
        target_family = await courses_repo.create_course_family(
            teacher_id=normalized_teacher_id,
            family_id=target_course_group_id,
            name=str(create_payload.get("title") or "").strip() or "Course Family",
        )
    if str(target_family["teacher_id"]) != normalized_teacher_id:
        raise PermissionError("Not course family owner")
    if "cover_media_id" in create_payload:
        if create_payload["cover_media_id"] is not None:
            create_payload.setdefault("id", str(uuid4()))
            try:
                create_payload[
                    "cover_media_id"
                ] = await _validate_course_cover_assignment(
                    course_id=str(create_payload["id"]),
                    cover_media_id=create_payload["cover_media_id"],
                )
            except PsycopgError as exc:
                mapped_error = map_course_create_database_error(exc)
                logger.exception(
                    "Course create cover validation database error",
                    extra=_course_create_db_log_context(
                        create_payload,
                        exc,
                        mapped_detail=mapped_error.detail,
                    ),
                )
                raise mapped_error from exc
        else:
            create_payload["cover_media_id"] = None
    try:
        row = await courses_repo.create_course(create_payload)
    except courses_repo.CourseCreateDatabaseError as exc:
        mapped_error = map_course_create_database_error(exc.cause)
        logger.warning(
            "Course create database error mapped",
            extra=_course_create_db_log_context(
                create_payload,
                exc.cause,
                mapped_detail=mapped_error.detail,
                repository_title=exc.title,
                repository_slug=exc.slug,
            ),
        )
        raise mapped_error from exc
    except PsycopgError as exc:
        mapped_error = map_course_create_database_error(exc)
        logger.exception(
            "Course create database error",
            extra=_course_create_db_log_context(
                create_payload,
                exc,
                mapped_detail=mapped_error.detail,
            ),
        )
        raise mapped_error from exc
    course = dict(row)
    return course


def _reject_studio_course_drip_authoring_patch(patch: Mapping[str, Any]) -> None:
    forbidden = sorted(
        field
        for field in (
            "drip_enabled",
            "drip_interval_days",
            "drip_authoring",
            "legacy_uniform",
            "custom_schedule",
            "mode",
        )
        if field in patch
    )
    if forbidden:
        raise ValueError(
            "course drip authoring must use PUT /studio/courses/{course_id}/drip-authoring"
        )


def _normalize_studio_custom_schedule_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    normalized_rows: list[dict[str, Any]] = []
    for row in rows:
        lesson_id = str(row.get("lesson_id") or "").strip()
        if not lesson_id:
            raise ValueError("custom_schedule.rows must include lesson_id")
        try:
            unlock_offset_value = row.get("unlock_offset_days")
            if unlock_offset_value is None:
                raise TypeError("Missing integer value")
            unlock_offset_days = int(unlock_offset_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "custom_schedule.rows must include integer unlock_offset_days"
            ) from exc
        if unlock_offset_days < 0:
            raise ValueError("custom_schedule.rows unlock_offset_days must be >= 0")
        normalized_rows.append(
            {
                "lesson_id": lesson_id,
                "unlock_offset_days": unlock_offset_days,
            }
        )
    return normalized_rows


async def _validate_full_custom_schedule_payload(
    *,
    course_id: str,
    custom_schedule_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    normalized_rows = _normalize_studio_custom_schedule_rows(custom_schedule_rows)
    lessons = [
        dict(row) for row in await courses_repo.list_studio_course_lessons(course_id)
    ]
    lesson_ids_in_order = [str(row["id"]) for row in lessons]
    rows_by_lesson: dict[str, dict[str, Any]] = {}
    for row in normalized_rows:
        lesson_id = str(row["lesson_id"])
        if lesson_id in rows_by_lesson:
            raise ValueError(
                "custom_schedule.rows must reference each course lesson exactly once"
            )
        rows_by_lesson[lesson_id] = row

    if set(rows_by_lesson) != set(lesson_ids_in_order):
        raise ValueError(
            "custom_schedule.rows must reference each course lesson exactly once"
        )

    ordered_rows = [rows_by_lesson[lesson_id] for lesson_id in lesson_ids_in_order]
    if ordered_rows and ordered_rows[0]["unlock_offset_days"] != 0:
        raise ValueError("custom_schedule.rows must start with unlock_offset_days = 0")

    previous_offset_days = -1
    for row in ordered_rows:
        unlock_offset_days = int(row["unlock_offset_days"])
        if unlock_offset_days < previous_offset_days:
            raise ValueError(
                "custom_schedule.rows unlock_offset_days must be nondecreasing by lesson order"
            )
        previous_offset_days = unlock_offset_days

    return ordered_rows


async def _default_new_custom_drip_unlock_offset_days(
    *,
    course_id: str,
    lesson_id: str,
    conn: Any,
) -> int:
    lessons = [
        dict(row)
        for row in await courses_repo.list_studio_course_lessons(course_id, conn=conn)
    ]
    ordered_lesson_ids = [str(row["id"]) for row in lessons]
    try:
        lesson_index = ordered_lesson_ids.index(lesson_id)
    except ValueError as exc:
        raise RuntimeError(
            "created lesson missing from custom drip lesson order"
        ) from exc

    if lesson_index == 0:
        return 0

    custom_schedule_rows = [
        dict(row)
        for row in await courses_repo.list_course_custom_drip_lesson_offsets(
            course_id,
            conn=conn,
        )
    ]
    offset_by_lesson_id = {
        str(row["lesson_id"]): int(row["unlock_offset_days"])
        for row in custom_schedule_rows
    }
    previous_lesson_id = ordered_lesson_ids[lesson_index - 1]
    if previous_lesson_id not in offset_by_lesson_id:
        raise RuntimeError(
            "custom drip schedule row missing for preceding lesson during lesson create"
        )
    return offset_by_lesson_id[previous_lesson_id]


async def update_course(
    course_id: str,
    patch: dict[str, Any],
    *,
    teacher_id: str | None = None,
) -> dict[str, Any] | None:
    _reject_legacy_cover_url_write(patch)
    forbidden_transition_fields = sorted(
        field for field in ("course_group_id", "group_position") if field in patch
    )
    if forbidden_transition_fields:
        raise ValueError(
            "course family cannot change; use the explicit reorder operation for group_position"
        )
    existing_course = await courses_repo.get_course(course_id=course_id)
    if existing_course is None:
        return None
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course owner required")
    if not await courses_repo.is_course_owner(course_id, normalized_teacher_id):
        raise PermissionError("Not course owner")

    patch = dict(patch)
    patch.pop("teacher_id", None)
    _reject_studio_course_drip_authoring_patch(patch)
    if "cover_media_id" in patch:
        patch["cover_media_id"] = await _validate_course_cover_assignment(
            course_id=course_id,
            cover_media_id=patch["cover_media_id"],
        )

    row = await courses_repo.update_course(course_id, patch)
    if row is None:
        return None
    return dict(row)


async def set_studio_course_drip_authoring(
    course_id: str,
    payload: Mapping[str, Any],
    *,
    teacher_id: str | None = None,
) -> dict[str, Any] | None:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course owner required")

    existing_course = await courses_repo.get_course(course_id=course_id)
    if existing_course is None:
        return None
    if not await courses_repo.is_course_owner(course_id, normalized_teacher_id):
        raise PermissionError("Not course owner")

    mode = str(payload.get("mode") or "").strip()
    if mode not in _STUDIO_COURSE_DRIP_MODES:
        raise ValueError("Unsupported studio course drip authoring mode")

    legacy_uniform = payload.get("legacy_uniform")
    custom_schedule = payload.get("custom_schedule")

    legacy_drip_interval_days: int | None = None
    if mode == "legacy_uniform_drip":
        try:
            legacy_drip_interval_days = int(
                cast(Mapping[str, Any], legacy_uniform)["drip_interval_days"]
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                "legacy_uniform.drip_interval_days is required when mode is legacy_uniform_drip"
            ) from exc

    ordered_custom_schedule_rows: list[dict[str, Any]] = []
    if mode == "custom_lesson_offsets":
        custom_schedule_mapping = cast(Mapping[str, Any] | None, custom_schedule)
        raw_custom_schedule_rows = (
            custom_schedule_mapping.get("rows") if custom_schedule_mapping else None
        )
        if not isinstance(raw_custom_schedule_rows, SequenceABC) or isinstance(
            raw_custom_schedule_rows,
            (str, bytes),
        ):
            raise ValueError(
                "custom_schedule.rows is required when mode is custom_lesson_offsets"
            )
        custom_schedule_rows = cast(
            Sequence[Mapping[str, Any]],
            raw_custom_schedule_rows,
        )
        ordered_custom_schedule_rows = await _validate_full_custom_schedule_payload(
            course_id=course_id,
            custom_schedule_rows=custom_schedule_rows,
        )

    try:
        row = await courses_repo.replace_course_drip_authoring(
            course_id,
            mode=mode,
            legacy_drip_interval_days=legacy_drip_interval_days,
            custom_schedule_rows=ordered_custom_schedule_rows,
        )
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc

    if row is None:
        return None
    detail = await fetch_studio_course(course_id)
    if detail is None:
        raise RuntimeError("studio course detail was not returned")
    return detail


async def list_course_families(teacher_id: str | None = None) -> list[dict[str, Any]]:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course family owner required")
    return await courses_repo.list_course_families(normalized_teacher_id)


async def create_course_family(
    *,
    name: str,
    teacher_id: str | None = None,
) -> dict[str, Any]:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course family owner required")
    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("name is required")
    row = await courses_repo.create_course_family(
        teacher_id=normalized_teacher_id,
        name=normalized_name,
    )
    return dict(row)


async def rename_course_family(
    course_family_id: str,
    *,
    name: str,
    teacher_id: str | None = None,
) -> dict[str, Any] | None:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course family owner required")
    normalized_course_family_id = str(course_family_id or "").strip()
    if not normalized_course_family_id:
        raise ValueError("course_family_id is required")
    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("name is required")

    existing_family = await courses_repo.get_course_family(normalized_course_family_id)
    if existing_family is None:
        return None
    if str(existing_family["teacher_id"]) != normalized_teacher_id:
        raise PermissionError("Not course family owner")

    row = await courses_repo.update_course_family_name(
        normalized_course_family_id,
        teacher_id=normalized_teacher_id,
        name=normalized_name,
    )
    return dict(row) if row else None


async def delete_course_family(
    course_family_id: str,
    *,
    teacher_id: str | None = None,
) -> bool:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course family owner required")
    normalized_course_family_id = str(course_family_id or "").strip()
    if not normalized_course_family_id:
        raise ValueError("course_family_id is required")

    existing_family = await courses_repo.get_course_family(normalized_course_family_id)
    if existing_family is None:
        return False
    if str(existing_family["teacher_id"]) != normalized_teacher_id:
        raise PermissionError("Not course family owner")

    course_count = await courses_repo.count_courses_in_family(
        normalized_course_family_id
    )
    if course_count > 0:
        raise ValueError("course family must be empty before deletion")

    deleted = await courses_repo.delete_course_family(
        normalized_course_family_id,
        teacher_id=normalized_teacher_id,
    )
    if deleted:
        return True

    remaining_course_count = await courses_repo.count_courses_in_family(
        normalized_course_family_id
    )
    if remaining_course_count > 0:
        raise ValueError("course family must be empty before deletion")
    return False


async def reorder_course_within_family(
    course_id: str,
    *,
    group_position: int,
    teacher_id: str | None = None,
) -> dict[str, Any] | None:
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_teacher_id:
        raise PermissionError("Course owner required")

    existing_course = await courses_repo.get_course(course_id=course_id)
    if existing_course is None:
        return None
    if not await courses_repo.is_course_owner(course_id, normalized_teacher_id):
        raise PermissionError("Not course owner")

    row = await courses_repo.update_course(
        course_id,
        {"group_position": int(group_position)},
    )
    if row is None:
        return None
    return dict(row)


async def delete_course(course_id: str, teacher_id: str | None = None) -> bool:
    if teacher_id is None:
        raise RuntimeError("Teacher context required")
    target_course_id = str(course_id or "").strip()
    await studio_authority.enforce_teacher_owns_course(
        teacher_id,
        target_course_id,
    )
    try:
        return await courses_repo.delete_course(target_course_id)
    except courses_repo.DestructiveDeleteBlockedError as exc:
        raise StudioDestructiveDeleteBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc
    except (
        psycopg_errors.ForeignKeyViolation,
        psycopg_errors.RestrictViolation,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_COURSE_DELETE_BLOCKED_DETAIL,
        ) from exc


def _publish_validation_error(message: str) -> NoReturn:
    raise ValueError(message)


def _validate_publish_lesson_order(lessons: Sequence[Mapping[str, Any]]) -> None:
    positions: list[int] = []
    for lesson in lessons:
        title = str(lesson.get("lesson_title") or "").strip()
        if not title:
            _publish_validation_error("Lektion saknar titel")
        try:
            lesson_position_value = lesson.get("position")
            if lesson_position_value is None:
                raise TypeError("Missing integer value")
            position = int(lesson_position_value)
        except (TypeError, ValueError):
            _publish_validation_error("Lektionernas ordning är ogiltig")
        if position <= 0:
            _publish_validation_error("Lektionernas ordning är ogiltig")
        positions.append(position)

    expected = list(range(1, len(positions) + 1))
    if sorted(positions) != expected:
        _publish_validation_error("Lektionernas ordning är ogiltig")


def _lesson_document_has_publishable_content(
    content_document: Mapping[str, Any],
) -> bool:
    for block in content_document.get("blocks", []):
        if not isinstance(block, Mapping):
            continue
        block_type = block.get("type")
        if block_type in {"media", "cta"}:
            return True
        if block_type in {"paragraph", "heading"}:
            for child in block.get("children", []):
                if isinstance(child, Mapping) and str(child.get("text") or "").strip():
                    return True
        if block_type in {"bullet_list", "ordered_list"}:
            for item in block.get("items", []):
                if not isinstance(item, Mapping):
                    continue
                for child in item.get("children", []):
                    if (
                        isinstance(child, Mapping)
                        and str(child.get("text") or "").strip()
                    ):
                        return True
    return False


def _referenced_lesson_media_ids_from_document(
    content_document: Mapping[str, Any],
) -> set[str]:
    referenced_ids: set[str] = set()
    for block in content_document.get("blocks", []):
        if not isinstance(block, Mapping):
            continue
        if block.get("type") != "media":
            continue
        lesson_media_id = str(block.get("lesson_media_id") or "").strip()
        if lesson_media_id:
            referenced_ids.add(lesson_media_id)
    return referenced_ids


def _referenced_exercise_media_ids_from_document(
    content_document: Mapping[str, Any],
) -> set[str]:
    referenced_ids: set[str] = set()
    for block in content_document.get("blocks", []):
        if not isinstance(block, Mapping):
            continue
        if block.get("type") != "media":
            continue
        exercise_media_id = str(block.get("exercise_media_id") or "").strip()
        if exercise_media_id:
            referenced_ids.add(exercise_media_id)
    return referenced_ids


async def _validate_referenced_lesson_media_ready(
    *,
    lesson_media_ids: set[str],
    media_rows: Sequence[Mapping[str, Any]],
) -> None:
    if not lesson_media_ids:
        return

    rows_by_id = {
        str(row.get("lesson_media_id") or row.get("id") or "").strip(): row
        for row in media_rows
        if str(row.get("lesson_media_id") or row.get("id") or "").strip()
    }
    for lesson_media_id in lesson_media_ids:
        row = rows_by_id.get(lesson_media_id)
        if row is None:
            _publish_validation_error("Lektionens mediareferenser är ogiltiga")
        state = str(row.get("state") or "").strip().lower()
        if state != "ready":
            _publish_validation_error("Lektionens media är inte redo")

        resolution = await canonical_media_resolver.resolve_lesson_media(
            lesson_media_id,
            emit_logs=False,
        )
        if (
            not resolution.is_playable
            or resolution.playback_mode != LessonMediaPlaybackMode.PIPELINE_ASSET
            or resolution.media_state != "ready"
            or not resolution.media_asset_id
        ):
            _publish_validation_error("Lektionens media är inte redo")
        row_media_asset_id = str(row.get("media_asset_id") or "").strip()
        if not row_media_asset_id or row_media_asset_id != str(
            resolution.media_asset_id
        ):
            _publish_validation_error("Lektionens mediareferenser är ogiltiga")


async def _derive_course_content_ready(course_id: str) -> bool:
    lessons = [
        dict(row) for row in await courses_repo.list_course_publish_lessons(course_id)
    ]
    if not lessons:
        _publish_validation_error("Kursen saknar lektioner")

    _validate_publish_lesson_order(lessons)

    for lesson in lessons:
        lesson_id = str(lesson.get("id") or "").strip()
        if not lesson_id:
            _publish_validation_error("Kursens lektionsstruktur är ogiltig")
        if str(lesson.get("course_id") or "").strip() != course_id:
            _publish_validation_error("Kursens lektionsstruktur är ogiltig")
        if lesson.get("has_content") is not True:
            _publish_validation_error("Lektion saknar innehåll")

        media_rows = list(await list_lesson_media(lesson_id))
        try:
            content_document = lesson_document_validator.validate_lesson_document(
                lesson.get("content_document"),
                media_rows=media_rows,
            )
        except lesson_document_validator.LessonDocumentValidationError as exc:
            raise ValueError("Lektionens mediareferenser är ogiltiga") from exc

        if not _lesson_document_has_publishable_content(content_document):
            _publish_validation_error("Lektion saknar innehåll")
        await _validate_referenced_lesson_media_ready(
            lesson_media_ids=_referenced_lesson_media_ids_from_document(
                content_document
            ),
            media_rows=media_rows,
        )

    return True


async def _validate_course_publish_readiness(
    course: Mapping[str, Any],
    *,
    teacher_id: str,
) -> CoursePublishReadiness:
    course_id = str(course.get("id") or "").strip()
    if not course_id:
        _publish_validation_error("Kursen hittades inte")

    if str(course.get("teacher_id") or "").strip() != teacher_id:
        raise PermissionError("Du saknar behörighet att publicera kursen")
    if not await courses_repo.is_course_owner(course_id, teacher_id):
        raise PermissionError("Du saknar behörighet att publicera kursen")

    title = str(course.get("title") or "").strip()
    if not title:
        _publish_validation_error("Kursen saknar titel")
    slug = str(course.get("slug") or "").strip()
    if not slug:
        _publish_validation_error("Kursen saknar slug")
    existing_slug_course = await courses_repo.get_course(slug=slug)
    if (
        existing_slug_course is not None
        and str(existing_slug_course.get("id") or "").strip() != course_id
    ):
        _publish_validation_error("Kursens slug används redan")

    if not str(course.get("course_group_id") or "").strip():
        _publish_validation_error("Kursens struktur är ogiltig")
    try:
        group_position_value = course.get("group_position")
        if group_position_value is None:
            raise TypeError("Missing integer value")
        group_position = int(group_position_value)
    except (TypeError, ValueError):
        _publish_validation_error("Kursens struktur är ogiltig")
    if group_position < 0:
        _publish_validation_error("Kursens struktur är ogiltig")

    try:
        _validate_course_drip_configuration(
            drip_enabled=bool(course.get("drip_enabled")),
            drip_interval_days=course.get("drip_interval_days"),
        )
    except ValueError as exc:
        raise ValueError("Kursens droppinställningar är ogiltiga") from exc

    cover_media_id = course.get("cover_media_id")
    if cover_media_id is not None:
        try:
            await _validate_course_cover_assignment(
                course_id=course_id,
                cover_media_id=cover_media_id,
            )
        except ValueError as exc:
            raise ValueError("Kursens omslagsbild är ogiltig") from exc

    requires_monetization = group_position >= 1
    amount_cents: int | None = None
    price_currency: str | None = None
    if not requires_monetization:
        try:
            intro_amount_cents = int(course.get("price_amount_cents") or 0)
        except (TypeError, ValueError):
            _publish_validation_error("Introduktionskursen har ogiltigt pris")
        if intro_amount_cents > 0:
            _publish_validation_error("Introduktionskursen far inte ha pris")
    if requires_monetization:
        try:
            amount_cents = int(course.get("price_amount_cents") or 0)
        except (TypeError, ValueError):
            _publish_validation_error("Kursen saknar giltigt pris")
        if amount_cents <= 0:
            _publish_validation_error("Kursen saknar giltigt pris")
        price_currency = _normalized_price_currency(course.get("price_currency"))
        if price_currency is None:
            _publish_validation_error("Kursen saknar giltig valuta")
        try:
            product_key = product_mapping.course_purchase_product_key(course_id)
        except product_mapping.ProductMappingError as exc:
            _publish_validation_error(str(exc))
    else:
        product_key = None

    await _derive_course_content_ready(course_id)
    return CoursePublishReadiness(
        requires_monetization=requires_monetization,
        amount_cents=amount_cents,
        price_currency=price_currency,
        product_key=product_key,
    )


def _validate_publish_stripe_product(
    product: Mapping[str, Any],
    *,
    expected_product_id: str,
    course_id: str,
    teacher_id: str,
) -> None:
    product_id = str(product.get("id") or "").strip()
    if product_id != expected_product_id:
        raise RuntimeError("Course Stripe product mapping is inconsistent")
    if product.get("active") is False:
        raise RuntimeError("Course Stripe product is inactive")

    metadata = product.get("metadata") or {}
    if not isinstance(metadata, Mapping):
        raise RuntimeError("Course Stripe product metadata is invalid")
    if (
        str(metadata.get("course_id") or "").strip() != course_id
        or str(metadata.get("teacher_id") or "").strip() != teacher_id
        or str(metadata.get("type") or "").strip() != "course"
    ):
        raise RuntimeError("Course Stripe product metadata is inconsistent")


def _publish_stripe_price_matches(
    price: Mapping[str, Any],
    *,
    product_id: str,
    amount_cents: int,
    price_currency: str,
) -> bool:
    mapped_product_id = str(price.get("product") or "").strip()
    if mapped_product_id != product_id:
        raise RuntimeError("Course Stripe price mapping is inconsistent")
    unit_amount = price.get("unit_amount")
    currency = str(price.get("currency") or "").strip().lower()
    is_active = bool(price.get("active", True))
    return is_active and unit_amount == amount_cents and currency == price_currency


async def _resolve_publish_stripe_mapping(
    course: Mapping[str, Any],
    *,
    teacher_id: str,
    amount_cents: int,
    price_currency: str,
) -> tuple[str, str]:
    course_id = str(course.get("id") or "").strip()
    product_id = str(course.get("stripe_product_id") or "").strip() or None
    active_price_id = str(course.get("active_stripe_price_id") or "").strip() or None

    _require_stripe_for_course_mapping()

    if active_price_id and not product_id:
        raise RuntimeError("Course Stripe mapping is incomplete")

    if product_id:
        product = await _stripe_retrieve_course_product(product_id)
        _validate_publish_stripe_product(
            product,
            expected_product_id=product_id,
            course_id=course_id,
            teacher_id=teacher_id,
        )
    else:
        product_id = await _stripe_create_course_product(
            course,
            teacher_id=teacher_id,
            idempotency_key=_course_publish_product_idempotency_key(course_id),
        )

    if active_price_id:
        price = await _stripe_retrieve_price(active_price_id)
        if _publish_stripe_price_matches(
            price,
            product_id=product_id,
            amount_cents=amount_cents,
            price_currency=price_currency,
        ):
            return product_id, active_price_id

    price_id = await _stripe_create_course_price(
        product_id=product_id,
        amount_cents=amount_cents,
        price_currency=price_currency,
        idempotency_key=_course_publish_price_idempotency_key(
            course_id=course_id,
            product_id=product_id,
            amount_cents=amount_cents,
            price_currency=price_currency,
        ),
    )
    return product_id, price_id


async def publish_course_authority(
    course_id: str,
    *,
    teacher_id: str | None = None,
    request_id: str | None = None,
) -> CoursePublishOutcome | None:
    normalized_course_id = str(course_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_course_id:
        raise ValueError("Kursen hittades inte")
    if not normalized_teacher_id:
        raise PermissionError("Du saknar behörighet att publicera kursen")

    course = await courses_repo.get_course_publish_subject(normalized_course_id)
    if course is None:
        return None

    readiness = await _validate_course_publish_readiness(
        course,
        teacher_id=normalized_teacher_id,
    )
    already_published = _course_publish_matches_target(course, readiness)
    _log_course_publish_event(
        "COURSE_PUBLISH_VALIDATED",
        course_id=normalized_course_id,
        teacher_id=normalized_teacher_id,
        request_id=request_id,
        phase="validated",
        already_published=already_published,
        stripe_required=readiness.requires_monetization,
    )
    product_id: str | None = None
    price_id: str | None = None
    stripe_mapping_verified = not readiness.requires_monetization
    if readiness.requires_monetization:
        if (
            readiness.amount_cents is None
            or readiness.price_currency is None
            or readiness.product_key is None
        ):
            raise CoursePublishFailure(
                "Kursens betalningsuppgifter är inte tillgängliga.",
                phase="validation_failed",
                error_code="course_publish_validation_failed",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        try:
            product_id, price_id = await _resolve_publish_stripe_mapping(
                course,
                teacher_id=normalized_teacher_id,
                amount_cents=readiness.amount_cents,
                price_currency=readiness.price_currency,
            )
            product_mapping.resolve_course_purchase_mapping_from_values(
                course_id=normalized_course_id,
                stripe_product_id=product_id,
                stripe_price_id=price_id,
                require_stripe=True,
            )
        except product_mapping.ProductMappingError as exc:
            raise CoursePublishFailure(
                "Kursens Stripe-koppling är ogiltig.",
                phase="stripe_failed",
                error_code="course_publish_stripe_mapping_failed",
            ) from exc
        except RuntimeError as exc:
            raise CoursePublishFailure(
                "Kunde inte verifiera kursens Stripe-koppling.",
                phase="stripe_failed",
                error_code="course_publish_stripe_failed",
            ) from exc
        stripe_mapping_verified = True
    _log_course_publish_event(
        "COURSE_PUBLISH_STRIPE_MAPPING_VERIFIED",
        course_id=normalized_course_id,
        teacher_id=normalized_teacher_id,
        request_id=request_id,
        phase="stripe_verified",
        stripe_required=readiness.requires_monetization,
        stripe_product_id=product_id,
        stripe_price_id=price_id,
        mapping_verified=stripe_mapping_verified,
    )
    try:
        updated = await courses_repo.publish_course_state(
            normalized_course_id,
            stripe_product_id=product_id,
            active_stripe_price_id=price_id,
            requires_monetization=readiness.requires_monetization,
        )
    except Exception as exc:
        raise CoursePublishFailure(
            "Kunde inte spara publiceringen.",
            phase="db_failed",
            error_code="course_publish_db_failed",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        ) from exc
    if updated is None:
        raise CoursePublishFailure(
            "Kunde inte spara publiceringen.",
            phase="db_failed",
            error_code="course_publish_db_failed",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    updated_course = dict(updated)
    _log_course_publish_event(
        "COURSE_PUBLISH_DB_COMMITTED",
        course_id=normalized_course_id,
        teacher_id=normalized_teacher_id,
        request_id=request_id,
        phase="db_committed",
        db_committed=True,
        visibility=_course_publish_visibility(updated_course),
        content_ready=updated_course.get("content_ready") is True,
        sellable=bool(updated_course.get("sellable")),
    )
    return CoursePublishOutcome(
        course=updated_course,
        already_published=already_published,
        stripe_required=readiness.requires_monetization,
        stripe_mapping_verified=stripe_mapping_verified,
    )


async def publish_course(
    course_id: str,
    *,
    teacher_id: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any] | None:
    outcome = await publish_course_authority(
        course_id,
        teacher_id=teacher_id,
        request_id=request_id,
    )
    return dict(outcome.course) if outcome is not None else None


async def _create_course_withdrawn_notification(
    *,
    learner_id: UUID,
    course: Mapping[str, Any],
    withdrawn_at: datetime,
    operation_id: str,
    conn: Any,
) -> bool:
    course_id = str(course.get("id") or "").strip()
    course_title = str(course.get("title") or "").strip()
    result = await notification_service.create_notification(
        str(learner_id),
        _COURSE_WITHDRAWN_NOTIFICATION_TYPE,
        {
            "course_id": course_id,
            "course_title": course_title,
            "withdrawn_at": withdrawn_at.isoformat(),
            "operation_id": operation_id,
        },
        _course_set_draft_notification_dedup_key(
            course_id=course_id,
            operation_id=operation_id,
            learner_id=learner_id,
        ),
        conn=conn,
    )
    return bool(result.created)


async def set_intro_course_to_draft_authority(
    course_id: str,
    *,
    teacher_id: str | None = None,
    request_id: str | None = None,
) -> schemas.StudioCourseSetDraftResult | None:
    normalized_course_id = str(course_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    normalized_request_id = str(request_id or "").strip() or str(uuid4())
    if not normalized_course_id:
        raise ValueError("Kursen hittades inte")
    if not normalized_teacher_id:
        raise PermissionError("Du saknar behörighet att sätta kursen som utkast")

    operation_id = course_set_draft_operation_id(
        normalized_course_id,
        normalized_request_id,
    )
    withdrawn_at = datetime.now(timezone.utc)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            course = await courses_repo.get_course(
                course_id=normalized_course_id,
                conn=conn,
            )
            if course is None:
                await conn.rollback()
                return None
            if str(course.get("teacher_id") or "").strip() != normalized_teacher_id:
                raise PermissionError(
                    "Du saknar behörighet att sätta kursen som utkast"
                )

            required_source = _course_required_enrollment_source(course)
            if (
                required_source != _COURSE_ENROLLMENT_SOURCE_INTRO
                or bool(course.get("sellable"))
            ):
                raise CourseSetDraftFailure(
                    "Endast introduktionskurser kan sättas som utkast.",
                    phase="validation_failed",
                    error_code="course_set_draft_intro_required",
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )

            previous_visibility = _course_publish_visibility(course)
            _log_course_set_draft_event(
                "COURSE_SET_DRAFT_VALIDATED",
                course_id=normalized_course_id,
                teacher_id=normalized_teacher_id,
                request_id=normalized_request_id,
                phase="validated",
                previous_visibility=previous_visibility,
                required_enrollment_source=required_source,
                sellable=bool(course.get("sellable")),
            )
            result = await courses_repo.set_intro_course_to_draft_state(
                normalized_course_id,
                teacher_id=normalized_teacher_id,
                request_id=normalized_request_id,
                operation_id=operation_id,
                conn=conn,
            )
            if result is None:
                raise CourseSetDraftFailure(
                    "Kunde inte sätta kursen som utkast.",
                    phase="db_failed",
                    error_code="course_set_draft_db_failed",
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            learner_ids = await courses_repo.list_intro_course_enrolled_learner_ids(
                normalized_course_id,
                conn=conn,
            )
            notification_count = 0
            if result.phase == "drafted":
                for learner_id in learner_ids:
                    created = await _create_course_withdrawn_notification(
                        learner_id=learner_id,
                        course=course,
                        withdrawn_at=withdrawn_at,
                        operation_id=operation_id,
                        conn=conn,
                    )
                    if created:
                        notification_count += 1

            result = result.model_copy(
                update={"notification_count": notification_count},
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _log_course_set_draft_event(
        "COURSE_SET_DRAFT_DB_COMMITTED",
        course_id=normalized_course_id,
        teacher_id=normalized_teacher_id,
        request_id=normalized_request_id,
        phase=result.phase,
        previous_visibility=previous_visibility,
        visibility=result.visibility,
        idempotent_success=result.idempotent_success,
        enrolled_learner_count=len(learner_ids),
        notification_count=result.notification_count,
    )
    return result


async def read_course_publish_status(
    course_id: str,
    *,
    teacher_id: str | None = None,
    request_id: str | None = None,
) -> CoursePublishOutcome | None:
    normalized_course_id = str(course_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    if not normalized_course_id:
        raise ValueError("Kursen hittades inte")
    if not normalized_teacher_id:
        raise PermissionError("Du saknar behörighet att läsa kursstatus")

    course = await courses_repo.get_course_publish_subject(normalized_course_id)
    if course is None:
        return None
    if str(course.get("teacher_id") or "").strip() != normalized_teacher_id:
        raise PermissionError("Du saknar behörighet att läsa kursstatus")
    if not await courses_repo.is_course_owner(
        normalized_course_id,
        normalized_teacher_id,
    ):
        raise PermissionError("Du saknar behörighet att läsa kursstatus")

    required_source = _course_required_enrollment_source(course)
    stripe_required = required_source == _COURSE_ENROLLMENT_SOURCE_PURCHASE
    if not stripe_required and required_source is None:
        stripe_required = _course_requires_stripe_mapping(course)
    mapping_verified = _course_publish_db_mapping_verified(
        course,
        stripe_required=stripe_required,
    )
    _log_course_publish_event(
        "COURSE_PUBLISH_RESPONSE_READY",
        course_id=normalized_course_id,
        teacher_id=normalized_teacher_id,
        request_id=request_id,
        phase="status_read",
        read_only=True,
        db_committed=_course_publish_state_completed(course),
    )
    return CoursePublishOutcome(
        course=dict(course),
        already_published=_course_publish_state_completed(course),
        stripe_required=stripe_required,
        stripe_mapping_verified=mapping_verified,
    )


async def refresh_course_sellability(course_id: str) -> dict[str, Any] | None:
    normalized_course_id = str(course_id or "").strip()
    if not normalized_course_id:
        raise ValueError("course_id is required")

    subject = await courses_repo.get_course_sellability_subject(normalized_course_id)
    if subject is None:
        return None

    target_sellable = _is_course_sellable_subject(subject)
    current_sellable = bool(subject.get("sellable"))
    if current_sellable != target_sellable:
        updated = await courses_repo.update_course_sellability(
            normalized_course_id,
            sellable=target_sellable,
        )
        return dict(updated) if updated is not None else None

    row = await courses_repo.get_course(course_id=normalized_course_id)
    return dict(row) if row else None


async def ensure_course_stripe_mapping(
    course_id: str, teacher_id: str
) -> dict[str, Any]:
    del course_id, teacher_id
    raise RuntimeError("Kursens Stripe-koppling hanteras endast via publicering")


async def create_lesson(*args: Any, **kwargs: Any) -> dict[str, Any]:
    del args, kwargs
    raise RuntimeError(
        "Legacy mixed lesson create is disabled; use separate structure and content surfaces"
    )


async def create_lesson_structure(
    course_id: str,
    *,
    lesson_title: str,
    position: int,
    teacher_id: str | None = None,
) -> dict[str, Any]:
    if teacher_id is None:
        raise RuntimeError("Teacher context required")
    await studio_authority.enforce_teacher_owns_course(
        teacher_id,
        course_id,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await courses_repo.acquire_course_mutation_lock(course_id, conn=conn)
            course = await courses_repo.get_studio_course(course_id, conn=conn)
            if course is None:
                raise RuntimeError("studio course not found")
            lessons = [
                dict(row)
                for row in await courses_repo.list_studio_course_lessons(
                    course_id,
                    conn=conn,
                )
            ]
            if bool(course.get("schedule_locked")):
                max_position = max(
                    (int(row.get("position") or 0) for row in lessons),
                    default=0,
                )
                if int(position) != max_position + 1:
                    raise StudioCourseScheduleLockedError(course_id)

            row = await courses_repo.create_lesson_structure(
                course_id=course_id,
                lesson_title=lesson_title,
                position=position,
                conn=conn,
            )
            # The canonical repository operation writes the lesson and its
            # identity offset together, including enrolled custom courses.
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return dict(row)


async def update_lesson_structure(
    lesson_id: str,
    patch: dict[str, Any],
    *,
    teacher_id: str | None = None,
) -> dict[str, Any] | None:
    if teacher_id is None:
        raise RuntimeError("Teacher context required")
    lesson = await studio_authority._get_lesson_or_404(lesson_id)
    await studio_authority.enforce_teacher_owns_course(
        teacher_id,
        str(lesson["course_id"]),
    )
    structure_patch: dict[str, Any] = {}
    if "lesson_title" in patch:
        structure_patch["lesson_title"] = patch["lesson_title"]
    if "position" in patch:
        structure_patch["position"] = patch["position"]
    try:
        row = await courses_repo.update_lesson_structure(lesson_id, structure_patch)
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc
    return dict(row) if row else None


async def update_lesson_content(
    lesson_id: str,
    *,
    content_document: Mapping[str, Any],
    if_match: str | None,
    teacher_id: str,
) -> dict[str, Any] | None:
    current = await read_studio_lesson_content(
        lesson_id,
        teacher_id=teacher_id,
    )
    if current is None:
        return None

    current_body = current["body"]
    current_etag = current["etag"]
    if not str(if_match or "").strip():
        raise LessonContentPreconditionRequired("If-Match is required")
    if not _if_match_contains_etag(if_match, current_etag):
        raise LessonContentPreconditionFailed("Lesson content is stale")

    media_rows = await list_studio_lesson_media(lesson_id)
    try:
        canonical_document = lesson_document_validator.validate_lesson_document(
            content_document,
            media_rows=media_rows,
        )
    except lesson_document_validator.LessonDocumentValidationError as exc:
        logger.warning(
            "LESSON_DOCUMENT_VALIDATION_FAILED",
            extra={
                "lesson_id": lesson_id,
                "failure_detail": str(exc),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_LESSON_DOCUMENT_DETAIL,
        ) from exc
    row = await courses_repo.update_lesson_document_if_current(
        lesson_id,
        canonical_document,
        expected_content_document=current_body["content_document"],
    )
    if row is None:
        raise LessonContentPreconditionFailed("Lesson content is stale")

    persisted_document = _canonical_lesson_document(row["content_document"])
    updated_body = {
        "lesson_id": row["lesson_id"],
        "content_document": persisted_document,
    }
    return {
        "body": updated_body,
        "etag": build_lesson_content_etag(
            str(row["lesson_id"]),
            persisted_document,
        ),
    }


async def upsert_lesson(
    course_id: str, payload: dict[str, Any]
) -> dict[str, Any] | None:
    del course_id, payload
    raise RuntimeError(
        "Legacy mixed lesson upsert is disabled; use separate structure and content surfaces"
    )


async def reorder_lessons(
    course_id: str,
    ordered_lesson_ids: Sequence[str],
    *,
    teacher_id: str | None = None,
) -> Sequence[dict[str, Any]]:
    if teacher_id is None:
        raise RuntimeError("Teacher context required")
    await studio_authority.enforce_teacher_owns_course(
        teacher_id,
        course_id,
    )
    try:
        return await courses_repo.reorder_lessons(course_id, ordered_lesson_ids)
    except courses_repo.CourseScheduleLockedError as exc:
        raise StudioCourseScheduleLockedError(exc.course_id) from exc


async def delete_lesson(lesson_id: str, teacher_id: str | None = None) -> bool:
    if teacher_id is None:
        raise RuntimeError("Teacher context required")
    lesson = await studio_authority._get_lesson_or_404(lesson_id)
    target_lesson_id = str(lesson["id"]).strip()
    await studio_authority.enforce_teacher_owns_course(
        teacher_id,
        str(lesson["course_id"]),
    )
    media_asset_ids = await courses_repo.list_lesson_media_asset_ids(target_lesson_id)
    try:
        deleted = await courses_repo.delete_lesson(target_lesson_id)
    except courses_repo.DestructiveDeleteBlockedError as exc:
        raise StudioDestructiveDeleteBlockedError(
            target=exc.target,
            target_id=exc.target_id,
            course_id=exc.course_id,
            reason_code=exc.reason_code,
        ) from exc
    if deleted:
        await media_cleanup.request_lifecycle_evaluation(
            media_asset_ids=media_asset_ids,
            trigger_source="lesson_delete",
            subject_type="lesson",
            subject_id=target_lesson_id,
        )
    return deleted


async def is_course_owner(user_id: str, course_id: str) -> bool:
    normalized_user_id = str(user_id or "").strip()
    normalized_course_id = str(course_id or "").strip()
    if not normalized_user_id or not normalized_course_id:
        return False
    return await courses_repo.is_course_owner(normalized_course_id, normalized_user_id)


async def is_course_teacher_or_instructor(user_id: str, course_id: str) -> bool:
    return await is_course_owner(user_id, course_id)


async def is_user_enrolled(user_id: str, course_id: str) -> bool:
    return await courses_repo.is_enrolled(str(user_id), str(course_id))


async def get_course_enrollments_for_courses(
    user_id: str,
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    return await courses_repo.list_course_enrollments_for_courses(
        str(user_id),
        [str(course_id) for course_id in course_ids],
        conn=conn,
    )


async def get_course_enrollment(
    user_id: str,
    course_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    by_course = await get_course_enrollments_for_courses(
        user_id,
        [course_id],
        conn=conn,
    )
    return by_course.get(str(course_id).strip())


def _canonical_course_enrollment_payload(
    enrollment: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if enrollment is None:
        return None
    normalized = dict(enrollment)
    normalized.pop("next_unlock_at", None)
    return normalized


def _canonical_course_state_payload(
    *,
    course: Mapping[str, Any],
    enrollment: Mapping[str, Any] | None,
    required_enrollment_source: str | None,
    is_intro_course: bool,
    selection_locked: bool,
    can_access: bool,
    next_unlock_at: Any | None,
) -> dict[str, Any]:
    access_model = build_course_access_model(course)
    return {
        "course_id": str(course.get("id") or ""),
        "group_position": int(course.get("group_position") or 0),
        "required_enrollment_source": required_enrollment_source,
        "is_intro_course": bool(is_intro_course),
        "selection_locked": bool(selection_locked),
        "enrollable": bool(access_model["enrollable"]),
        "purchasable": bool(access_model["purchasable"]),
        "can_access": bool(can_access),
        "next_unlock_at": next_unlock_at if can_access else None,
        "enrollment": _canonical_course_enrollment_payload(enrollment),
    }


class RoomCourseFacts:

    def __init__(self, *, user_id: str | None) -> None:
        self._user_id = str(user_id or "").strip() or None
        self._courses: dict[str, dict[str, Any]] = {}
        self._enrollments: dict[str, dict[str, Any]] = {}
        self._entry_bases: dict[str, dict[str, Any]] = {}
        self._lessons: dict[str, list[Any]] = {}
        self._entry_enrollments: dict[str, dict[str, Any]] = {}
        self._intro_end_states: dict[str, dict[str, Any]] = {}
        self._access_keys: set[str] = set()
        self._entry_keys: set[str] = set()
        self._intro_end_state_keys: set[str] = set()

    async def prefetch_access(self, course_ids: Sequence[str]) -> None:
        keys = [str(course_id).strip() for course_id in course_ids]
        keys = [key for key in keys if key]
        self._access_keys = set(keys)
        if not keys:
            return
        self._courses = await fetch_courses_by_ids(keys)
        if self._user_id:
            self._enrollments = await get_course_enrollments_for_courses(
                self._user_id,
                keys,
            )

    async def prefetch_entry(self, course_ids: Sequence[str]) -> None:
        keys = [str(course_id).strip() for course_id in course_ids]
        keys = [key for key in keys if key]
        self._entry_keys = set(keys)
        if not keys:
            return
        bases = await courses_repo.list_course_entry_view_bases(keys)
        self._entry_bases = {
            str(base.get("id") or ""): base
            for base in bases
            if str(base.get("id") or "").strip()
        }
        # The three gates `read_course_entry_view_surface` applies before it
        # reads anything else: the base row exists, it is public (the batch's
        # own filter), and its content is ready. A course that fails any of them
        # composes to None there and costs no further read here.
        composable = [
            key
            for key in keys
            if key in self._entry_bases
            and self._entry_bases[key].get("content_ready") is True
        ]
        if not composable:
            return
        self._lessons = await courses_repo.list_course_entry_lessons_for_courses(
            composable,
            user_id=self._user_id,
        )
        if not self._user_id:
            return
        self._entry_enrollments = await courses_repo.list_course_entry_enrollments(
            self._user_id,
            composable,
        )
        intro_keys = [
            key
            for key in composable
            if self._entry_enrollments.get(key) is not None
            and _course_required_enrollment_source(self._entry_bases[key])
            == _COURSE_ENROLLMENT_SOURCE_INTRO
        ]
        self._intro_end_state_keys = set(intro_keys)
        if not intro_keys:
            return
        self._intro_end_states = await courses_repo.list_intro_enrollment_end_states(
            user_id=self._user_id,
            course_ids=intro_keys,
        )

    def _require(self, key: str, prefetched: set[str], fact: str) -> str:
        normalized = str(key).strip()
        if normalized not in prefetched:
            raise RuntimeError(
                f"LLP-006: {fact} was asked for {normalized!r}, which this "
                "request did not prefetch — the batch and the composition have "
                "drifted apart"
            )
        return normalized

    async def course(self, course_id: str) -> dict[str, Any] | None:
        key = self._require(course_id, self._access_keys, "the course row")
        return self._courses.get(key)

    async def enrollment(self, user_id: str, course_id: str) -> dict[str, Any] | None:
        del user_id
        key = self._require(course_id, self._access_keys, "the enrollment")
        return self._enrollments.get(key)

    async def entry_base(self, course_id_or_slug: str) -> dict[str, Any] | None:
        key = self._require(course_id_or_slug, self._entry_keys, "the entry base")
        return self._entry_bases.get(key)

    async def lessons(self, course_id: str, user_id: str | None) -> list[Any]:
        del user_id
        key = self._require(course_id, self._entry_keys, "the lesson list")
        return self._lessons.get(key, [])

    async def entry_enrollment(
        self, user_id: str, course_id: str
    ) -> dict[str, Any] | None:
        del user_id
        key = self._require(course_id, self._entry_keys, "the entry enrollment")
        return self._entry_enrollments.get(key)

    async def intro_end_state(
        self, user_id: str, course_id: str
    ) -> dict[str, Any] | None:
        del user_id
        key = self._require(
            course_id, self._intro_end_state_keys, "the intro end state"
        )
        return self._intro_end_states.get(key)


async def read_canonical_course_access(
    user_id: str,
    course_id: str,
    *,
    conn: Any | None = None,
    selection_lock_reader: Any | None = None,
    course_reader: Any | None = None,
    enrollment_reader: Any | None = None,
) -> dict[str, Any]:
    if course_reader is not None:
        course = await course_reader(course_id)
    elif conn is None:
        course = await fetch_course(course_id=course_id)
    else:
        course = await fetch_course(course_id=course_id, conn=conn)
    normalized_user_id = str(user_id or "").strip()
    if course is None or not normalized_user_id:
        enrollment = None
    elif enrollment_reader is not None:
        enrollment = await enrollment_reader(normalized_user_id, course_id)
    elif conn is None:
        enrollment = await get_course_enrollment(normalized_user_id, course_id)
    else:
        enrollment = await get_course_enrollment(
            normalized_user_id, course_id, conn=conn
        )
    required_enrollment_source = _course_required_enrollment_source(course)
    is_intro_course = required_enrollment_source == _COURSE_ENROLLMENT_SOURCE_INTRO
    selection_locked = False
    if is_intro_course and normalized_user_id:
        if selection_lock_reader is not None:
            # An active explicit introduction applies the lock across teachers.
            lock_state = await selection_lock_reader(
                normalized_user_id, _course_teacher_id(course)
            )
        else:
            lock_state = await intro_selection_state.read_intro_selection_lock(
                user_id=normalized_user_id,
                teacher_id=_course_teacher_id(course),
            )
        selection_locked = bool(lock_state["selection_locked"])
    source_matches = _course_enrollment_source_grants_access(
        enrollment,
        required_enrollment_source,
    )
    learner_visible = _course_is_public_for_learner(course)
    next_unlock_at = (
        enrollment.get("next_unlock_at") if enrollment is not None else None
    )
    return {
        "course": course,
        "enrollment": _canonical_course_enrollment_payload(enrollment),
        "required_enrollment_source": required_enrollment_source,
        "is_intro_course": is_intro_course,
        "selection_locked": selection_locked,
        "can_access": bool(source_matches and learner_visible),
        "next_unlock_at": next_unlock_at
        if source_matches and learner_visible
        else None,
    }


def _course_teacher_id(course: Any) -> str | None:
    """The course's teacher, from app.courses.teacher_id and nowhere else (A-01)."""
    if not isinstance(course, dict):
        return None
    value = str(course.get("teacher_id") or "").strip()
    return value or None


async def read_canonical_course_state(
    user_id: str, course_id: str
) -> dict[str, Any] | None:
    access = await read_canonical_course_access(user_id, course_id)
    course = access["course"]
    if course is None or not _course_is_public_for_learner(course):
        return None
    return _canonical_course_state_payload(
        course=course,
        enrollment=access["enrollment"],
        required_enrollment_source=access["required_enrollment_source"],
        is_intro_course=access["is_intro_course"],
        selection_locked=access["selection_locked"],
        can_access=access["can_access"],
        next_unlock_at=access["next_unlock_at"],
    )


async def read_canonical_lesson_access(
    user_id: str,
    lesson_id: str,
    *,
    conn: Any | None = None,
    include_content: bool = True,
) -> dict[str, Any]:
    # Home needs lesson identity/title/position, while content callers keep
    # their original default. The access authority below is unchanged.
    lesson_kwargs: dict[str, Any] = {}
    if conn is not None:
        lesson_kwargs["conn"] = conn
    if not include_content:
        lesson_kwargs["include_content"] = False
    lesson = await fetch_lesson(lesson_id, **lesson_kwargs)
    if lesson is None:
        return {
            "lesson": None,
            "course": None,
            "enrollment": None,
            "required_enrollment_source": None,
            "current_unlock_position": 0,
            "can_access": False,
        }

    course_id = str(lesson.get("course_id") or "").strip()
    if conn is None:
        course_access = await read_canonical_course_access(user_id, course_id)
    else:
        course_access = await read_canonical_course_access(
            user_id, course_id, conn=conn
        )
    enrollment = course_access["enrollment"]
    current_unlock_position = (
        int(enrollment.get("current_unlock_position") or 0)
        if enrollment is not None
        else 0
    )
    lesson_position = int(lesson.get("position") or 0)
    ordinal_can_access = _ordinal_lesson_access_result(
        course_access=course_access,
        lesson_position=lesson_position,
    )
    can_access = bool(
        await _observe_lesson_access_authority_comparison(
            surface="canonical_lesson_access",
            user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
            ordinal_result=ordinal_can_access,
            course_access_can_access=bool(course_access["can_access"]),
            conn=conn,
        )
    )
    return {
        **course_access,
        "lesson": lesson,
        "current_unlock_position": current_unlock_position,
        "can_access": can_access,
    }


async def can_user_read_course(user_id: str, course: Mapping[str, Any]) -> bool:
    course_id = str(course.get("id") or "").strip()
    if not course_id:
        return False
    access = await read_canonical_course_access(user_id, course_id)
    return bool(access["can_access"])


async def can_user_read_lesson(user_id: str, lesson: Mapping[str, Any]) -> bool:
    lesson_id = str(lesson.get("id") or "").strip()
    if not lesson_id:
        return False
    access = await read_canonical_lesson_access(user_id, lesson_id)
    return bool(access["can_access"])


async def create_intro_course_enrollment(
    *,
    user_id: str,
    course_id: str,
) -> dict[str, Any]:
    normalized_user_id = str(user_id or "").strip()
    course = await fetch_course(course_id=course_id)
    if course is None:
        raise LookupError("course not found")
    if not _course_is_public_for_learner(course):
        raise LookupError("course not found")

    if build_course_access_model(course)["enrollable"] is not True:
        raise PermissionError("purchase enrollment required")

    lock_state = await intro_selection_state.read_intro_selection_lock(
        user_id=normalized_user_id,
        teacher_id=_course_teacher_id(course),
    )
    lock_error = _intro_selection_lock_error(lock_state)
    if lock_error is not None:
        raise lock_error

    try:
        enrollment = await courses_repo.create_course_enrollment(
            user_id=normalized_user_id,
            course_id=str(course_id),
            source=_COURSE_ENROLLMENT_SOURCE_INTRO,
            # Only the learner's explicit enrollment request can write this record.
            enrollment_origin="explicit",
        )
    except PsycopgError as exc:
        mapped = _map_intro_selection_lock_error(exc)
        if mapped is not None:
            raise mapped from exc
        if _is_intro_membership_required_db_error(exc):
            membership = await memberships_repo.get_membership(normalized_user_id)
            raise IntroEnrollmentRequiresActiveMembershipError(
                payment_pending=str((membership or {}).get("status") or "")
                .strip()
                .lower()
                == "past_due",
            ) from exc
        raise
    await intro_transition_milestone_service.evaluate_after_initial_enrollment_safely(
        intro_enrollment_id=str(enrollment["id"]),
        trigger_source="learner_intro_enrollment_initial_access",
    )
    lock_state = await intro_selection_state.read_intro_selection_lock(
        user_id=normalized_user_id,
        teacher_id=_course_teacher_id(course),
    )
    selection_locked = bool(lock_state["selection_locked"])
    return _canonical_course_state_payload(
        course=course,
        enrollment=enrollment,
        required_enrollment_source=_COURSE_ENROLLMENT_SOURCE_INTRO,
        is_intro_course=True,
        selection_locked=selection_locked,
        can_access=True,
        next_unlock_at=enrollment.get("next_unlock_at"),
    )
