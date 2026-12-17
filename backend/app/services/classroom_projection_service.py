from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import logging
from typing import Any, Mapping, Sequence

from .. import schemas
from ..repositories import classrooms as classrooms_repo
from ..repositories import courses as courses_repo
from ..repositories import audience_resolutions, classroom_conversations
from . import (
    classroom_course_material_service,
    classroom_conversation_service,
    classroom_live_conversation_authoring_service,
    classroom_live_conversation_moderation_service,
    classroom_live_projection_service,
    classroom_next_gathering_service,
    classroom_replay_service,
    classroom_room_occupancy_service,
    classroom_teacher_board_service,
    courses_service,
    gathering_recording_lineage_service,
    intro_selection_state,
    learner_classroom_gathering_projection_service,
    text_catalog_service,
)


logger = logging.getLogger(__name__)

_ENTRY_VIEW_PLACEHOLDER_KEYS: tuple[str, ...] = ()

_PRELIVE_WINDOW_LIVE_STATES: frozenset[str] = frozenset(
    {"scheduled", "preparing", "opening"}
)

_RECORDING_REASON_BY_STATUS: dict[str, str] = {
    "available": "classroom.recording.available",
    "unavailable": "classroom.recording.unavailable",
    "starting": "classroom.recording.starting",
    "recording": "classroom.recording.active",
    "stopping": "classroom.recording.stopping",
    "finalizing": "classroom.recording.finalizing",
    "completed": "classroom.recording.completed",
    "failed": "classroom.recording.failed",
    "cancelled": "classroom.recording.cancelled",
    "support_required": "classroom.recording.support_required",
}


@dataclass(frozen=True)
class ClassroomAccessEvaluation:
    classroom: Mapping[str, Any]
    access: schemas.ClassroomAccessDecision
    authorized_courses: list[schemas.ClassroomAuthorizedCourse]
    course_family_name: str | None = None


@dataclass(frozen=True)
class HomeClassroomAccessSummary:
    access: schemas.ClassroomAccessDecision
    visible: bool
    routable: bool
    authorized_course_count: int


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _classroom_id(row: Mapping[str, Any]) -> str | None:
    return str(row.get("id") or row.get("classroom_id") or "").strip() or None


def _display_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _deny_access(
    *,
    reason_code: str,
    authority_source: schemas.ClassroomAccessAuthoritySource,
) -> schemas.ClassroomAccessDecision:
    return schemas.ClassroomAccessDecision(
        allowed=False,
        role=None,
        reason_code=reason_code,
        authority_source=authority_source,
    )


def _allow_access(
    *,
    role: schemas.ClassroomAccessRole,
    reason_code: str,
    authority_source: schemas.ClassroomAccessAuthoritySource,
) -> schemas.ClassroomAccessDecision:
    return schemas.ClassroomAccessDecision(
        allowed=True,
        role=role,
        reason_code=reason_code,
        authority_source=authority_source,
    )


def _emit_substrate_alignment_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    course_group_id: str | None = None,
    course_id: str | None = None,
    lesson_id: str | None = None,
) -> None:
    logger.info(
        "classroom_substrate_alignment_%s",
        event_type,
        extra={
            "classroom_substrate_alignment": {
                "event_type": event_type,
                "result": result,
                "authority_class": "course_family_classroom_identity",
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "legacy_course_id": course_id,
                "legacy_lesson_id": lesson_id,
                "course_mutation": False,
                "lesson_mutation": False,
            }
        },
    )


def _emit_access_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    course_group_id: str | None = None,
    subject_id: str | None = None,
    authority_source: str | None = None,
    reason_code: str | None = None,
    authorized_course_count: int | None = None,
) -> None:
    logger.info(
        "classroom_access_%s",
        event_type,
        extra={
            "classroom_access": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "subject_id": subject_id,
                "authority_source": authority_source,
                "reason_code": reason_code,
                "authorized_course_count": authorized_course_count,
                "course_mutation": False,
                "lesson_mutation": False,
                "frontend_authority": False,
            }
        },
    )


def _emit_entry_view_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    course_group_id: str | None = None,
    subject_id: str | None = None,
    access_authority_source: str | None = None,
    authorized_course_count: int | None = None,
    placeholder_keys: tuple[str, ...] = (),
) -> None:
    logger.info(
        "classroom_entry_view_%s",
        event_type,
        extra={
            "classroom_entry_view": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "subject_id": subject_id,
                "access_authority_source": access_authority_source,
                "authorized_course_count": authorized_course_count,
                "placeholder_keys": list(placeholder_keys),
                "course_mutation": False,
                "lesson_mutation": False,
                "frontend_authority": False,
            }
        },
    )


def _emit_waiting_room_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    course_group_id: str | None = None,
    subject_id: str | None = None,
    access_role: str | None = None,
    state: str | None = None,
    reason_code: str | None = None,
    expected_count: int | None = None,
    joined_count: int | None = None,
    ready_count: int | None = None,
    pending_count: int | None = None,
) -> None:
    logger.info(
        "classroom_waiting_room_%s",
        event_type,
        extra={
            "classroom_waiting_room": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "subject_id": subject_id,
                "access_role": access_role,
                "state": state,
                "reason_code": reason_code,
                "expected_count": expected_count,
                "joined_count": joined_count,
                "ready_count": ready_count,
                "pending_count": pending_count,
                "classroom_mutation": False,
                "frontend_authority": False,
            }
        },
    )


def _course_order_is_unambiguous(rows: list[Mapping[str, Any]]) -> bool:
    positions: list[int] = []
    for row in rows:
        try:
            positions.append(int(row.get("group_position")))
        except (TypeError, ValueError):
            return False
    return sorted(positions) == list(range(len(rows)))


def _legacy_course_matches_family(
    *,
    classroom: Mapping[str, Any],
    course_rows: list[Mapping[str, Any]],
) -> bool:
    legacy_course_id = str(classroom.get("course_id") or "").strip()
    if not legacy_course_id:
        return True
    family_course_ids = {str(row.get("id") or "").strip() for row in course_rows}
    return legacy_course_id in family_course_ids


def _course_card_progression_label(
    *,
    course_row: Mapping[str, Any],
    course_access: Mapping[str, Any],
) -> str | None:
    course = course_access.get("course")
    course_mapping = course if isinstance(course, Mapping) else {}
    required_source = (
        str(
            course_access.get("required_enrollment_source")
            or course_mapping.get("required_enrollment_source")
            or course_row.get("required_enrollment_source")
            or ""
        )
        .strip()
        .lower()
    )
    if required_source == "intro":
        return "Introduktion"
    try:
        group_position = int(
            course_mapping.get("group_position")
            if course_mapping.get("group_position") is not None
            else course_row.get("group_position")
        )
    except (TypeError, ValueError):
        return None
    if group_position >= 1:
        return f"Steg {group_position}"
    return "Kurs"


