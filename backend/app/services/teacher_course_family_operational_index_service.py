from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Any, Mapping

from .. import schemas
from ..repositories import (
    teacher_course_family_operational_index as operational_index_repo,
)
from . import teacher_course_family_operational_index_observability as observability


_CLASSROOM_LIFECYCLES = frozenset({"draft", "active", "archived"})
_PARTICIPANT_ROLES = frozenset({"teacher", "learner", "moderator"})
_PARTICIPANT_STATUSES = frozenset({"active", "blocked", "removed", "archived"})
_PARTICIPANT_HARD_DENIES = frozenset({"blocked", "removed", "archived"})


class TeacherCourseFamilyOperationalIndexSourceError(RuntimeError):
    """Raised when canonical source rows cannot safely produce the projection."""


@dataclass
class _ClassroomCandidate:
    classroom_id: str
    course_family_id: str
    lifecycle_status: str
    participant_role: str | None
    participant_status: str | None


@dataclass
class _FamilySource:
    course_family_id: str
    name: str
    teacher_id: str
    created_at: str
    canonical_order: int
    course_count: int
    classrooms: OrderedDict[str, _ClassroomCandidate] = field(
        default_factory=OrderedDict
    )


def _required_text(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if value is None:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            f"missing canonical source field: {key}"
        )
    normalized = str(value).strip()
    if not normalized:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            f"blank canonical source field: {key}"
        )
    return normalized


def _course_count(row: Mapping[str, Any]) -> int:
    value = row.get("course_count")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "invalid canonical Course count"
        )
    return value


def _canonical_order(row: Mapping[str, Any]) -> int:
    value = row.get("course_family_order")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "invalid canonical Course Family order"
        )
    return value


def _optional_text(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _candidate_from_row(
    row: Mapping[str, Any],
    *,
    course_family_id: str,
) -> _ClassroomCandidate | None:
    classroom_id = _optional_text(row, "classroom_id")
    classroom_family_id = _optional_text(row, "classroom_course_family_id")
    lifecycle_status = _optional_text(row, "classroom_lifecycle_status")
    participant_role = _optional_text(row, "participant_role")
    participant_status = _optional_text(row, "participant_status")

    if classroom_id is None:
        if any(
            value is not None
            for value in (
                classroom_family_id,
                lifecycle_status,
                participant_role,
                participant_status,
            )
        ):
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "partial canonical Classroom source row"
            )
        return None

    if classroom_family_id != course_family_id:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "unsafe Classroom-to-Course-Family mapping"
        )
    if lifecycle_status not in _CLASSROOM_LIFECYCLES:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "unsupported canonical Classroom lifecycle"
        )
    if (participant_role is None) != (participant_status is None):
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "partial canonical Classroom participant source"
        )
    if participant_role is not None and participant_role not in _PARTICIPANT_ROLES:
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "unsupported canonical Classroom participant role"
        )
    if (
        participant_status is not None
        and participant_status not in _PARTICIPANT_STATUSES
    ):
        raise TeacherCourseFamilyOperationalIndexSourceError(
            "unsupported canonical Classroom participant status"
        )

    return _ClassroomCandidate(
        classroom_id=classroom_id,
        course_family_id=classroom_family_id,
        lifecycle_status=lifecycle_status,
        participant_role=participant_role,
        participant_status=participant_status,
    )


def _collect_families(
    rows: list[Mapping[str, Any]],
    *,
    teacher_id: str,
) -> list[_FamilySource]:
    families: OrderedDict[str, _FamilySource] = OrderedDict()

    for row in rows:
        course_family_id = _required_text(row, "course_family_id")
        name = _required_text(row, "course_family_name")
        source_teacher_id = _required_text(row, "teacher_id")
        created_at = _required_text(row, "course_family_created_at")
        canonical_order = _canonical_order(row)
        course_count = _course_count(row)
        if source_teacher_id != teacher_id:
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "Course Family ownership escaped the owner-scoped source read"
            )

        family = families.get(course_family_id)
        if family is None:
            family = _FamilySource(
                course_family_id=course_family_id,
                name=name,
                teacher_id=source_teacher_id,
                created_at=created_at,
                canonical_order=canonical_order,
                course_count=course_count,
            )
            families[course_family_id] = family
        elif (
            family.name != name
            or family.teacher_id != source_teacher_id
            or family.created_at != created_at
            or family.canonical_order != canonical_order
            or family.course_count != course_count
        ):
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "contradictory canonical Course Family source rows"
            )

        candidate = _candidate_from_row(row, course_family_id=course_family_id)
        if candidate is None:
            continue
        existing = family.classrooms.get(candidate.classroom_id)
        if existing is not None and existing != candidate:
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "contradictory canonical Classroom source rows"
            )
        family.classrooms[candidate.classroom_id] = candidate

    return list(families.values())


