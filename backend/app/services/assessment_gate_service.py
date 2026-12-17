
from __future__ import annotations

from typing import Any

from ..repositories import assessment_attempts as attempts_repo
from ..repositories import assessments as assessments_repo
from ..repositories import lesson_completions as completions_repo
from . import assessment_readiness_service, courses_service

GATE_LOCKED = "locked"
GATE_READY = "ready"
GATE_PASSED = "passed"

ITEM_NOT_COMPLETED = "not_completed"
ITEM_LOCKED = "locked"
ITEM_CANNOT_COMPLETE = "cannot_complete"
ITEM_MUST_REPUBLISH = "must_republish"

ITEM_KIND_LESSON = "lesson"
ITEM_KIND_SUBTEST = "subtest"
ITEM_KIND_DIPLOMA_TEST = "diploma_test"

_STATUS_RETIRED = "retired"


def _ids(values: list[Any] | None) -> list[str]:
    return [str(value) for value in (values or [])]


class _CourseFacts:
    """Everything the gate needs about one course for one learner, read once."""

    def __init__(
        self,
        *,
        course_id: str,
        can_access: bool,
        unlock_position: int,
        completed_lesson_ids: set[str],
        empty_lesson_ids: set[str],
        lessons_by_id: dict[str, dict[str, Any]],
    ) -> None:
        self.course_id = course_id
        self.can_access = can_access
        self.unlock_position = unlock_position
        self.completed_lesson_ids = completed_lesson_ids
        self.empty_lesson_ids = empty_lesson_ids
        self.lessons_by_id = lessons_by_id

    def lesson_item_state(self, lesson_id: str) -> str | None:
        """None when the lesson is completed; otherwise one of the three lesson states."""
        if lesson_id in self.completed_lesson_ids:
            return None
        if lesson_id in self.empty_lesson_ids:
            return ITEM_CANNOT_COMPLETE
        lesson = self.lessons_by_id.get(lesson_id)
        position = int(lesson.get("position") or 0) if lesson else 0
        # The ordinal rule of the course access authority, read here and owned there.
        if not (self.can_access and 1 <= position <= self.unlock_position):
            return ITEM_LOCKED
        return ITEM_NOT_COMPLETED


async def _course_facts(
    *, user_id: str, course_id: str, lesson_ids: list[str], conn: Any | None
) -> _CourseFacts:
    access = await courses_service.read_canonical_course_access(
        user_id, course_id, conn=conn
    )
    enrollment = access.get("enrollment") or {}
    unlock_position = int(enrollment.get("current_unlock_position") or 0)
    completions = await completions_repo.list_course_lesson_completions(
        user_id=user_id, course_id=course_id, conn=conn
    )
    lessons = await assessments_repo.list_lessons_by_ids(lesson_ids=lesson_ids, conn=conn)
    empty = await assessments_repo.list_empty_lessons(lesson_ids=lesson_ids, conn=conn)
    return _CourseFacts(
        course_id=course_id,
        can_access=bool(access.get("can_access")),
        unlock_position=unlock_position,
        completed_lesson_ids={str(row["lesson_id"]) for row in completions},
        empty_lesson_ids=set(empty),
        lessons_by_id={str(row["id"]): row for row in lessons},
    )