class _SubjectFactOnce:

    __slots__ = ("_read", "_value", "_loaded")

    def __init__(self, read) -> None:
        self._read = read
        self._value: Any = None
        self._loaded = False

    async def __call__(self, subject_id: str) -> Any:
        if not self._loaded:
            self._value = await self._read(subject_id)
            self._loaded = True
        return self._value


class _SubjectTeacherFactOnce:

    __slots__ = ("_read", "_values")

    def __init__(self, read) -> None:
        self._read = read
        self._values: dict[tuple[str, str | None], Any] = {}

    async def __call__(self, subject_id: str, teacher_id: str | None = None) -> Any:
        key = (subject_id, teacher_id)
        if key not in self._values:
            self._values[key] = await self._read(subject_id, teacher_id)
        return self._values[key]


async def _authorized_courses_for_subject(
    *,
    user_id: str,
    course_group_id: str,
    course_rows: list[Mapping[str, Any]],
) -> list[schemas.ClassroomAuthorizedCourse] | None:
    authorized: list[schemas.ClassroomAuthorizedCourse] = []
    selection_lock_once = _SubjectTeacherFactOnce(
        lambda subject_id, teacher_id: intro_selection_state.read_intro_selection_lock(
            user_id=subject_id, teacher_id=teacher_id
        )
    )
    intro_drip_once = _SubjectFactOnce(
        lambda subject_id: courses_repo.get_active_intro_drip_state(subject_id)
    )

    course_ids: list[str] = []
    for course_row in course_rows:
        course_id = str(course_row.get("id") or "").strip()
        if not course_id:
            return None
        course_ids.append(course_id)

    facts = courses_service.RoomCourseFacts(user_id=user_id)
    await facts.prefetch_access(course_ids)

    accesses: list[dict[str, Any]] = []
    for course_id in course_ids:
        course_access = await courses_service.read_canonical_course_access(
            user_id,
            course_id,
            selection_lock_reader=selection_lock_once,
            course_reader=facts.course,
            enrollment_reader=facts.enrollment,
        )
        course = course_access.get("course")
        if course is None:
            return None
        if str(course.get("course_group_id") or "").strip() != course_group_id:
            return None
        accesses.append(course_access)

    await facts.prefetch_entry(
        [
            course_id
            for course_id, course_access in zip(course_ids, accesses)
            if bool(course_access.get("can_access"))
        ]
    )

    for course_row, course_id, course_access in zip(
        course_rows, course_ids, accesses
    ):
        if bool(course_access.get("can_access")):
            entry = await courses_service.read_course_entry_summary(
                course_id,
                user_id,
                intro_drip_reader=intro_drip_once,
                entry_base_reader=facts.entry_base,
                lessons_reader=facts.lessons,
                entry_enrollment_reader=facts.entry_enrollment,
                intro_end_state_reader=facts.intro_end_state,
            )
            if entry is None:
                return None
            progression_label = _course_card_progression_label(
                course_row=course_row,
                course_access=course_access,
            )
            if progression_label is None:
                return None
            authorized.append(
                schemas.ClassroomAuthorizedCourse(
                    course_id=course_id,
                    slug=str(course_row.get("slug") or ""),
                    title=str(course_row.get("title") or ""),
                    group_position=int(course_row.get("group_position") or 0),
                    progression_label=progression_label,
                    entry=entry,
                )
            )
    return authorized


async def _authorized_course_count_for_home_subject(
    *,
    user_id: str,
    course_group_id: str,
    course_rows: list[Mapping[str, Any]],
    selection_lock_reader: Any | None = None,
    course_reader: Any | None = None,
    enrollment_reader: Any | None = None,
) -> int | None:
    authorized_count = 0
    for course_row in course_rows:
        course_id = str(course_row.get("id") or "").strip()
        if not course_id:
            return None
        course_access = await courses_service.read_canonical_course_access(
            user_id,
            course_id,
            selection_lock_reader=selection_lock_reader,
            course_reader=course_reader,
            enrollment_reader=enrollment_reader,
        )
        course = course_access.get("course")
        if course is None:
            return None
        if str(course.get("course_group_id") or "").strip() != course_group_id:
            return None
        if bool(course_access.get("can_access")):
            progression_label = _course_card_progression_label(
                course_row=course_row,
                course_access=course_access,
            )
            if progression_label is None:
                return None
            authorized_count += 1
    return authorized_count


class HomeClassroomAccessFacts:

    def __init__(self, *, user_id: str) -> None:
        self._user_id = str(user_id or "").strip()
        self._classrooms: dict[str, dict[str, Any]] = {}
        self._families: dict[str, dict[str, Any]] = {}
        self._participants: dict[str, dict[str, Any]] = {}
        self._course_rows_by_group: dict[str, list[dict[str, Any]]] = {}
        self._prefetched_classrooms: set[str] = set()
        self._prefetched_groups: set[str] = set()
        self.course_facts = courses_service.RoomCourseFacts(user_id=self._user_id)
        self.selection_lock_once = _SubjectTeacherFactOnce(
            lambda subject_id, teacher_id: intro_selection_state.read_intro_selection_lock(
                user_id=subject_id, teacher_id=teacher_id
            )
        )

    def require_subject(self, user_id: str) -> None:
        if str(user_id or "").strip() != self._user_id:
            raise ValueError("Home classroom facts cannot be used for a different subject")

    async def prefetch(
        self, *, classroom_ids: Sequence[str], course_group_ids: Sequence[str]
    ) -> None:
        classroom_keys = list(dict.fromkeys(
            str(value).strip() for value in classroom_ids if str(value).strip()
        ))
        group_keys = list(dict.fromkeys(
            str(value).strip() for value in course_group_ids if str(value).strip()
        ))
        self._classrooms = await classrooms_repo.list_classrooms_by_ids(classroom_keys)
        self._families = await courses_repo.list_course_families_by_ids(group_keys)
        self._course_rows_by_group = await courses_repo.list_course_family_courses_by_group_ids(
            group_keys
        )
        self._participants = await classrooms_repo.list_participants_by_classrooms_subject(
            classroom_ids=classroom_keys, subject_id=self._user_id
        )
        self._prefetched_classrooms = set(classroom_keys)
        self._prefetched_groups = set(group_keys)
        all_course_ids = [
            course_id
            for rows in self._course_rows_by_group.values()
            for row in rows
            if (course_id := str(row.get("id") or "").strip())
        ]
        await self.course_facts.prefetch_access(all_course_ids)

    def _require_key(self, value: str, prefetched: set[str], fact: str) -> str:
        key = str(value or "").strip()
        if key not in prefetched:
            raise RuntimeError(
                f"HEM-02: {fact} was asked for {key!r}, which "
                "this request did not prefetch — the candidate set and the "
                "summary loop have drifted apart"
            )
        return key

    def classroom(self, classroom_id: str) -> dict[str, Any] | None:
        key = self._require_key(classroom_id, self._prefetched_classrooms, "classroom")
        return self._classrooms.get(key)

    def family(self, course_group_id: str) -> dict[str, Any] | None:
        key = self._require_key(course_group_id, self._prefetched_groups, "family")
        return self._families.get(key)

    def participant(self, classroom_id: str, *, user_id: str) -> dict[str, Any] | None:
        self.require_subject(user_id)
        key = self._require_key(classroom_id, self._prefetched_classrooms, "participant")
        return self._participants.get(key)

    def course_rows(self, course_group_id: str) -> list[dict[str, Any]]:
        key = self._require_key(course_group_id, self._prefetched_groups, "course rows")
        return self._course_rows_by_group.get(key, [])


