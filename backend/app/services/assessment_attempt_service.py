
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Mapping

from ..db import pool
from ..assessment_sources import canonical_source_lesson_id
from ..repositories import assessment_attempts as attempts_repo
from ..repositories import assessments as assessments_repo
from . import assessment_gate_service as gate
from .assessment_question_validation import (
    AssessmentQuestionValidationError, validate_answer_selection, validate_bank,
)

DIPLOMA_COOLDOWN = timedelta(hours=24)
"""ASMT01 §7, decided value; an amendment changes it, never a setting."""

GRADING_SOURCE = "backend_key_v1"

SCOPE_FAMILY = "family"

AUTHORITY_TEACHER = "teacher"
AUTHORITY_AVELI = "aveli"

REFUSAL_GATE_CLOSED = "gate_closed"
REFUSAL_COOLDOWN_ACTIVE = "cooldown_active"
REFUSAL_CONDUCT_NOT_ACCEPTED = "conduct_not_accepted"
REFUSAL_VERSION_RETIRED = "version_retired"
REFUSAL_VERSION_MISSING = "version_missing"
REFUSAL_AVELI_PART_MISSING = "aveli_part_missing"
REFUSAL_BANK_TOO_SMALL = "bank_too_small"
REFUSAL_ALREADY_SUBMITTED = "already_submitted"
REFUSAL_ANSWERS_INVALID = "answers_invalid"
REFUSAL_DIPLOMA_NOT_READY = "diploma_not_ready"
REFUSAL_INTEGRITY_INVALID = "assessment_integrity_invalid"
REFUSAL_RESULT_UNAVAILABLE = "assessment_result_unavailable"
REFUSAL_FAMILY_NOT_ELIGIBLE = "family_not_diploma_eligible"

# Keys that never appear in anything this module returns (Law 9, Law 3).
FORBIDDEN_RESULT_KEYS = frozenset({"correct", "answer_keys", "keys"})
FORBIDDEN_DIPLOMA_RESULT_KEYS = frozenset({"wrong_positions", "explanation", "correct_count"})

class AssessmentAttemptRefusedError(RuntimeError):
    """A start or a submission refused by law; ``reason`` is the code, ``payload`` its facts."""

    def __init__(self, reason: str, **payload: Any) -> None:
        super().__init__(f"assessment attempt refused: {reason}")
        self.reason = reason
        self.payload = payload


class GradingInvariantError(RuntimeError):
    """A served question without a key, or a key for nothing served (Law 21: refuse, never guess)."""


_rng = random.SystemRandom()


async def _db_now(conn: Any) -> datetime:
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute("select clock_timestamp()")
        row = await cur.fetchone()
    return row[0]


def _ids(values: Any) -> list[str]:
    return [str(value) for value in (values or [])]


def _served_shape(question: Mapping[str, Any], *, n: int, authority: str) -> dict[str, Any]:
    """What a learner receives at start: identity, prompt and options; no key, no explanation."""
    return {
        "n": n,
        "id": str(question["id"]),
        "kind": str(question["kind"]),
        "prompt": question["prompt"],
        "options": question["options"],
        "authority": authority,
    }


def _assert_forbidden_absent(payload: Any, forbidden: frozenset[str]) -> None:
    if isinstance(payload, Mapping):
        present = forbidden & set(payload.keys())
        if present:
            raise RuntimeError(
                "attempt payload must never carry: " + ", ".join(sorted(present))
            )
        for value in payload.values():
            _assert_forbidden_absent(value, forbidden)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _assert_forbidden_absent(value, forbidden)


async def _current_version_or_refuse(
    *, assessment: Mapping[str, Any], conn: Any
) -> dict[str, Any]:
    assessment_id = str(assessment["id"])
    current, latest = await assessments_repo.published_version_for_binding(assessment_id=assessment_id, conn=conn)
    if current is not None and str(assessment.get("status")) != "retired":
        return current
    if latest is not None:
        raise AssessmentAttemptRefusedError(REFUSAL_VERSION_RETIRED, assessment_id=assessment_id)
    raise AssessmentAttemptRefusedError(REFUSAL_VERSION_MISSING, assessment_id=assessment_id)


