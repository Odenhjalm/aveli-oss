from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from ..config import settings
from ..repositories import intro_enrollment_lesson_basis as repo


logger = logging.getLogger(__name__)

MODE_DISABLED = "disabled"
MODE_DRY_RUN = "dry_run"
MODE_WRITE = "write"

BASIS_QUALITY_RUNTIME_ENROLLMENT = "runtime_enrollment"
BASIS_QUALITY_OPERATOR_ACCEPTED_HISTORICAL = "operator_accepted_historical"

OUTCOME_SKIPPED_DISABLED = "skipped_disabled"
OUTCOME_ELIGIBLE_DRY_RUN = "eligible_dry_run"
OUTCOME_CREATED = "created"
OUTCOME_CAPTURE_REPLAYED = "capture_replayed"
OUTCOME_SKIPPED_NON_INTRO_COURSE = "skipped_non_intro_course"
OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT = "skipped_non_intro_enrollment"
OUTCOME_SKIPPED_NO_REQUIRED_LESSONS = "skipped_no_required_lessons"
OUTCOME_FAILED_CONFLICTING_BASIS = "failed_conflicting_basis"
OUTCOME_GENERATOR_ERROR = "generator_error"
OUTCOME_SKIPPED_EXISTING_BASIS = "skipped_existing_basis"
OUTCOME_SKIPPED_NO_INTRO_ENROLLMENT_IN_RESULT = "skipped_no_intro_enrollment_in_result"

_SOURCE_AUTHORITY_VERSION = "intro_enrollment_lesson_basis:v1"
_IDEMPOTENCY_VERSION = "intro_enrollment_lesson_basis:v1"


@dataclass(frozen=True)
class IntroEnrollmentLessonBasisCaptureResult:
    outcome: str
    mode: str
    trigger_source: str
    intro_enrollment_id: str | None = None
    user_id: str | None = None
    intro_course_id: str | None = None
    basis_id: str | None = None
    final_lesson_id: str | None = None
    final_lesson_position: int | None = None
    required_lesson_count: int | None = None
    course_shape_hash: str | None = None
    idempotency_key_hash: str | None = None
    existing_basis_id: str | None = None
    detail: str | None = None

    def log_extra(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None
        }


class IntroEnrollmentLessonBasisCaptureError(RuntimeError):
    def __init__(self, result: IntroEnrollmentLessonBasisCaptureResult):
        super().__init__(result.outcome)
        self.result = result


def _normalized_mode() -> str:
    mode = str(
        getattr(settings, "intro_enrollment_lesson_basis_capture_mode", "")
        or MODE_DISABLED
    ).strip().lower()
    if mode in {MODE_DISABLED, MODE_DRY_RUN, MODE_WRITE}:
        return mode
    return MODE_DISABLED


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.astimezone(timezone.utc).isoformat()
    return str(value)


def _json_safe_payload(payload: Any) -> Any:
    encoded = json.dumps(payload, default=_json_default).encode("utf-8")
    return json.loads(encoded.decode("utf-8"))


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _candidate_value(candidate: Mapping[str, Any], key: str) -> str | None:
    return _text(candidate.get(key))


def _result(
    *,
    outcome: str,
    mode: str,
    trigger_source: str,
    candidate: Mapping[str, Any] | None = None,
    basis_id: str | None = None,
    course_shape_hash: str | None = None,
    idempotency_key_hash: str | None = None,
    detail: str | None = None,
) -> IntroEnrollmentLessonBasisCaptureResult:
    return IntroEnrollmentLessonBasisCaptureResult(
        outcome=outcome,
        mode=mode,
        trigger_source=trigger_source,
        intro_enrollment_id=(
            _candidate_value(candidate, "intro_enrollment_id")
            if candidate is not None
            else None
        ),
        user_id=_candidate_value(candidate, "user_id") if candidate is not None else None,
        intro_course_id=(
            _candidate_value(candidate, "intro_course_id")
            if candidate is not None
            else None
        ),
        basis_id=basis_id,
        final_lesson_id=(
            _candidate_value(candidate, "final_lesson_id")
            if candidate is not None
            else None
        ),
        final_lesson_position=(
            int(candidate["final_lesson_position"])
            if candidate is not None
            and candidate.get("final_lesson_position") is not None
            else None
        ),
        required_lesson_count=(
            int(candidate["active_required_lesson_count"])
            if candidate is not None
            and candidate.get("active_required_lesson_count") is not None
            else None
        ),
        course_shape_hash=course_shape_hash,
        idempotency_key_hash=idempotency_key_hash,
        existing_basis_id=(
            _candidate_value(candidate, "existing_basis_id")
            if candidate is not None
            else None
        ),
        detail=detail,
    )