async def build_home_classroom_access_facts(
    *,
    user_id: str,
    classroom_ids: Sequence[str],
    course_group_ids: Sequence[str],
) -> HomeClassroomAccessFacts:
    facts = HomeClassroomAccessFacts(user_id=user_id)
    await facts.prefetch(classroom_ids=classroom_ids, course_group_ids=course_group_ids)
    return facts


def _home_classroom_access_summary(
    *,
    access: schemas.ClassroomAccessDecision,
    authorized_course_count: int = 0,
) -> HomeClassroomAccessSummary:
    return HomeClassroomAccessSummary(
        access=access,
        visible=access.allowed,
        routable=access.allowed,
        authorized_course_count=authorized_course_count,
    )


async def read_home_classroom_access_summary(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
    access_facts: HomeClassroomAccessFacts | None = None,
) -> HomeClassroomAccessSummary | None:
    normalized_user_id = str(user_id or "").strip()
    if access_facts is not None:
        access_facts.require_subject(normalized_user_id)
    classroom = (
        access_facts.classroom(classroom_id)
        if access_facts is not None
        else await classrooms_repo.get_classroom_by_id(classroom_id)
    )
    if classroom is None:
        return None

    normalized_classroom_id = _classroom_id(classroom)
    if not app_entry_allowed:
        _emit_access_event(
            event_type="membership_evaluated",
            result="denied",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_user_id,
            authority_source="app_entry_authority",
            reason_code="app_entry_denied",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="app_entry_denied",
                authority_source="app_entry_authority",
            )
        )

    _emit_access_event(
        event_type="membership_evaluated",
        result="accepted",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="app_entry_authority",
    )

    course_group_id = str(classroom.get("course_group_id") or "").strip()
    classroom_status = _normalize_text(classroom.get("lifecycle_status")) or "active"
    if not course_group_id:
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="course_family_mapping_ambiguous",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="course_family_mapping_ambiguous",
                authority_source="course_family_classroom_identity",
            )
        )

    _emit_access_event(
        event_type="identity_resolved",
        result="identity_resolved",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="course_family_classroom_identity",
    )

    if classroom_status != "active":
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="classroom_lifecycle",
            reason_code="classroom_unavailable",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="classroom_unavailable",
                authority_source="classroom_lifecycle",
            )
        )

    family = (
        access_facts.family(course_group_id)
        if access_facts is not None
        else await courses_repo.get_course_family(course_group_id)
    )
    course_rows = (
        access_facts.course_rows(course_group_id)
        if access_facts is not None
        else await courses_repo.list_course_family_courses(course_group_id)
    )
    if family is None or not _course_order_is_unambiguous(course_rows):
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="course_family_mapping_ambiguous",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="course_family_mapping_ambiguous",
                authority_source="course_family_classroom_identity",
            )
        )
    if not _legacy_course_matches_family(classroom=classroom, course_rows=course_rows):
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="legacy_course_family_mismatch",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="legacy_course_family_mismatch",
                authority_source="course_family_classroom_identity",
            )
        )

    participant = (
        access_facts.participant(str(classroom["id"]), user_id=normalized_user_id)
        if access_facts is not None
        else await classrooms_repo.get_participant_by_classroom_subject(
            classroom_id=str(classroom["id"]),
            subject_id=normalized_user_id,
        )
    )
    participant_status = _normalize_text(
        participant.get("participant_status") if participant is not None else None
    )
    _emit_access_event(
        event_type="participant_evaluated",
        result=participant_status or "missing",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="classroom_participant_state",
    )
    if participant_status in {"blocked", "removed", "archived"}:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="classroom_participant_state",
            reason_code="participant_hard_denied",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="participant_hard_denied",
                authority_source="classroom_participant_state",
            )
        )

    normalized_role = _normalize_text(subject_role)
    teacher_allowed = (
        normalized_role == "teacher"
        and str(family.get("teacher_id") or "").strip() == normalized_user_id
    )
    _emit_access_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if teacher_allowed else "denied",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="teacher_rights_course_family_ownership",
    )

    authorized_course_count = await _authorized_course_count_for_home_subject(
        user_id=normalized_user_id,
        course_group_id=course_group_id,
        course_rows=course_rows,
        selection_lock_reader=(
            access_facts.selection_lock_once if access_facts is not None else None
        ),
        course_reader=(
            access_facts.course_facts.course if access_facts is not None else None
        ),
        enrollment_reader=(
            access_facts.course_facts.enrollment if access_facts is not None else None
        ),
    )
    if authorized_course_count is None:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_access",
            reason_code="course_access_unresolved",
        )
        return _home_classroom_access_summary(
            access=_deny_access(
                reason_code="course_access_unresolved",
                authority_source="course_access",
            )
        )
    _emit_access_event(
        event_type="authorized_courses_resolved",
        result="accepted",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="course_access",
        authorized_course_count=authorized_course_count,
    )

    if teacher_allowed:
        access = _allow_access(
            role="teacher",
            reason_code="teacher_course_family_owner",
            authority_source="teacher_rights_course_family_ownership",
        )
    elif authorized_course_count > 0:
        access = _allow_access(
            role="learner",
            reason_code="learner_authorized_course",
            authority_source="course_access",
        )
    else:
        access = _deny_access(
            reason_code="no_authorized_courses",
            authority_source="course_access",
        )

    _emit_access_event(
        event_type="authority_source_selected",
        result="accepted" if access.allowed else "denied",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source=access.authority_source,
        reason_code=access.reason_code,
        authorized_course_count=authorized_course_count,
    )
    if not access.allowed:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source=access.authority_source,
            reason_code=access.reason_code,
        )

    return _home_classroom_access_summary(
        access=access,
        authorized_course_count=authorized_course_count,
    )