async def _gate_or_refuse(
    *, user_id: str, assessment: Mapping[str, Any], conn: Any, allow_prior_pass: bool = False
) -> dict[str, Any]:
    """The placement's gate row for the learner; anything but ``ready`` refuses."""
    assessment_id = str(assessment["id"])
    if str(assessment["scope"]) == SCOPE_FAMILY:
        projection = await gate.project_diploma_gate(
            user_id=user_id, course_family_id=str(assessment["course_family_id"]), conn=conn, ignore_prior_pass=allow_prior_pass
        )
    else:
        rows = await gate.project_course_assessments(
            user_id=user_id, course_id=str(assessment["course_id"]), conn=conn
        )
        projection = next(
            (row for row in rows if str(row["assessment"]["id"]) == assessment_id), None
        )
    if projection is None:
        raise AssessmentAttemptRefusedError(REFUSAL_VERSION_MISSING, assessment_id=assessment_id)
    if (
        str(assessment["scope"]) == SCOPE_FAMILY
        and projection.get("learner_state") != gate.GATE_PASSED
        and projection["issuance_readiness"]["state"] != gate.GATE_READY
    ):
        raise AssessmentAttemptRefusedError(
            REFUSAL_DIPLOMA_NOT_READY,
            issuance_readiness=projection["issuance_readiness"],
        )
    if projection["state"] != gate.GATE_READY:
        raise AssessmentAttemptRefusedError(
            REFUSAL_GATE_CLOSED,
            assessment_id=assessment_id,
            state=projection["state"],
            items=projection.get("items"),
            checklist=projection.get("checklist"),
        )
    return projection


def _integrity_refusal(
    *, operation: str, violation_class: str = "structure",
    assessment: Mapping[str, Any] | None = None,
    version: Mapping[str, Any] | None = None,
    attempt: Mapping[str, Any] | None = None,
) -> AssessmentAttemptRefusedError:
    from .assessment_integrity_triage import record_integrity_refusal

    correlation = record_integrity_refusal(
        operation=operation, violation_class=violation_class,
        assessment_id=str(assessment["id"]) if assessment else None,
        version_id=str(version["id"]) if version else None,
        attempt_id=str(attempt["id"]) if attempt else None,
    )
    return AssessmentAttemptRefusedError(
        REFUSAL_RESULT_UNAVAILABLE if operation == "result" else REFUSAL_INTEGRITY_INVALID,
        correlation_id=correlation,
    )


async def _teacher_snapshot(
    *, assessment: Mapping[str, Any], version: Mapping[str, Any], conn: Any,
    operation: str, attempt: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[Any]]]:
    questions = await assessments_repo.list_version_questions(version_id=str(version["id"]), conn=conn)
    keys = await assessments_repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=conn)
    try:
        validate_bank(scope=str(assessment["scope"]), bank_authority=AUTHORITY_TEACHER,
                      questions=questions, answer_keys=keys)
    except AssessmentQuestionValidationError:
        raise _integrity_refusal(operation=operation, assessment=assessment, version=version, attempt=attempt) from None
    # Published rows are immutable. Compare their original content digest without
    # consulting today's lessons, readiness, optional tests or family size.
    if (not version.get("published_at") or not questions
            or version.get("question_bank_hash") != assessments_repo._question_bank_hash(questions, keys)):
        raise _integrity_refusal(
            operation=operation, violation_class="bank_hash", assessment=assessment, version=version, attempt=attempt
        )
    pinned_lessons = set(_ids(version.get("lesson_ids")))
    if any(q.get("authored_by_authority") != AUTHORITY_TEACHER
           or str(q["version_id"]) != str(version["id"])
           or (q["source_block_ref"] != {}
               and canonical_source_lesson_id(q["source_block_ref"]) not in pinned_lessons)
           or q.get("approved_at") is None or q.get("approved_by") is None for q in questions):
        raise _integrity_refusal(
            operation=operation, violation_class="membership", assessment=assessment, version=version, attempt=attempt
        )
    return questions, keys