async def _current_and_latest_version(
    *, assessment_id: str, conn: Any | None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(current published version or None, latest published version even if retired)."""
    return await assessments_repo.published_version_for_binding(
        assessment_id=assessment_id, conn=conn
    )


published_version_for_binding = _current_and_latest_version


def subtest_is_required(
    assessment: dict[str, Any], version: dict[str, Any] | None
) -> bool:
    """ACA03: only an active placement with a servable publication is required.

    A new draft leaves the current publication binding. A closed publication may
    remain visible on the course page, but is not a diploma or course-badge duty.
    """
    return (
        str(assessment.get("scope")) in {"lesson", "course"}
        and str(assessment.get("status")) != _STATUS_RETIRED
        and version is not None
        and version.get("published_at") is not None
        and version.get("retired_at") is None
    )


async def _passed_attempt(
    *, user_id: str, assessment_id: str, conn: Any | None
) -> dict[str, Any] | None:
    """The learner's latest passed attempt on any version of the placement.

    A pass on an earlier version keeps its standing when a later version is published
    (ASMT01 Law 8) and when its version is retired (ACA01 Law 8a).
    """
    attempts = await attempts_repo.list_attempts_for_assessment(
        user_id=user_id, assessment_id=assessment_id, conn=conn
    )
    for attempt in attempts:
        if attempt.get("passed") is True:
            return attempt
    return None


def _lesson_items(facts: _CourseFacts, lesson_ids: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for lesson_id in lesson_ids:
        state = facts.lesson_item_state(lesson_id)
        if state is not None:
            lesson = facts.lessons_by_id.get(lesson_id) or {}
            items.append(
                {"kind": ITEM_KIND_LESSON, "id": lesson_id, "state": state, "title": lesson.get("title")}
            )
    return items


async def _project_subtest(
    *,
    user_id: str,
    assessment: dict[str, Any],
    facts_by_course: dict[str, _CourseFacts],
    conn: Any | None,
) -> dict[str, Any] | None:
    """One sub-test's row for the learner, or None when the placement is retired or never published."""
    if str(assessment.get("status")) == _STATUS_RETIRED:
        return None
    assessment_id = str(assessment["id"])
    current, latest = await _current_and_latest_version(assessment_id=assessment_id, conn=conn)
    if latest is None:
        return None
    passed = await _passed_attempt(user_id=user_id, assessment_id=assessment_id, conn=conn)
    row: dict[str, Any] = {
        "assessment": assessment,
        "version": current if current is not None else latest,
        "state": GATE_LOCKED,
        "items": [],
        "passed_attempt": passed,
        "required": subtest_is_required(assessment, current),
    }
    if passed is not None:
        row["state"] = GATE_PASSED
        return row
    if current is None:
        row["items"] = [
            {
                "kind": ITEM_KIND_SUBTEST,
                "id": assessment_id,
                "state": ITEM_MUST_REPUBLISH,
                "title": assessment.get("title"),
            }
        ]
        return row
    course_id = str(assessment["course_id"])
    facts = facts_by_course.get(course_id)
    if facts is None:
        facts = await _course_facts(
            user_id=user_id, course_id=course_id, lesson_ids=_ids(current["lesson_ids"]), conn=conn
        )
        facts_by_course[course_id] = facts
    items = _lesson_items(facts, _ids(current["lesson_ids"]))
    row["items"] = items
    row["state"] = GATE_READY if not items else GATE_LOCKED
    return row


async def _placement_lesson_ids(
    *, assessments: list[dict[str, Any]], conn: Any | None
) -> list[str]:
    """The union of the current published lesson sets of the given placements."""
    lesson_ids: set[str] = set()
    for assessment in assessments:
        current = await assessments_repo.get_published_version(
            assessment_id=str(assessment["id"]), conn=conn
        )
        if current is not None:
            lesson_ids.update(_ids(current["lesson_ids"]))
    return sorted(lesson_ids)


async def project_course_assessments(
    *, user_id: str, course_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    assessments = await assessments_repo.list_course_assessments(course_id=course_id, conn=conn)
    lesson_ids = await _placement_lesson_ids(assessments=assessments, conn=conn)
    facts_by_course: dict[str, _CourseFacts] = {}
    if lesson_ids:
        facts_by_course[course_id] = await _course_facts(
            user_id=user_id, course_id=course_id, lesson_ids=lesson_ids, conn=conn
        )
    rows: list[dict[str, Any]] = []
    for assessment in assessments:
        row = await _project_subtest(
            user_id=user_id, assessment=assessment, facts_by_course=facts_by_course, conn=conn
        )
        if row is not None:
            rows.append(row)
    return rows


async def project_diploma_gate(
    *, user_id: str, course_family_id: str, conn: Any | None = None, ignore_prior_pass: bool = False
) -> dict[str, Any] | None:
    """DCSA01: compose learner truth and institutional readiness independently."""
    result = await _project_learner_diploma_gate(
        user_id=user_id, course_family_id=course_family_id, conn=conn, ignore_prior_pass=ignore_prior_pass
    )
    if result is None:
        return None
    result["learner_state"] = result["state"]
    readiness = await assessment_readiness_service.project(
        assessment=result["assessment"], version=result["version"], conn=conn
    )
    result["issuance_readiness"] = readiness
    if result["state"] == GATE_READY and readiness["state"] != GATE_READY:
        result["state"] = GATE_LOCKED
    return result


async def _project_learner_diploma_gate(
    *, user_id: str, course_family_id: str, conn: Any | None = None, ignore_prior_pass: bool = False
) -> dict[str, Any] | None:
    family_test = await assessments_repo.get_family_assessment(
        course_family_id=course_family_id, conn=conn
    )
    if family_test is None:
        return None
    current, latest = await _current_and_latest_version(
        assessment_id=str(family_test["id"]), conn=conn
    )
    eligibility = await assessments_repo.family_eligibility(
        course_family_id=course_family_id, conn=conn
    )
    courses = eligibility["courses"]
    result: dict[str, Any] = {
        "assessment": family_test,
        "version": current if current is not None else latest,
        "state": GATE_LOCKED,
        "checklist": [],
        "passed_attempt": None,
        "family_eligible": eligibility["eligible"],
        "family_step_count": len(courses),
    }
    if latest is None:
        # Never published: nothing to open. The route decides what to show.
        return result
    passed = await _passed_attempt(
        user_id=user_id, assessment_id=str(family_test["id"]), conn=conn
    )
    if conn is None:
        from ..db import pool
        async with pool.connection() as active:
            return await _project_learner_diploma_gate(user_id=user_id, course_family_id=course_family_id, conn=active, ignore_prior_pass=ignore_prior_pass)
    from ..repositories import diploma_requirements as dpp_repo
    current_round = await dpp_repo.current_round(conn, user_id, course_family_id)
    if current_round:
        chain = await dpp_repo.round_chain(conn, str(current_round["id"]))
        if chain["pin"]:
            from ..repositories import assessment_attempts as dpp_attempts
            passed = await dpp_attempts.get_attempt(attempt_id=str(chain["pin"]["passed_attempt_id"]), conn=conn)
        else:
            passed = None
    if ignore_prior_pass:
        passed = None
    if passed is not None:
        result["state"] = GATE_PASSED
        result["passed_attempt"] = passed
        return result
    if current is None:
        result["checklist"] = [
            {
                "course_id": None,
                "items": [
                    {
                        "kind": ITEM_KIND_DIPLOMA_TEST,
                        "id": str(family_test["id"]),
                        "state": ITEM_MUST_REPUBLISH,
                        "title": family_test.get("title"),
                    }
                ],
            }
        ]
        return result

    set_lesson_ids = _ids(current["lesson_ids"])
    lessons = await assessments_repo.list_lessons_by_ids(lesson_ids=set_lesson_ids, conn=conn)
    lesson_ids_by_course: dict[str, list[str]] = {}
    for lesson in lessons:
        lesson_ids_by_course.setdefault(str(lesson["course_id"]), []).append(str(lesson["id"]))
    checklist: list[dict[str, Any]] = []
    facts_by_course: dict[str, _CourseFacts] = {}
    for course in courses:
        course_id = str(course["id"])
        course_lesson_ids = lesson_ids_by_course.get(course_id, [])
        placements = await assessments_repo.list_course_assessments(course_id=course_id, conn=conn)
        placement_lesson_ids = await _placement_lesson_ids(assessments=placements, conn=conn)
        facts = await _course_facts(
            user_id=user_id,
            course_id=course_id,
            lesson_ids=sorted(set(course_lesson_ids) | set(placement_lesson_ids)),
            conn=conn,
        )
        facts_by_course[course_id] = facts
        items = _lesson_items(facts, course_lesson_ids)
        for assessment in placements:
            row = await _project_subtest(
                user_id=user_id, assessment=assessment, facts_by_course=facts_by_course, conn=conn
            )
            if row is None or not row["required"] or row["state"] == GATE_PASSED:
                continue
            if row["items"] and row["items"][0]["state"] == ITEM_MUST_REPUBLISH:
                items.append(row["items"][0])
            else:
                items.append(
                    {
                        "kind": ITEM_KIND_SUBTEST,
                        "id": str(assessment["id"]),
                        "state": ITEM_NOT_COMPLETED,
                        "title": assessment.get("title"),
                    }
                )
        checklist.append({"course_id": course_id, "title": course.get("title"), "items": items})
    missing = any(entry["items"] for entry in checklist)
    result["checklist"] = checklist
    result["state"] = GATE_LOCKED if missing or not eligibility["eligible"] else GATE_READY
    return result