async def read_classroom_access(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
) -> ClassroomAccessEvaluation | None:
    normalized_user_id = str(user_id or "").strip()
    classroom = await classrooms_repo.get_classroom_by_id(classroom_id)
    if classroom is None:
        return None

    normalized_classroom_id = _classroom_id(classroom)
    if not app_entry_allowed:
        _emit_access_event(
            event_type="membership_evaluated",
            result="denied",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_user_id,
            authority_source="app_entry_authority",
            reason_code="app_entry_denied",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="app_entry_denied",
                authority_source="app_entry_authority",
            ),
            authorized_courses=[],
        )

    _emit_access_event(
        event_type="membership_evaluated",
        result="accepted",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
        authority_source="app_entry_authority",
    )

    classroom_status = _normalize_text(classroom.get("lifecycle_status"))
    course_group_id = str(classroom.get("course_group_id") or "").strip()
    if not course_group_id:
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="classroom_identity_missing",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="classroom_identity_missing",
                authority_source="course_family_classroom_identity",
            ),
            authorized_courses=[],
        )

    _emit_access_event(
        event_type="access_evaluated",
        result="identity_resolved",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="course_family_classroom_identity",
    )

    if classroom_status != "active":
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="classroom_lifecycle",
            reason_code="classroom_unavailable",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="classroom_unavailable",
                authority_source="classroom_lifecycle",
            ),
            authorized_courses=[],
        )

    family = await courses_repo.get_course_family(course_group_id)
    course_rows = await courses_repo.list_course_family_courses(course_group_id)
    if family is None or not _course_order_is_unambiguous(course_rows):
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="course_family_mapping_ambiguous",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="course_family_mapping_ambiguous",
                authority_source="course_family_classroom_identity",
            ),
            authorized_courses=[],
        )
    if not _legacy_course_matches_family(classroom=classroom, course_rows=course_rows):
        _emit_access_event(
            event_type="ambiguous_mapping_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_family_classroom_identity",
            reason_code="legacy_course_family_mismatch",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="legacy_course_family_mismatch",
                authority_source="course_family_classroom_identity",
            ),
            authorized_courses=[],
        )

    participant = await classrooms_repo.get_participant_by_classroom_subject(
        classroom_id=str(classroom["id"]),
        subject_id=normalized_user_id,
    )
    participant_status = _normalize_text(
        participant.get("participant_status") if participant is not None else None
    )
    _emit_access_event(
        event_type="participant_evaluated",
        result=participant_status or "missing",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="classroom_participant_state",
    )
    if participant_status in {"blocked", "removed", "archived"}:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="classroom_participant_state",
            reason_code="participant_hard_denied",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="participant_hard_denied",
                authority_source="classroom_participant_state",
            ),
            authorized_courses=[],
        )

    normalized_role = _normalize_text(subject_role)
    teacher_allowed = (
        normalized_role == "teacher"
        and str(family.get("teacher_id") or "").strip() == normalized_user_id
    )
    _emit_access_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if teacher_allowed else "denied",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="teacher_rights_course_family_ownership",
    )

    authorized_courses = await _authorized_courses_for_subject(
        user_id=normalized_user_id,
        course_group_id=course_group_id,
        course_rows=course_rows,
    )
    if authorized_courses is None:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source="course_access",
            reason_code="course_access_unresolved",
        )
        return ClassroomAccessEvaluation(
            classroom=classroom,
            access=_deny_access(
                reason_code="course_access_unresolved",
                authority_source="course_access",
            ),
            authorized_courses=[],
        )
    _emit_access_event(
        event_type="authorized_courses_resolved",
        result="accepted",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source="course_access",
        authorized_course_count=len(authorized_courses),
    )

    if teacher_allowed:
        access = _allow_access(
            role="teacher",
            reason_code="teacher_course_family_owner",
            authority_source="teacher_rights_course_family_ownership",
        )
    elif authorized_courses:
        access = _allow_access(
            role="learner",
            reason_code="learner_authorized_course",
            authority_source="course_access",
        )
    else:
        access = _deny_access(
            reason_code="no_authorized_courses",
            authority_source="course_access",
        )

    _emit_access_event(
        event_type="authority_source_selected",
        result="accepted" if access.allowed else "denied",
        classroom_id=normalized_classroom_id,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        authority_source=access.authority_source,
        reason_code=access.reason_code,
        authorized_course_count=len(authorized_courses),
    )
    if not access.allowed:
        _emit_access_event(
            event_type="access_denied",
            result="denied",
            classroom_id=normalized_classroom_id,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            authority_source=access.authority_source,
            reason_code=access.reason_code,
        )

    return ClassroomAccessEvaluation(
        classroom=classroom,
        access=access,
        authorized_courses=authorized_courses,
        course_family_name=_display_text(family.get("name")),
    )


def _waiting_room_readiness_item(
    *,
    state: schemas.ClassroomWaitingRoomReadinessState,
    reason_code: str,
    label: str,
    detail: str | None = None,
) -> schemas.ClassroomWaitingRoomReadinessItem:
    return schemas.ClassroomWaitingRoomReadinessItem(
        state=state,
        reason_code=reason_code,
        label=label,
        detail=detail,
    )


def _waiting_room_teacher_readiness(
    access: schemas.ClassroomAccessDecision,
) -> schemas.ClassroomWaitingRoomReadinessItem:
    if access.role == "teacher":
        return _waiting_room_readiness_item(
            state="ready",
            reason_code="classroom.waiting_room.teacher.ready",
            label="Läraren är redo",
            detail="Läraråtkomsten är bekräftad av klassrummet.",
        )
    return _waiting_room_readiness_item(
        state="unavailable",
        reason_code="classroom.waiting_room.teacher.unavailable",
        label="Läraråtkomst saknas",
        detail="Väntrummet kräver läraråtkomst.",
    )


def _waiting_room_gathering_readiness(
    gathering: schemas.ClassroomNextGatheringProjection,
) -> schemas.ClassroomWaitingRoomReadinessItem:
    if gathering.state == "scheduled":
        return _waiting_room_readiness_item(
            state="ready",
            reason_code="classroom.waiting_room.gathering.ready",
            label="Samlingen är vald",
            detail="Nästa samling är förberedd för klassrummet.",
        )
    if gathering.state == "unavailable":
        return _waiting_room_readiness_item(
            state="unavailable",
            reason_code="classroom.waiting_room.gathering.unavailable",
            label="Samlingen är inte tillgänglig",
            detail="Klassrummet saknar en tillgänglig samling.",
        )
    return _waiting_room_readiness_item(
        state="waiting",
        reason_code="classroom.waiting_room.gathering.waiting",
        label="Samling saknas",
        detail="Planera eller välj nästa samling innan undervisningen börjar.",
    )