async def _validate_aveli(
    *, questions: list[dict[str, Any]], conn: Any, operation: str,
    assessment: Mapping[str, Any], version: Mapping[str, Any],
    attempt: Mapping[str, Any] | None = None,
) -> dict[str, list[Any]]:
    keys = await assessments_repo.get_aveli_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=conn)
    try:
        validate_bank(scope=SCOPE_FAMILY, bank_authority=AUTHORITY_AVELI,
                      questions=questions, answer_keys=keys)
    except AssessmentQuestionValidationError:
        raise _integrity_refusal(operation=operation, assessment=assessment, version=version, attempt=attempt) from None
    if (not questions or len({q["version"] for q in questions}) != 1
            or any(q["status"] != "published" or q.get("approved_at") is None
                   or q.get("approved_by") is None for q in questions)):
        raise _integrity_refusal(
            operation=operation, violation_class="membership", assessment=assessment, version=version, attempt=attempt
        )
    members = await assessments_repo.list_aveli_version_questions(version=questions[0]["version"], conn=conn)
    if {str(q["id"]) for q in members} != {str(q["id"]) for q in questions}:
        raise _integrity_refusal(
            operation=operation, violation_class="membership", assessment=assessment, version=version, attempt=attempt
        )
    head = await assessments_repo.get_aveli_bank_version(version=questions[0]["version"], conn=conn)
    if head is not None:
        if (not head["seal_valid"]
                or [str(value) for value in head["question_ids"] or []] != [str(q["id"]) for q in questions]):
            raise _integrity_refusal(
                operation=operation,
                violation_class="bank_hash",
                assessment=assessment,
                version=version,
                attempt=attempt,
            )
    else:
        # Older accepted attempts may predate heads. Preserve their passive
        # structural/member checks; never fabricate an adoption on this path.
        async with conn.cursor() as cur:
            await cur.execute("select app.assessment_protocol_is_enforced()")
            enforced = (await cur.fetchone())[0]
        if attempt is None or enforced:
            raise _integrity_refusal(
                operation=operation,
                violation_class="bank_hash",
                assessment=assessment,
                version=version,
                attempt=attempt,
            )
    return keys


async def _draw(
    *, assessment: Mapping[str, Any], version: Mapping[str, Any], conn: Any
) -> tuple[list[str], list[dict[str, Any]]]:
    """Validate the entire immutable bank before drawing; never filter bad rows."""
    is_family = str(assessment["scope"]) == SCOPE_FAMILY
    bank, _ = await _teacher_snapshot(assessment=assessment, version=version, conn=conn, operation="start")
    draw_size = assessment["served_question_count"]
    if type(draw_size) is not int or (is_family and not 20 <= draw_size <= 25) or (not is_family and draw_size != 5):
        raise _integrity_refusal(operation="start", assessment=assessment, version=version)
    minimum = 3 * draw_size if is_family else 25
    if len(bank) < minimum:
        raise AssessmentAttemptRefusedError(
            REFUSAL_BANK_TOO_SMALL, assessment_id=str(assessment["id"]), bank=len(bank), draw=draw_size
        )
    if await assessments_repo.get_aveli_questions_by_ids(question_ids=[str(q["id"]) for q in bank], conn=conn):
        raise _integrity_refusal(
            operation="start", violation_class="membership", assessment=assessment, version=version
        )
    drawn = _rng.sample(bank, draw_size)
    served = [_served_shape(q, n=index, authority=AUTHORITY_TEACHER)
              for index, q in enumerate(drawn, start=1)]
    if is_family:
        aveli = await assessments_repo.list_published_aveli_conduct_questions(conn=conn)
        if not aveli:
            head = await assessments_repo.latest_published_aveli_bank_version(conn=conn)
            if head is not None and not head["seal_valid"]:
                raise _integrity_refusal(
                    operation="start", violation_class="bank_hash", assessment=assessment, version=version
                )
            raise AssessmentAttemptRefusedError(REFUSAL_AVELI_PART_MISSING, assessment_id=str(assessment["id"]))
        await _validate_aveli(questions=aveli, conn=conn, operation="start", assessment=assessment, version=version)
        if await assessments_repo.get_questions_by_ids(question_ids=[str(q["id"]) for q in aveli], conn=conn):
            raise _integrity_refusal(
                operation="start", violation_class="membership", assessment=assessment, version=version
            )
        for q in aveli:
            served.append(_served_shape(q, n=len(served) + 1, authority=AUTHORITY_AVELI))
    _assert_forbidden_absent(served, FORBIDDEN_RESULT_KEYS)
    return [q["id"] for q in served], served