def _log_result(result: IntroEnrollmentLessonBasisCaptureResult) -> None:
    level = (
        logging.ERROR
        if result.outcome in {OUTCOME_GENERATOR_ERROR, OUTCOME_FAILED_CONFLICTING_BASIS}
        else logging.INFO
    )
    logger.log(
        level,
        "INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE",
        extra=result.log_extra(),
    )


def _raise_write_failure(result: IntroEnrollmentLessonBasisCaptureResult) -> None:
    if result.mode == MODE_WRITE:
        raise IntroEnrollmentLessonBasisCaptureError(result)


def _normalize_required_lessons(candidate: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_lessons = candidate.get("required_lessons")
    if not isinstance(raw_lessons, list):
        return []
    normalized: list[dict[str, Any]] = []
    for lesson in raw_lessons:
        if not isinstance(lesson, Mapping):
            continue
        lesson_id = _text(lesson.get("lesson_id"))
        if lesson_id is None:
            continue
        raw_position = lesson.get("position")
        if raw_position is None:
            continue
        try:
            position = int(raw_position)
        except (TypeError, ValueError):
            continue
        normalized.append(
            {
                "lesson_id": lesson_id,
                "position": position,
                "lesson_title": lesson.get("lesson_title"),
                "created_at": lesson.get("created_at"),
            }
        )
    return _json_safe_payload(normalized)


def _build_basis_payload(
    *,
    candidate: Mapping[str, Any],
    trigger_source: str,
    basis_quality: str = BASIS_QUALITY_RUNTIME_ENROLLMENT,
) -> dict[str, Any]:

    required_lesson_snapshot = _normalize_required_lessons(candidate)
    final_lesson_id = str(candidate["final_lesson_id"])
    final_lesson_position = int(candidate["final_lesson_position"])
    final_lesson_identity_snapshot = _json_safe_payload(
        {
            "lesson_id": final_lesson_id,
            "position": final_lesson_position,
            "lesson_title": candidate.get("final_lesson_title"),
            "created_at": candidate.get("final_lesson_created_at"),
        }
    )
    ordered_required_lesson_ids = [
        str(lesson["lesson_id"]) for lesson in required_lesson_snapshot
    ]
    course_shape_hash = _canonical_hash(
        {
            "source_authority_version": _SOURCE_AUTHORITY_VERSION,
            "intro_course_id": str(candidate["intro_course_id"]),
            "required_lesson_snapshot": required_lesson_snapshot,
            "final_lesson_identity_snapshot": final_lesson_identity_snapshot,
        }
    )
    idempotency_key_hash = _canonical_hash(
        {
            "idempotency_version": _IDEMPOTENCY_VERSION,
            "user_id": str(candidate["user_id"]),
            "intro_enrollment_id": str(candidate["intro_enrollment_id"]),
            "intro_course_id": str(candidate["intro_course_id"]),
            "final_lesson_id": final_lesson_id,
            "course_shape_hash": course_shape_hash,
        }
    )
    source_evidence_snapshot = _json_safe_payload(
        {
            "source_authority": "intro_enrollment_lesson_basis",
            "source_authority_version": _SOURCE_AUTHORITY_VERSION,
            "trigger_source": trigger_source,
            "source_table": "app.course_enrollments",
            "lesson_shape_rule": "active_lessons_created_by_enrollment_time",
            "intro_enrollment_id": str(candidate["intro_enrollment_id"]),
            "intro_course_id": str(candidate["intro_course_id"]),
            "enrollment_source": candidate.get("enrollment_source"),
            "required_enrollment_source": candidate.get("required_enrollment_source"),
            "enrollment_granted_at": candidate.get("enrollment_granted_at"),
            "active_required_lesson_count": candidate.get(
                "active_required_lesson_count"
            ),
        }
    )
    return {
        "basis_id": str(uuid4()),
        "user_id": str(candidate["user_id"]),
        "intro_enrollment_id": str(candidate["intro_enrollment_id"]),
        "intro_course_id": str(candidate["intro_course_id"]),
        "enrollment_granted_at": candidate["enrollment_granted_at"],
        "ordered_required_lesson_ids": ordered_required_lesson_ids,
        "final_lesson_id": final_lesson_id,
        "final_lesson_position": final_lesson_position,
        "final_lesson_identity_snapshot": final_lesson_identity_snapshot,
        "required_lesson_snapshot": required_lesson_snapshot,
        "course_shape_hash": course_shape_hash,
        "source_authority_version": _SOURCE_AUTHORITY_VERSION,
        "basis_quality": basis_quality,
        "idempotency_key_hash": idempotency_key_hash,
        "source_evidence_snapshot": source_evidence_snapshot,
        "event_metadata": _json_safe_payload(
            {
                "trigger_source": trigger_source,
                "source_authority_version": _SOURCE_AUTHORITY_VERSION,
                "basis_quality": basis_quality,
                "idempotency_key_hash": idempotency_key_hash,
                "course_shape_hash": course_shape_hash,
            }
        ),
    }


def _validate_candidate(
    *,
    candidate: Mapping[str, Any] | None,
    mode: str,
    trigger_source: str,
) -> IntroEnrollmentLessonBasisCaptureResult | None:
    if candidate is None:
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT,
            mode=mode,
            trigger_source=trigger_source,
            detail="enrollment_missing",
        )
        _log_result(result)
        return result
    if candidate.get("required_enrollment_source") != "intro":
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_COURSE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
        )
        _log_result(result)
        return result
    if candidate.get("enrollment_source") != "intro":
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
        )
        _log_result(result)
        return result
    if int(candidate.get("active_required_lesson_count") or 0) <= 0:
        result = _result(
            outcome=OUTCOME_SKIPPED_NO_REQUIRED_LESSONS,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            detail="active_required_lesson_set_empty",
        )
        _log_result(result)
        _raise_write_failure(result)
        return result
    if int(candidate.get("retired_pre_enrollment_lesson_count") or 0) > 0:
        result = _result(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            detail="active_lesson_shape_conflicts_with_position_access_authority",
        )
        _log_result(result)
        _raise_write_failure(result)
        return result
    return None