def _waiting_room_live_readiness(
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomWaitingRoomReadinessItem:
    if live_state.allowed_actions and any(
        action in {"start_live"}
        for action in live_state.allowed_actions
    ):
        return _waiting_room_readiness_item(
            state="ready",
            reason_code="classroom.waiting_room.live.ready",
            label="Live är redo",
            detail="Klassrummet tillåter nästa live-steg.",
        )
    if live_state.state in {"scheduled", "preparing", "opening"}:
        return _waiting_room_readiness_item(
            state="ready",
            reason_code="classroom.waiting_room.live.ready",
            label="Live är redo",
            detail="Klassrummet har en kommande live-stund.",
        )
    if live_state.state == "unavailable":
        return _waiting_room_readiness_item(
            state="unavailable",
            reason_code="classroom.waiting_room.live.unavailable",
            label="Live är inte tillgängligt",
            detail="Klassrummet saknar en tillgänglig live-stund.",
        )
    return _waiting_room_readiness_item(
        state="waiting",
        reason_code="classroom.waiting_room.live.waiting",
        label="Live väntar",
        detail="Klassrummet är inte i ett startbart live-läge.",
    )


def _waiting_room_participant_readiness(
    participant_rows: list[Mapping[str, Any]] | None,
) -> schemas.ClassroomWaitingRoomParticipantReadiness:
    if participant_rows is None:
        return schemas.ClassroomWaitingRoomParticipantReadiness(
            state="unavailable",
            reason_code="classroom.waiting_room.participants.unavailable",
            label="Deltagarberedskap saknas",
            detail="Klassrummet kunde inte läsa deltagarberedskap just nu.",
            expected_count=0,
            joined_count=0,
            ready_count=0,
            waiting_count=0,
            pending_count=0,
        )

    active_learners = [
        row
        for row in participant_rows
        if _normalize_text(row.get("participant_role")) == "learner"
        and _normalize_text(row.get("participant_status")) == "active"
    ]
    expected_count = len(active_learners)
    if expected_count == 0:
        return schemas.ClassroomWaitingRoomParticipantReadiness(
            state="ready",
            reason_code="classroom.waiting_room.participants.ready",
            label="Inga elever väntar ännu",
            detail="Klassrummet har inga aktiva elevrader att invänta.",
            expected_count=0,
            joined_count=0,
            ready_count=0,
            waiting_count=0,
            pending_count=0,
        )

    return schemas.ClassroomWaitingRoomParticipantReadiness(
        state="waiting",
        reason_code="classroom.waiting_room.participants.waiting",
        label=f"{expected_count} elever inväntas",
        detail="Deltagarberedskap är klassrumsägd och väntar på senare elevsignaler.",
        expected_count=expected_count,
        joined_count=0,
        ready_count=0,
        waiting_count=0,
        pending_count=expected_count,
    )


def _waiting_room_projection(
    *,
    access: schemas.ClassroomAccessDecision,
    next_gathering: schemas.ClassroomNextGatheringProjection,
    live_state: schemas.ClassroomLiveProjection,
    participant_rows: list[Mapping[str, Any]] | None,
) -> schemas.ClassroomWaitingRoomProjection:
    teacher = _waiting_room_teacher_readiness(access)
    gathering = _waiting_room_gathering_readiness(next_gathering)
    live = _waiting_room_live_readiness(live_state)
    participants = _waiting_room_participant_readiness(participant_rows)
    readiness_states = (
        teacher.state,
        gathering.state,
        live.state,
        participants.state,
    )
    if any(state == "unavailable" for state in readiness_states):
        state: schemas.ClassroomWaitingRoomState = "unavailable"
        label = "Väntrummet är inte tillgängligt"
        summary = "Klassrummet saknar en backendägd beredskapssignal."
    elif all(state == "ready" for state in readiness_states):
        state = "ready"
        label = "Klassrummet är redo"
        summary = "Läraren, samlingen, live-läget och deltagarberedskapen är redo."
    else:
        state = "waiting"
        label = "Väntrummet väntar"
        summary = "Klassrummet väntar på att alla delar ska bli redo."

    return schemas.ClassroomWaitingRoomProjection(
        state=state,
        visibility="visible",
        reason_code=f"classroom.waiting_room.{state}",
        label=label,
        summary=summary,
        teacher=teacher,
        gathering=gathering,
        live=live,
        participants=participants,
    )


def _recording_projection(
    status: str,
) -> schemas.ClassroomRecordingProjection:
    normalized = _normalize_text(status)
    if normalized not in _RECORDING_REASON_BY_STATUS:
        normalized = "unavailable"
    return schemas.ClassroomRecordingProjection(
        state=normalized,  # type: ignore[arg-type]
        visibility="visible",
        reason_code=_RECORDING_REASON_BY_STATUS[normalized],
    )


def _classroom_identity_projection(
    *,
    course_family_name: str,
) -> schemas.ClassroomIdentityProjection:
    return schemas.ClassroomIdentityProjection(
        course_family_name=course_family_name,
    )


def _live_timely_event(
    state: str,
) -> schemas.ClassroomTimelyEventProjection | None:
    match state:
        case "opening":
            return schemas.ClassroomTimelyEventProjection(
                event_kind="live",
                state="opening",
                title="Live öppnar snart",
            )
        case "live":
            return schemas.ClassroomTimelyEventProjection(
                event_kind="live",
                state="live",
                title="Live pågår",
            )
        case "ending":
            return schemas.ClassroomTimelyEventProjection(
                event_kind="live",
                state="ending",
                title="Live avslutas",
            )
        case _:
            return None


def _timely_area_projection(
    *,
    live_state: schemas.ClassroomLiveProjection,
    next_gathering: schemas.ClassroomNextGatheringProjection,
) -> schemas.ClassroomTimelyAreaProjection:
    live_event = _live_timely_event(live_state.state)
    if live_event is not None:
        reason_by_state: dict[str, schemas.ClassroomTimelyAreaReasonCode] = {
            "opening": "timely_area.live_opening",
            "live": "timely_area.live_active",
            "ending": "timely_area.live_ending",
        }
        return schemas.ClassroomTimelyAreaProjection(
            visibility="visible",
            reason_code=reason_by_state[live_event.state],
            event=live_event,
        )

    if next_gathering.state == "scheduled":
        return schemas.ClassroomTimelyAreaProjection(
            visibility="visible",
            reason_code="timely_area.upcoming_gathering",
            event=schemas.ClassroomTimelyEventProjection(
                event_kind="next_gathering",
                state="scheduled",
                title="Nästa samling",
                subtitle=_display_text(next_gathering.title),
            ),
        )


    return schemas.ClassroomTimelyAreaProjection(
        visibility="hidden",
        reason_code="timely_area.no_current_event",
        event=None,
    )


def _emit_recording_projection_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str,
    course_group_id: str,
    subject_id: str,
    access_role: str | None,
    recording_status: str,
    reason_code: str,
) -> None:
    logger.info(
        "classroom_recording_projection_%s",
        event_type,
        extra={
            "classroom_recording_projection": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "course_group_id": course_group_id,
                "subject_id": subject_id,
                "access_role": access_role,
                "recording_status": recording_status,
                "reason_code": reason_code,
                "provider_truth": False,
                "provider_identifier_logged": False,
                "recording_artifact_identifier_logged": False,
                "replay_mutation": False,
                "frontend_authority": False,
            }
        },
    )