def _activation_available_for_owned_family(family: _FamilySource) -> bool:
    # TCRM.2B ratifies no additional Course, learner, Home, or presentation gate.
    return bool(family.course_family_id and family.teacher_id and family.name)


def _project_family(
    family: _FamilySource,
) -> schemas.TeacherCourseFamilyOperationalIndexItem:
    current = [
        classroom
        for classroom in family.classrooms.values()
        if classroom.lifecycle_status in {"draft", "active"}
    ]

    operational_state: schemas.TeacherCourseFamilyOperationalState
    classroom_id: str | None = None
    action: schemas.TeacherCourseFamilyOperationalAction | None = None

    if len(current) > 1:
        operational_state = "unavailable"
    elif len(current) == 1:
        classroom = current[0]
        if classroom.lifecycle_status == "draft":
            operational_state = "unavailable"
        elif classroom.participant_status in _PARTICIPANT_HARD_DENIES:
            operational_state = "unavailable"
        else:
            operational_state = "existing_classroom"
            classroom_id = classroom.classroom_id
            action = schemas.TeacherCourseFamilyOpenClassroomAction(
                classroom_id=classroom.classroom_id
            )
    elif _activation_available_for_owned_family(family):
        operational_state = "no_current_classroom"
        action = schemas.TeacherCourseFamilyActivateClassroomAction(
            course_family_id=family.course_family_id
        )
    else:  # pragma: no cover - canonical family validation makes this unreachable
        operational_state = "unavailable"

    return schemas.TeacherCourseFamilyOperationalIndexItem(
        course_family_id=family.course_family_id,
        name=family.name,
        course_count=family.course_count,
        operational_state=operational_state,
        classroom_id=classroom_id,
        action=action,
    )


def _current_candidates(family: _FamilySource) -> list[_ClassroomCandidate]:
    return [
        classroom
        for classroom in family.classrooms.values()
        if classroom.lifecycle_status in {"draft", "active"}
    ]


def _repository_order_preserved(
    families: list[_FamilySource],
    items: list[schemas.TeacherCourseFamilyOperationalIndexItem],
) -> bool:
    source_orders = [family.canonical_order for family in families]
    source_identities = [family.course_family_id for family in families]
    projected_identities = [str(item.course_family_id) for item in items]
    return (
        source_orders == list(range(1, len(families) + 1))
        and source_identities == projected_identities
    )


def _projection_evidence(
    *,
    rows: list[Mapping[str, Any]],
    families: list[_FamilySource],
    items: list[schemas.TeacherCourseFamilyOperationalIndexItem],
    payload_size_bytes: int,
) -> dict[str, Any]:
    state_counts = Counter(item.operational_state for item in items)
    action_counts = Counter(
        item.action.type if item.action is not None else "none" for item in items
    )
    candidate_counts = Counter()
    draft_current_count = 0
    hard_deny_count = 0
    local_conflict_count = 0
    activation_unavailable_count = 0
    for family, item in zip(families, items, strict=True):
        current = _current_candidates(family)
        if not current:
            candidate_counts["zero"] += 1
            if item.operational_state == "unavailable":
                activation_unavailable_count += 1
        elif len(current) == 1:
            candidate_counts["one"] += 1
            if current[0].lifecycle_status == "draft":
                draft_current_count += 1
            if current[0].participant_status in _PARTICIPANT_HARD_DENIES:
                hard_deny_count += 1
        else:
            candidate_counts["multiple"] += 1
            local_conflict_count += 1

    returned_count = len(items)
    unique_identity_count = len({str(item.course_family_id) for item in items})
    ordering_valid = _repository_order_preserved(families, items)
    completeness_valid = (
        len(families) == returned_count == unique_identity_count
        and ordering_valid
        and sum(state_counts.values()) == returned_count
        and action_counts["open_classroom"] == state_counts["existing_classroom"]
        and action_counts["activate_classroom"] == state_counts["no_current_classroom"]
        and action_counts["none"] == state_counts["unavailable"]
    )
    return {
        "source_row_count": len(rows),
        "expected_owned_family_count": len(families),
        "returned_item_count": returned_count,
        "unique_identity_count": unique_identity_count,
        "state_a_count": state_counts["existing_classroom"],
        "state_b_count": state_counts["no_current_classroom"],
        "state_c_count": state_counts["unavailable"],
        "current_candidate_zero_count": candidate_counts["zero"],
        "current_candidate_one_count": candidate_counts["one"],
        "current_candidate_multiple_count": candidate_counts["multiple"],
        "draft_current_count": draft_current_count,
        "teacher_access_denial_count": hard_deny_count,
        "participant_hard_deny_count": hard_deny_count,
        "activation_unavailable_count": activation_unavailable_count,
        "local_conflict_count": local_conflict_count,
        "unsafe_conflict_count": 0,
        "open_action_count": action_counts["open_classroom"],
        "activate_action_count": action_counts["activate_classroom"],
        "no_action_count": action_counts["none"],
        "ordering_valid": ordering_valid,
        "completeness_valid": completeness_valid,
        "truncation_present": False,
        "continuation_present": False,
        "payload_size_bytes": payload_size_bytes,
    }