async def capture_after_intro_enrollment(
    *,
    intro_enrollment_id: str,
    trigger_source: str,
    conn: Any | None = None,
) -> IntroEnrollmentLessonBasisCaptureResult:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        result = IntroEnrollmentLessonBasisCaptureResult(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
        )
        _log_result(result)
        return result

    candidate = await repo.load_capture_candidate(
        intro_enrollment_id=intro_enrollment_id,
        conn=conn,
    )
    validation_result = _validate_candidate(
        candidate=candidate,
        mode=mode,
        trigger_source=trigger_source,
    )
    if validation_result is not None:
        return validation_result
    assert candidate is not None

    payload = _build_basis_payload(
        candidate=candidate,
        trigger_source=trigger_source,
    )
    existing_basis_id = _candidate_value(candidate, "existing_basis_id")
    if existing_basis_id is not None:
        if (
            _candidate_value(candidate, "existing_idempotency_key_hash")
            == payload["idempotency_key_hash"]
        ):
            result = _result(
                outcome=OUTCOME_CAPTURE_REPLAYED,
                mode=mode,
                trigger_source=trigger_source,
                candidate=candidate,
                basis_id=existing_basis_id,
                course_shape_hash=payload["course_shape_hash"],
                idempotency_key_hash=payload["idempotency_key_hash"],
            )
            _log_result(result)
            return result
        result = _result(
            outcome=OUTCOME_FAILED_CONFLICTING_BASIS,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            basis_id=existing_basis_id,
            course_shape_hash=payload["course_shape_hash"],
            idempotency_key_hash=payload["idempotency_key_hash"],
            detail="existing_basis_idempotency_hash_mismatch",
        )
        _log_result(result)
        _raise_write_failure(result)
        return result

    if mode == MODE_DRY_RUN:
        result = _result(
            outcome=OUTCOME_ELIGIBLE_DRY_RUN,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            course_shape_hash=payload["course_shape_hash"],
            idempotency_key_hash=payload["idempotency_key_hash"],
        )
        _log_result(result)
        return result

    status, row = await repo.insert_basis_if_absent(
        **payload,
        conn=conn,
    )
    if row.get("idempotency_key_hash") != payload["idempotency_key_hash"]:
        result = _result(
            outcome=OUTCOME_FAILED_CONFLICTING_BASIS,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            basis_id=_text(row.get("id")),
            course_shape_hash=payload["course_shape_hash"],
            idempotency_key_hash=payload["idempotency_key_hash"],
            detail="insert_conflict_idempotency_hash_mismatch",
        )
        _log_result(result)
        _raise_write_failure(result)
        return result

    result = _result(
        outcome=(
            OUTCOME_CREATED
            if status == OUTCOME_CREATED
            else OUTCOME_CAPTURE_REPLAYED
        ),
        mode=mode,
        trigger_source=trigger_source,
        candidate=candidate,
        basis_id=_text(row.get("id")),
        course_shape_hash=payload["course_shape_hash"],
        idempotency_key_hash=payload["idempotency_key_hash"],
    )
    _log_result(result)
    return result