async def _read_recording_projection_for_entry_view(
    *,
    classroom_id: str,
    course_group_id: str,
    subject_id: str,
    access_role: str | None,
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomRecordingProjection:
    try:
        return await gathering_recording_lineage_service.read_projection_for_entry_view(
            classroom_id=classroom_id,
            subject_id=subject_id,
            access_role=access_role,
            live_state=live_state,
        )
    except Exception:
        logger.exception(
            "classroom_recording_projection_unavailable",
            extra={
                "classroom_recording_projection": {
                    "event_type": "recording_status_projected",
                    "result": "unavailable",
                    "classroom_id": classroom_id,
                    "course_group_id": course_group_id,
                    "subject_id": subject_id,
                    "access_role": access_role,
                    "provider_truth": False,
                    "provider_identifier_logged": False,
                    "recording_artifact_identifier_logged": False,
                    "replay_mutation": False,
                    "frontend_authority": False,
                }
            },
        )
    projection = _recording_projection("unavailable")
    _emit_recording_projection_event(
        event_type="recording_status_failed_closed",
        result="accepted",
        classroom_id=classroom_id,
        course_group_id=course_group_id,
        subject_id=subject_id,
        access_role=access_role,
        recording_status=projection.state,
        reason_code=projection.reason_code,
    )
    return projection


def _lesson_end_state_projection(
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomLessonEndStateProjection:
    if live_state.state != "ended":
        return schemas.ClassroomLessonEndStateProjection(state="inactive")

    try:
        bundle = text_catalog_service.get_bundle(
            text_catalog_service.LIVE_LESSON_LEARNER_END_STATE_BUNDLE_ID,
            text_catalog_service.DEFAULT_LOCALE,
        )
    except text_catalog_service.TextCatalogError:
        logger.exception(
            "classroom_lesson_end_state_text_unavailable",
            extra={
                "classroom_lesson_end_state": {
                    "event_type": "end_state_text_unavailable",
                    "result": "unavailable",
                    "frontend_authority": False,
                    "selection_disclosure": False,
                }
            },
        )
        return schemas.ClassroomLessonEndStateProjection(state="ended")

    return schemas.ClassroomLessonEndStateProjection(
        state="ended",
        text_bundles=[bundle],
    )


def _live_waiting_state_projection(
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomLiveWaitingStateProjection:
    if live_state.state != "live":
        return schemas.ClassroomLiveWaitingStateProjection(state="inactive")

    try:
        bundle = text_catalog_service.get_bundle(
            text_catalog_service.LIVE_LESSON_ADMISSION_WAITING_BUNDLE_ID,
            text_catalog_service.DEFAULT_LOCALE,
        )
    except text_catalog_service.TextCatalogError:
        logger.exception(
            "classroom_live_waiting_state_text_unavailable",
            extra={
                "classroom_live_waiting_state": {
                    "event_type": "waiting_state_text_unavailable",
                    "result": "unavailable",
                    "frontend_authority": False,
                }
            },
        )
        return schemas.ClassroomLiveWaitingStateProjection(state="waiting")

    return schemas.ClassroomLiveWaitingStateProjection(
        state="waiting",
        text_bundles=[bundle],
    )


def _live_prelive_window_projection(
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomLivePreliveWindowProjection:
    if live_state.state not in _PRELIVE_WINDOW_LIVE_STATES:
        return schemas.ClassroomLivePreliveWindowProjection(state="inactive")

    try:
        bundle = text_catalog_service.get_bundle(
            text_catalog_service.LIVE_LESSON_ADMISSION_PRELIVE_BUNDLE_ID,
            text_catalog_service.DEFAULT_LOCALE,
        )
    except text_catalog_service.TextCatalogError:
        logger.exception(
            "classroom_live_prelive_window_text_unavailable",
            extra={
                "classroom_live_prelive_window": {
                    "event_type": "prelive_window_text_unavailable",
                    "result": "unavailable",
                    "frontend_authority": False,
                }
            },
        )
        return schemas.ClassroomLivePreliveWindowProjection(state="waiting")

    return schemas.ClassroomLivePreliveWindowProjection(
        state="waiting",
        text_bundles=[bundle],
    )


def _gathering_countdown_projection(
    *,
    live_state: schemas.ClassroomLiveProjection,
    next_gathering: schemas.ClassroomNextGatheringProjection,
    now: datetime | None = None,
) -> schemas.ClassroomGatheringCountdownProjection:
    if live_state.state not in {"scheduled", "preparing"}:
        return schemas.ClassroomGatheringCountdownProjection()
    if next_gathering.state != "scheduled" or next_gathering.starts_at is None:
        return schemas.ClassroomGatheringCountdownProjection()

    try:
        bundle = text_catalog_service.get_bundle(
            text_catalog_service.CLASSROOM_GATHERING_COUNTDOWN_BUNDLE_ID,
            text_catalog_service.DEFAULT_LOCALE,
        )
    except text_catalog_service.TextCatalogError:
        logger.exception(
            "classroom_gathering_countdown_text_unavailable",
            extra={
                "classroom_gathering_countdown": {
                    "event_type": "countdown_text_unavailable",
                    "result": "unavailable",
                    "frontend_authority": False,
                }
            },
        )
        # No words, no countdown: a bare ticking number with no
        # backend-authored zero state would end at a lying 0:00.
        return schemas.ClassroomGatheringCountdownProjection()

    resolved_now = now if now is not None else datetime.now(UTC)
    if next_gathering.starts_at <= resolved_now:
        return schemas.ClassroomGatheringCountdownProjection(
            mode="due",
            target_at=next_gathering.starts_at,
            text_bundles=[bundle],
        )
    return schemas.ClassroomGatheringCountdownProjection(
        mode="until_starts",
        target_at=next_gathering.starts_at,
        text_bundles=[bundle],
    )


def _join_experience_projection(
    live_state: schemas.ClassroomLiveProjection,
    *,
    subject_is_teacher: bool = False,
) -> tuple[
    schemas.ClassroomJoinPresenceIndicator | None,
    schemas.ClassroomCTA,
]:
    if subject_is_teacher:
        return None, schemas.ClassroomCTA()
    gathering_id = live_state.gathering_id
    if live_state.state not in {
        "scheduled",
        "preparing",
        "opening",
        "live",
        "ending",
    } or gathering_id is None:
        return None, schemas.ClassroomCTA()
    if live_state.reason_code == "live_overtime_closure_pending":
        return None, schemas.ClassroomCTA()

    join_presence_id = f"join_presence:{gathering_id}"
    return (
        schemas.ClassroomJoinPresenceIndicator(
            join_presence_id=join_presence_id,
            gathering_id=gathering_id,
        ),
        schemas.ClassroomCTA(
            type="join_live",
            enabled=True,
            reason_code="join_available",
            action=schemas.ClassroomJoinAction(gathering_id=gathering_id),
        ),
    )


async def read_classroom_entry_view(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
    app_entry_allowed: bool = True,
    runtime_segment: str | None = None,
) -> schemas.ClassroomEntryView | None:
    normalized_user_id = str(user_id or "").strip()
    _emit_entry_view_event(
        event_type="entry_view_requested",
        result="started",
        classroom_id=str(classroom_id or "").strip() or None,
        subject_id=normalized_user_id,
    )
    evaluation = await read_classroom_access(
        classroom_id,
        user_id=normalized_user_id,
        subject_role=subject_role,
        app_entry_allowed=app_entry_allowed,
    )
    if evaluation is None:
        _emit_entry_view_event(
            event_type="composition_complete",
            result="missing",
            classroom_id=str(classroom_id or "").strip() or None,
            subject_id=normalized_user_id,
        )
        return None
    if not evaluation.access.allowed:
        _emit_entry_view_event(
            event_type="composition_complete",
            result="denied",
            classroom_id=_classroom_id(evaluation.classroom),
            course_group_id=str(evaluation.classroom.get("course_group_id") or "")
            or None,
            subject_id=normalized_user_id,
            access_authority_source=evaluation.access.authority_source,
            authorized_course_count=len(evaluation.authorized_courses),
        )
        return None
    classroom = evaluation.classroom
    classroom_status = _normalize_text(classroom.get("lifecycle_status"))
    course_group_id = str(classroom.get("course_group_id") or "").strip()
    classroom_id_value = str(classroom["id"])
    course_family_name = _display_text(evaluation.course_family_name)
    if course_family_name is None:
        _emit_entry_view_event(
            event_type="composition_complete",
            result="identity_missing",
            classroom_id=classroom_id_value,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            access_authority_source=evaluation.access.authority_source,
            authorized_course_count=len(evaluation.authorized_courses),
        )
        return None
    classroom_identity = _classroom_identity_projection(
        course_family_name=course_family_name,
    )

    _emit_entry_view_event(
        event_type="authority_sources_used",
        result="accepted",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
    )
    _emit_entry_view_event(
        event_type="access_source_selected",
        result="accepted",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
    )
    _emit_entry_view_event(
        event_type="authorized_courses_resolved",
        result="accepted",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
    )
    _emit_entry_view_event(
        event_type="placeholder_states_resolved",
        result="placeholder",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
        placeholder_keys=_ENTRY_VIEW_PLACEHOLDER_KEYS,
    )
    teacher_board = await classroom_teacher_board_service.read_teacher_board_projection(
        classroom_id_value
    )
    if evaluation.access.role == "learner":
        next_gathering = await learner_classroom_gathering_projection_service.read_projection_for_entry_view(
            classroom_id_value,
            learner_subject_id=normalized_user_id,
        )
    else:
        next_gathering = await (
            classroom_next_gathering_service.read_next_gathering_projection(
                classroom_id_value
            )
        )
    conversation = await (
        classroom_conversation_service.read_conversation_summary_for_entry_view(
            classroom_id=classroom_id_value,
            user_id=normalized_user_id,
            subject_role=subject_role,
            # One access evaluation per request: this composition resolved the
            # authority above and hands its own answer down, instead of the
            # conversation making the identical journey a second time.
            access_evaluation=evaluation,
        )
    )
    if conversation is None:
        _emit_entry_view_event(
            event_type="composition_complete",
            result="conversation_missing",
            classroom_id=classroom_id_value,
            course_group_id=course_group_id,
            subject_id=normalized_user_id,
            access_authority_source=evaluation.access.authority_source,
            authorized_course_count=len(evaluation.authorized_courses),
            placeholder_keys=_ENTRY_VIEW_PLACEHOLDER_KEYS,
        )
        return None
    live_conversation_authoring = (
        classroom_live_conversation_authoring_service.compose_authoring_availability_for_entry_view(
            classroom_id=classroom_id_value,
            subject_id=normalized_user_id,
            access=evaluation.access,
            runtime_segment=runtime_segment,
        )
    )
    course_material = await (
        classroom_course_material_service.read_course_material_summary_for_entry_view(
            classroom_id=classroom_id_value,
            user_id=normalized_user_id,
            subject_role=subject_role,
        )
    )
    live_state = await (
        classroom_live_projection_service.read_live_state_summary_for_entry_view(
            classroom_id=classroom_id_value,
            user_id=normalized_user_id,
            subject_role=subject_role,
        )
    )
    live_conversation_moderation = await (
        classroom_live_conversation_moderation_service.
        compose_moderation_availability_for_entry_view(
            classroom_id=classroom_id_value,
            subject_id=normalized_user_id,
            live_state=live_state,
        )
    )
    timely_area = _timely_area_projection(
        live_state=live_state,
        next_gathering=next_gathering,
    )
    try:
        participant_rows = await classrooms_repo.list_participants_for_classroom(
            classroom_id=classroom_id_value
        )
        waiting_room_result = "accepted"
    except Exception:
        logger.exception(
            "classroom_waiting_room_participant_readiness_unavailable",
            extra={
                "classroom_waiting_room": {
                    "event_type": "participant_readiness_unavailable",
                    "result": "unavailable",
                    "classroom_id": classroom_id_value,
                    "course_group_id": course_group_id,
                    "subject_id": normalized_user_id,
                    "access_role": evaluation.access.role,
                    "classroom_mutation": False,
                    "frontend_authority": False,
                }
            },
        )
        participant_rows = None
        waiting_room_result = "unavailable"
    waiting_room = _waiting_room_projection(
        access=evaluation.access,
        next_gathering=next_gathering,
        live_state=live_state,
        participant_rows=participant_rows,
    )
    _emit_waiting_room_event(
        event_type="readiness_resolved",
        result=waiting_room_result,
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_role=evaluation.access.role,
        state=waiting_room.state,
        reason_code=waiting_room.reason_code,
        expected_count=waiting_room.participants.expected_count,
        joined_count=waiting_room.participants.joined_count,
        ready_count=waiting_room.participants.ready_count,
        pending_count=waiting_room.participants.pending_count,
    )
    recording = await _read_recording_projection_for_entry_view(
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_role=evaluation.access.role,
        live_state=live_state,
    )
    replay = await classroom_replay_service.read_replay_summary_for_entry_view(
        classroom_id=classroom_id_value,
        user_id=normalized_user_id,
        subject_role=subject_role,
    )
    join_presence, cta = _join_experience_projection(
        live_state,
        subject_is_teacher=evaluation.access.role == "teacher",
    )
    # Row 6, teacher-only by composition. A learner's payload carries `None`
    # here and never a number: the count is the teacher's instrument for the
    # room she is running, and putting it on a learner surface would answer a
    # question nobody asked with data about other people.
    room_occupancy = None
    if evaluation.access.role == "teacher":
        room_occupancy = (
            await classroom_room_occupancy_service.read_room_occupancy_for_teacher(
                classroom_id=classroom_id_value,
                teacher_subject_id=normalized_user_id,
                live_state=live_state,
            )
        )

    view = schemas.ClassroomEntryView(
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        course_id=str(classroom.get("course_id") or "") or None,
        lesson_id=classroom.get("lesson_id"),
        classroom_status=classroom_status,
        lifecycle_state=schemas.ClassroomLifecycleState(
            classroom_status=classroom_status,
            state_code=classroom_status,
        ),
        access=evaluation.access,
        classroom_identity=classroom_identity,
        authorized_courses=evaluation.authorized_courses,
        teacher_board=teacher_board,
        next_gathering=next_gathering,
        conversation=conversation,
        live_conversation_authoring=live_conversation_authoring,
        live_conversation_moderation=live_conversation_moderation,
        course_material=course_material,
        live_state=live_state,
        room_occupancy=room_occupancy,
        lesson_end_state=_lesson_end_state_projection(live_state),
        live_waiting_state=_live_waiting_state_projection(live_state),
        live_prelive_window=_live_prelive_window_projection(live_state),
        gathering_countdown=_gathering_countdown_projection(
            live_state=live_state,
            next_gathering=next_gathering,
        ),
        timely_area=timely_area,
        waiting_room=waiting_room,
        recording=recording,
        replay=replay,
        join_presence=join_presence,
        cta=cta,
    )
    _emit_entry_view_event(
        event_type="entry_view_composed",
        result="accepted",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
        placeholder_keys=_ENTRY_VIEW_PLACEHOLDER_KEYS,
    )
    _emit_entry_view_event(
        event_type="composition_complete",
        result="accepted",
        classroom_id=classroom_id_value,
        course_group_id=course_group_id,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
        authorized_course_count=len(evaluation.authorized_courses),
        placeholder_keys=_ENTRY_VIEW_PLACEHOLDER_KEYS,
    )
    return view


async def read_invited_lesson(
    user_id: str, gathering_id: str, classroom_id: str | None = None
):
    rows = await audience_resolutions.registered_lesson_invitations(
        user_id=user_id, gathering_id=gathering_id
    )
    if not rows or (
        classroom_id is not None and rows[0]["classroom_id"] != classroom_id
    ):
        return None
    return rows[0]


async def invited_live_state(
    invitation: Mapping[str, Any],
) -> schemas.ClassroomLiveProjection:
    live = await classroom_live_projection_service.read_live_projection(
        invitation["classroom_id"]
    )
    if str(live.gathering_id) == invitation["gathering_id"]:
        return live.model_copy(update={"allowed_actions": []})
    # Another lesson may currently occupy the same classroom.
    return schemas.ClassroomLiveProjection(
        state="scheduled",
        reason_code="live_scheduled",
        gathering_id=invitation["gathering_id"],
        starts_at=invitation["scheduled_start_at"],
        ends_at=invitation["scheduled_end_at"],
    )


async def invited_classroom_entry(
    invitation: Mapping[str, Any], user_id: str, runtime_segment: str
):
    """Compose only the invited lesson inside the ordinary classroom surface."""
    room = invitation["classroom_id"]
    live = await invited_live_state(invitation)
    access = schemas.ClassroomAccessDecision(
        allowed=True,
        role="learner",
        reason_code="registered_lesson_invitation",
        authority_source="registered_lesson_invitation",
    )
    next_gathering = schemas.ClassroomNextGatheringProjection(
        all_registered_accounts=True,
        state="scheduled",
        visibility="visible",
        reason_code="next_gathering_scheduled",
        gathering_id=invitation["gathering_id"],
        title=invitation["title"],
        starts_at=invitation["scheduled_start_at"],
        ends_at=invitation["scheduled_end_at"],
        countdown_seconds=max(
            0,
            int((invitation["scheduled_start_at"] - datetime.now(UTC)).total_seconds()),
        ),
    )
    # Scope the attendance query to the gathering without reading messages, course material or recordings.
    identity = await classroom_conversations.get_conversation_identity_by_classroom_id(
        room
    )
    if not identity:
        return None
    join, cta = _join_experience_projection(live, subject_is_teacher=False)
    return schemas.ClassroomEntryView(
        classroom_id=room,
        course_group_id=invitation["course_group_id"],
        classroom_status="active",
        lifecycle_state=schemas.ClassroomLifecycleState(
            classroom_status="active", state_code="active"
        ),
        access=access,
        classroom_identity=_classroom_identity_projection(
            course_family_name=invitation["course_family_name"]
        ),
        authorized_courses=[],
        next_gathering=next_gathering,
        live_state=live,
        teacher_board=schemas.ClassroomTeacherBoardProjection(
            state="empty", visibility="visible", reason_code="teacher_board_empty"
        ),
        conversation=schemas.ClassroomConversationSummaryProjection(
            state="empty",
            reason_code="conversation_empty",
            conversation_id=identity["conversation_id"],
            root_thread_id=identity["root_thread_id"],
            unread_count=0,
            pinned_count=0,
        ),
        live_conversation_authoring=classroom_live_conversation_authoring_service.compose_authoring_availability_for_entry_view(
            classroom_id=room,
            subject_id=user_id,
            access=access,
            runtime_segment=runtime_segment,
        ),
        live_conversation_moderation=await classroom_live_conversation_moderation_service.compose_moderation_availability_for_entry_view(
            classroom_id=room,
            subject_id=user_id,
            live_state=live,
        ),
        course_material=classroom_course_material_service._empty_projection(),
        replay=classroom_replay_service._empty_projection(),
        recording=await _read_recording_projection_for_entry_view(
            classroom_id=room,
            course_group_id=invitation["course_group_id"],
            subject_id=user_id,
            access_role="learner",
            live_state=live,
        ),
        timely_area=_timely_area_projection(
            live_state=live, next_gathering=next_gathering
        ),
        waiting_room=_waiting_room_projection(
            access=access,
            next_gathering=next_gathering,
            live_state=live,
            participant_rows=None,
        ),
        live_prelive_window=_live_prelive_window_projection(live),
        live_waiting_state=_live_waiting_state_projection(live),
        gathering_countdown=_gathering_countdown_projection(
            live_state=live, next_gathering=next_gathering
        ),
        join_presence=join,
        cta=cta,
    )