def _validation_failure_boundary(
    exc: TeacherCourseFamilyOperationalIndexSourceError,
) -> tuple[str, str, int]:
    reason = str(exc).lower()
    unsafe_conflict_count = int("unsafe" in reason or "contradictory" in reason)
    if "course count" in reason or "course_count" in reason:
        return (
            "course_membership_count_source",
            "invalid_course_membership_count_source",
            unsafe_conflict_count,
        )
    if "classroom" in reason or "participant" in reason:
        return (
            "classroom_identity_lifecycle_or_access_source",
            "invalid_classroom_source",
            unsafe_conflict_count,
        )
    if "course family" in reason or "ownership" in reason or "teacher_id" in reason:
        return (
            "course_family_identity_or_ownership_source",
            "invalid_course_family_source",
            unsafe_conflict_count,
        )
    return (
        "projection_composition",
        "invalid_projection_source",
        unsafe_conflict_count,
    )


async def read_teacher_course_family_operational_index(
    *,
    teacher_id: str,
) -> schemas.TeacherCourseFamilyOperationalIndexResponse:
    attempt = observability.start_projection()
    evidence: dict[str, Any] | None = None
    try:
        rows = await (
            operational_index_repo.list_teacher_course_family_operational_source_rows(
                teacher_id
            )
        )
    except Exception:
        observability.fail_projection(
            attempt,
            failure_boundary="composite_source_execution",
            failure_code="composite_source_execution_failure",
        )
        raise

    try:
        families = _collect_families(rows, teacher_id=teacher_id)
    except TeacherCourseFamilyOperationalIndexSourceError as exc:
        failure_boundary, failure_code, unsafe_conflict_count = (
            _validation_failure_boundary(exc)
        )
        observability.fail_projection(
            attempt,
            failure_boundary=failure_boundary,
            failure_code=failure_code,
            fields={"unsafe_conflict_count": unsafe_conflict_count},
        )
        raise

    try:
        items = [_project_family(family) for family in families]
        if len({str(item.course_family_id) for item in items}) != len(items):
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "duplicate Course Family identity in operational index"
            )
        response = schemas.TeacherCourseFamilyOperationalIndexResponse(items=items)
        payload_size_bytes = len(response.model_dump_json().encode("utf-8"))
        evidence = _projection_evidence(
            rows=rows,
            families=families,
            items=items,
            payload_size_bytes=payload_size_bytes,
        )
        if not evidence["completeness_valid"]:
            raise TeacherCourseFamilyOperationalIndexSourceError(
                "operational index completeness invariant failed"
            )
    except Exception as exc:
        ordering_preservation_failed = bool(
            evidence is not None and not evidence["ordering_valid"]
        )
        observability.fail_projection(
            attempt,
            failure_boundary="operational_state_or_projection_composition",
            failure_code=(
                "repository_order_preservation_failed"
                if ordering_preservation_failed
                else observability.safe_exception_class(exc)
            ),
            fields=(
                {
                    "ordering_valid": evidence["ordering_valid"],
                    "completeness_valid": evidence["completeness_valid"],
                }
                if evidence is not None
                else None
            ),
        )
        raise

    observability.complete_projection(attempt, fields=evidence)
    return response