async def capture_after_intro_enrollment_safely(
    *,
    intro_enrollment_id: str,
    trigger_source: str,
    conn: Any | None = None,
) -> IntroEnrollmentLessonBasisCaptureResult:
    mode = _normalized_mode()
    if mode == MODE_WRITE:
        return await capture_after_intro_enrollment(
            intro_enrollment_id=intro_enrollment_id,
            trigger_source=trigger_source,
            conn=conn,
        )

    try:
        if mode == MODE_DRY_RUN and conn is not None:
            async with conn.transaction():  # type: ignore[attr-defined]
                return await capture_after_intro_enrollment(
                    intro_enrollment_id=intro_enrollment_id,
                    trigger_source=trigger_source,
                    conn=conn,
                )
        return await capture_after_intro_enrollment(
            intro_enrollment_id=intro_enrollment_id,
            trigger_source=trigger_source,
            conn=conn,
        )
    except Exception as exc:
        result = IntroEnrollmentLessonBasisCaptureResult(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
            detail=exc.__class__.__name__,
        )
        logger.exception(
            "INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_ERROR",
            extra=result.log_extra(),
        )
        return result


async def capture_after_teacher_import_apply_safely(
    *,
    applied_result: Any,
    trigger_source: str,
    conn: Any,
) -> IntroEnrollmentLessonBasisCaptureResult:
    mode = _normalized_mode()
    courses = (
        applied_result.get("courses") if isinstance(applied_result, Mapping) else None
    )
    intro_enrollment_id: str | None = None
    for course in courses or []:
        if isinstance(course, Mapping) and _text(course.get("source")) == "intro":
            intro_enrollment_id = _text(course.get("enrollment_id"))
            break
    if intro_enrollment_id is None:
        result = IntroEnrollmentLessonBasisCaptureResult(
            outcome=OUTCOME_SKIPPED_NO_INTRO_ENROLLMENT_IN_RESULT,
            mode=mode,
            trigger_source=trigger_source,
        )
        _log_result(result)
        return result
    if mode == MODE_DISABLED:
        # Skip database access when capture is disabled.
        result = IntroEnrollmentLessonBasisCaptureResult(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
        )
        _log_result(result)
        return result

    existing = await repo.get_basis_by_intro_enrollment_id(
        intro_enrollment_id=intro_enrollment_id,
        conn=conn,
    )
    if existing is not None:
        result = IntroEnrollmentLessonBasisCaptureResult(
            outcome=OUTCOME_SKIPPED_EXISTING_BASIS,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
            existing_basis_id=_text(existing.get("id")),
        )
        _log_result(result)
        return result

    return await capture_after_intro_enrollment_safely(
        intro_enrollment_id=intro_enrollment_id,
        trigger_source=trigger_source,
        conn=conn,
    )


__all__ = [
    "IntroEnrollmentLessonBasisCaptureError",
    "IntroEnrollmentLessonBasisCaptureResult",
    "MODE_DISABLED",
    "MODE_DRY_RUN",
    "MODE_WRITE",
    "OUTCOME_CAPTURE_REPLAYED",
    "OUTCOME_CREATED",
    "OUTCOME_ELIGIBLE_DRY_RUN",
    "OUTCOME_FAILED_CONFLICTING_BASIS",
    "OUTCOME_GENERATOR_ERROR",
    "OUTCOME_SKIPPED_DISABLED",
    "OUTCOME_SKIPPED_EXISTING_BASIS",
    "OUTCOME_SKIPPED_NO_INTRO_ENROLLMENT_IN_RESULT",
    "OUTCOME_SKIPPED_NO_REQUIRED_LESSONS",
    "OUTCOME_SKIPPED_NON_INTRO_COURSE",
    "OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT",
    "capture_after_intro_enrollment",
    "capture_after_intro_enrollment_safely",
    "capture_after_teacher_import_apply_safely",
]