async def start(
    *,
    user_id: str,
    assessment_id: str,
    conduct_accepted: bool = False,
    command_id: str | None = None,
    conduct_text_version: int | None = None,
    conn: Any | None = None,
    restart_target: dict[str, Any] | None = None,
    new_start_access: Callable[..., Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Starts an attempt for the learner and returns it with the served questions.

    Refuses with ``version_retired`` / ``version_missing`` (ACA01 §3.2, Law 21),
    ``gate_closed`` with the gate's state and what is missing (Law 11), and for the
    diploma test ``cooldown_active`` with ``next_attempt_at`` (Law 3) and
    ``conduct_not_accepted`` (Law 18). The acceptance timestamp is the server's, never the
    client's.
    """
    assessment = await assessments_repo.get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment is not None and str(assessment["scope"]) == SCOPE_FAMILY:
        from . import assessment_attempt_lifecycle_service as lifecycle

        return await lifecycle.start(
            user_id=user_id,
            assessment_id=assessment_id,
            command_id=command_id,
            conduct_accepted=conduct_accepted,
            conduct_text_version=conduct_text_version,
            conn=conn,
            new_start_access=new_start_access,
            restart_target=restart_target,
        )
    if conn is not None:
        return await _start(user_id=user_id, assessment_id=assessment_id, conduct_accepted=conduct_accepted, conn=conn)
    async with pool.connection() as active_conn:  # type: ignore
        async with active_conn.transaction():  # type: ignore[attr-defined]
            return await _start(
                user_id=user_id, assessment_id=assessment_id, conduct_accepted=conduct_accepted, conn=active_conn
            )


async def _start(*, user_id: str, assessment_id: str, conduct_accepted: bool, conn: Any) -> dict[str, Any]:
    assessment = await assessments_repo.get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment is None:
        raise assessments_repo.AssessmentNotFoundError()
    discovered_family = str(assessment["course_family_id"])
    await assessments_repo.reserve_assessment_references(
        course_family_id=discovered_family, subject_ids=[user_id], conn=conn,
    )
    await assessments_repo.lock_assessment_family(course_family_id=discovered_family, conn=conn)
    assessment = await assessments_repo.lock_assessment_candidate(assessment_id=assessment_id, conn=conn)
    if str(assessment["course_family_id"]) != discovered_family:
        # Published placement identity cannot move. A draft concurrently moved
        # through a source writer has no startable version under these locks.
        raise AssessmentAttemptRefusedError(REFUSAL_VERSION_MISSING, assessment_id=assessment_id)
    version = await _current_version_or_refuse(assessment=assessment, conn=conn)
    if str(assessment["scope"]) == SCOPE_FAMILY:
        raise AssessmentAttemptRefusedError("client_refresh_required")
    await _gate_or_refuse(user_id=user_id, assessment=assessment, conn=conn)
    served_ids, served = await _draw(assessment=assessment, version=version, conn=conn)
    attempt = await attempts_repo.create_attempt(
        user_id=user_id,
        version_id=str(version["id"]),
        served_question_ids=served_ids,
        conduct_accepted_at=None,
        conn=conn,
    )
    return {
        "attempt": {
            "id": str(attempt["id"]),
            "assessment_id": assessment_id,
            "version_id": str(attempt["version_id"]),
            "scope": str(assessment["scope"]),
            "started_at": attempt["started_at"],
            "question_count": int(attempt["question_count"]),
            "conduct_accepted_at": attempt["conduct_accepted_at"],
        },
        "questions": served,
    }


def _normalize_answers(
    *, answers: Any, served_ids: list[str], questions: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[int]]:
    if not isinstance(answers, dict):
        raise AssessmentAttemptRefusedError(REFUSAL_ANSWERS_INVALID)
    served = set(served_ids)
    normalized: dict[str, list[int]] = {}
    for question_id, selection in answers.items():
        if not isinstance(question_id, str) or question_id not in served:
            raise AssessmentAttemptRefusedError(REFUSAL_ANSWERS_INVALID)
        try:
            validate_answer_selection(question=questions[question_id], selection=selection)
        except AssessmentQuestionValidationError:
            raise AssessmentAttemptRefusedError(REFUSAL_ANSWERS_INVALID) from None
        normalized[question_id] = sorted(selection)
    return normalized


async def _keys_for(
    *, served_ids: list[str], assessment: Mapping[str, Any], version: Mapping[str, Any],
    attempt: Mapping[str, Any], operation: str, conn: Any,
) -> tuple[dict[str, list[Any]], dict[str, dict[str, Any]]]:
    if not served_ids or len(served_ids) != len(set(served_ids)) or len(served_ids) != attempt["question_count"]:
        raise _integrity_refusal(
            operation=operation,
            violation_class="attempt_binding",
            assessment=assessment,
            version=version,
            attempt=attempt,
        )
    teacher_rows, teacher_keys = await _teacher_snapshot(
        assessment=assessment, version=version, attempt=attempt, operation=operation, conn=conn
    )
    questions = {str(q["id"]): q for q in teacher_rows if str(q["id"]) in served_ids}
    keys = {qid: teacher_keys[qid] for qid in questions}
    remaining = [qid for qid in served_ids if qid not in questions]
    all_teacher = await assessments_repo.get_questions_by_ids(question_ids=served_ids, conn=conn)
    all_aveli = await assessments_repo.get_aveli_questions_by_ids(question_ids=served_ids, conn=conn)
    if (any(str(q["version_id"]) != str(version["id"]) for q in all_teacher)
            or {str(q["id"]) for q in all_teacher} & {str(q["id"]) for q in all_aveli}):
        raise _integrity_refusal(
            operation=operation, violation_class="membership", assessment=assessment, version=version, attempt=attempt
        )
    if str(assessment["scope"]) != SCOPE_FAMILY:
        if remaining or all_aveli or len(served_ids) != 5:
            raise _integrity_refusal(
                operation=operation,
                violation_class="membership",
                assessment=assessment,
                version=version,
                attempt=attempt,
            )
    else:
        aveli_rows = all_aveli
        if {str(q["id"]) for q in aveli_rows} != set(remaining) or not 20 <= len(questions) <= 25:
            raise _integrity_refusal(
                operation=operation,
                violation_class="membership",
                assessment=assessment,
                version=version,
                attempt=attempt,
            )
        keys.update(
            await _validate_aveli(
                questions=aveli_rows,
                conn=conn,
                operation=operation,
                assessment=assessment,
                version=version,
                attempt=attempt,
            )
        )
        questions.update({str(q["id"]): q for q in aveli_rows})
    return keys, questions


def _grade(*, served_ids: list[str], answers: Mapping[str, list[int]], keys: Mapping[str, list[Any]]) -> list[str]:
    """Grade validated input. Even an accidental direct call cannot pass empty keys."""
    wrong: list[str] = []
    for question_id in served_ids:
        expected = keys.get(question_id)
        if (not isinstance(expected, list) or not expected
                or any(type(i) is not int or i < 0 for i in expected)
                or len(expected) != len(set(expected))):
            raise GradingInvariantError("invalid grading key")
        given = answers.get(question_id, [])
        if (not isinstance(given, list) or any(type(i) is not int or i < 0 for i in given)
                or len(given) != len(set(given))):
            raise AssessmentAttemptRefusedError(REFUSAL_ANSWERS_INVALID)
        if sorted(given) != sorted(expected):
            wrong.append(question_id)
    return wrong


def _subtest_result(
    *, attempt: Mapping[str, Any], wrong_ids: list[str], questions: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    served_ids = _ids(attempt["served_question_ids"])
    wrong_positions = []
    for question_id in wrong_ids:
        question = questions[question_id]
        block = question["source_block_ref"]
        wrong_positions.append(
            {
                "position": served_ids.index(question_id) + 1,
                "question_id": question_id,
                "lesson_id": canonical_source_lesson_id(block),
                "source_block_ref": block,
                "explanation": question.get("explanation"),
            }
        )
    result = {
        "scope": "subtest",
        "attempt_id": str(attempt["id"]),
        "submitted_at": attempt["submitted_at"],
        "correct_count": int(attempt["correct_count"]),
        "question_count": int(attempt["question_count"]),
        "passed": bool(attempt["passed"]),
        "wrong_positions": wrong_positions,
    }
    _assert_forbidden_absent(result, FORBIDDEN_RESULT_KEYS)
    return result


def _diploma_result(*, attempt: Mapping[str, Any], credential: dict[str, Any] | None) -> dict[str, Any]:
    if bool(attempt["passed"]) and credential is None:
        raise _integrity_refusal(operation="result", violation_class="historical_result", attempt=attempt)
    question_count = int(attempt["question_count"])
    correct_count = int(attempt["correct_count"])
    passed = bool(attempt["passed"])
    result: dict[str, Any] = {
        "scope": SCOPE_FAMILY,
        "attempt_id": str(attempt["id"]),
        "submitted_at": attempt["submitted_at"],
        "percent_correct": (100 * correct_count) // question_count if question_count else 0,
        "passed": passed,
    }
    if not passed:
        result["next_attempt_at"] = attempt["submitted_at"] + DIPLOMA_COOLDOWN
    else:
        result["credential"] = credential
    _assert_forbidden_absent(result, FORBIDDEN_RESULT_KEYS | FORBIDDEN_DIPLOMA_RESULT_KEYS)
    return result


async def submit(
    *,
    user_id: str,
    attempt_id: str,
    answers: Any,
    conn: Any | None = None,
) -> dict[str, Any]:

    async def execute(conn: Any) -> dict[str, Any]:
        attempt = await attempts_repo.get_attempt(attempt_id=attempt_id, conn=conn)
        if attempt is None or str(attempt["user_id"]) != str(user_id):
            raise attempts_repo.AttemptNotFoundError()
        if attempt["submitted_at"] is not None:
            raise AssessmentAttemptRefusedError(REFUSAL_ALREADY_SUBMITTED, attempt_id=attempt_id)
        version = await assessments_repo.get_version(version_id=str(attempt["version_id"]), conn=conn)
        if version is None:
            raise _integrity_refusal(operation="submit", violation_class="attempt_binding", attempt=attempt)
        assessment = await assessments_repo.get_assessment(
            assessment_id=str(version["assessment_id"]), conn=conn
        )
        if assessment is None:
            raise _integrity_refusal(
                operation="submit", violation_class="attempt_binding", attempt=attempt, version=version
            )
        if str(assessment["scope"]) == SCOPE_FAMILY:
            from . import assessment_attempt_lifecycle_service as lifecycle
            attempt, assessment, version = await lifecycle._context(
                user_id=user_id, attempt_id=attempt_id, conn=conn, lock=True)
            if attempt["submitted_at"] is not None:
                raise AssessmentAttemptRefusedError(REFUSAL_ALREADY_SUBMITTED, attempt_id=attempt_id)
            if await attempts_repo.get_closure(attempt_id=attempt_id, conn=conn) is not None:
                raise AssessmentAttemptRefusedError("attempt_closed", attempt_id=attempt_id)
            await lifecycle.require_binding(
                attempt=attempt, assessment=assessment, version=version, conn=conn, operation="submit"
            )
            from . import diploma_assessment_bridge as dpp_bridge
            await dpp_bridge.round_for_attempt(conn, attempt=attempt, family_id=str(assessment["course_family_id"]), required=True)
        served_ids = _ids(attempt["served_question_ids"])
        keys, questions = await _keys_for(
            served_ids=served_ids,
            assessment=assessment,
            version=version,
            attempt=attempt,
            operation="submit",
            conn=conn,
        )
        normalized = _normalize_answers(answers=answers, served_ids=served_ids, questions=questions)
        wrong_ids = _grade(served_ids=served_ids, answers=normalized, keys=keys)
        correct_count = len(served_ids) - len(wrong_ids)
        passed = correct_count == len(served_ids)  # Law 2: all, never a threshold
        try:
            submitted = await attempts_repo.submit_attempt(
                attempt_id=attempt_id,
                answers=normalized,
                correct_count=correct_count,
                passed=passed,
                grading_source=GRADING_SOURCE,
                conn=conn,
            )
        except attempts_repo.AttemptAlreadySubmittedError as exc:
            raise AssessmentAttemptRefusedError(REFUSAL_ALREADY_SUBMITTED, attempt_id=attempt_id) from exc
        except attempts_repo.AttemptClosedError as exc:
            raise AssessmentAttemptRefusedError("attempt_closed", attempt_id=attempt_id) from exc
        if str(assessment["scope"]) == SCOPE_FAMILY:
            credential = None
            if passed:
                from . import diploma_requirements, diploma_assessment_bridge
                await diploma_requirements.bind_pass(conn, user_id, str(assessment["course_family_id"]), attempt_id)
                return await diploma_assessment_bridge.passed_result(conn, attempt=submitted, family_id=str(assessment["course_family_id"]), credential=None)
            return _diploma_result(attempt=submitted, credential=credential)
        return _subtest_result(attempt=submitted, wrong_ids=wrong_ids, questions=questions)

    from . import assessment_attempt_lifecycle_service as lifecycle
    return await lifecycle._run(conn, execute)


async def _require_active_reader(*, user_id: str, conn: Any) -> None:
    """Retained audit facts are not a closed account's personal result surface.

    Recheck canonical identity after assembling the projection: authentication
    may have completed before a concurrent account closure. This final SELECT
    is read-only and takes no late subject lock behind a family/domain lock.
    """
    async with conn.cursor() as cur:
        await cur.execute("""select 1 from app.auth_subjects where user_id=%s::uuid
            and deletion_state::text='active' and tombstoned_at is null""", (user_id,))
        if await cur.fetchone() is None:
            raise AssessmentAttemptRefusedError("access_denied")


async def read_result(*, user_id: str, attempt_id: str, conn: Any | None = None) -> dict[str, Any] | None:

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        attempt = await attempts_repo.get_attempt(attempt_id=attempt_id, conn=active_conn)
        if attempt is None or str(attempt["user_id"]) != str(user_id):
            raise attempts_repo.AttemptNotFoundError()
        if attempt["submitted_at"] is None:
            return None
        version = await assessments_repo.get_version(version_id=str(attempt["version_id"]), conn=active_conn)
        assessment = (
            await assessments_repo.get_assessment(assessment_id=str(version["assessment_id"]), conn=active_conn)
            if version is not None
            else None
        )
        if assessment is None:
            raise _integrity_refusal(operation="result", violation_class="historical_result", attempt=attempt)
        if str(assessment["scope"]) == SCOPE_FAMILY:
            # An uncertain submit is resolved by reading this same attempt. Return
            # its original issuance, never a new draw or another family's diploma.
            from ..repositories import credentials as credentials_repo
            from .credential_service import credential_summary, CredentialResultUnavailableError

            credential = await credentials_repo.get_credential_by_attempt(
                attempt_id=attempt_id, conn=active_conn
            )
            try:
                if credential is not None and (
                    str(credential.get("assessment_attempt_id")) != str(attempt["id"])
                    or str(credential.get("assessment_version_id")) != str(version["id"])
                    or str(credential.get("user_id")) != str(attempt["user_id"])
                    or str(credential.get("course_family_id")) != str(assessment["course_family_id"])
                    or attempt["passed"] is not True
                ):
                    raise CredentialResultUnavailableError()
                summary = credential_summary(credential, assessment_version=version["version"]) if credential is not None else None
                if attempt["passed"]:
                    from . import diploma_assessment_bridge
                    return await diploma_assessment_bridge.passed_result(active_conn, attempt=attempt, family_id=str(assessment["course_family_id"]), credential=summary)
                return _diploma_result(attempt=attempt, credential=summary)
            except CredentialResultUnavailableError:
                raise _integrity_refusal(
                    operation="result",
                    violation_class="historical_result",
                    attempt=attempt,
                    assessment=assessment,
                    version=version,
                ) from None
        served_ids = _ids(attempt["served_question_ids"])
        keys, questions = await _keys_for(
            served_ids=served_ids,
            assessment=assessment,
            version=version,
            attempt=attempt,
            operation="result",
            conn=active_conn,
        )
        try:
            recorded_answers = _normalize_answers(
                answers=attempt["answers"], served_ids=served_ids, questions=questions
            )
        except AssessmentAttemptRefusedError:
            raise _integrity_refusal(operation="result", violation_class="historical_result", attempt=attempt) from None
        # Recover feedback from the verified immutable bank and original answers.
        # Never call the grader or replace the committed score/status on a GET.
        wrong_ids = [qid for qid in served_ids if sorted(recorded_answers.get(qid, [])) != sorted(keys[qid])]
        if (len(wrong_ids) != attempt["question_count"] - attempt["correct_count"]
                or attempt["passed"] != (attempt["correct_count"] == attempt["question_count"])):
            raise _integrity_refusal(operation="result", violation_class="historical_result", attempt=attempt)
        return _subtest_result(attempt=attempt, wrong_ids=wrong_ids, questions=questions)

    async def _checked_read(active_conn: Any) -> dict[str, Any] | None:
        result = await _execute(active_conn)
        await _require_active_reader(user_id=user_id, conn=active_conn)
        return result

    if conn is not None:
        return await _checked_read(conn)
    async with pool.connection() as active_conn:  # type: ignore
        return await _checked_read(active_conn)


async def read_lifecycle(*, user_id: str, attempt_id: str, conn: Any | None = None) -> dict[str, Any]:
    from . import assessment_attempt_lifecycle_service as lifecycle
    return await lifecycle.read_lifecycle(user_id=user_id, attempt_id=attempt_id, conn=conn)


async def read_family_state(*, user_id: str, course_family_id: str, conn: Any | None = None) -> dict[str, Any]:
    from . import assessment_attempt_lifecycle_service as lifecycle
    return await lifecycle.read_family_state(user_id=user_id, course_family_id=course_family_id, conn=conn)


async def cancel(*, user_id: str, attempt_id: str, command_id: str, conn: Any | None = None) -> dict[str, Any]:
    from . import assessment_attempt_lifecycle_service as lifecycle
    return await lifecycle.cancel(user_id=user_id, attempt_id=attempt_id, command_id=command_id, conn=conn)
