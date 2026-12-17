
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from ..repositories import assessment_attempts as attempts_repo
from ..repositories import assessments as assessments_repo
from ..repositories import credentials as credentials_repo
from ..utils.lesson_document_validator import _ALLOWED_BLOCK_TYPES
from . import assessment_attempt_service, assessment_readiness_service
from . import assessment_gate_service as gate
from . import assessment_presentation_service as text
from . import badge_projection_service, credential_conduct_service, credential_service


def _integer(value: Any, *, field: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise text.TextCatalogError(f"Missing or invalid canonical {field}")
    return value


def _required_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise text.TextCatalogError(f"Missing or invalid canonical {field}")
    return value


def _identity(value: Any, *, field: str) -> str:
    if value is None or not str(value).strip():
        raise text.TextCatalogError(f"Missing canonical {field}")
    return str(value)


def _assessment_shape(assessment: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": _identity(assessment.get("id"), field="assessment id"),
        "scope": _required_text(assessment.get("scope"), field="assessment scope"),
        "title": assessment.get("title"),
        "course_id": str(assessment["course_id"]) if assessment.get("course_id") else None,
        "lesson_id": str(assessment["lesson_id"]) if assessment.get("lesson_id") else None,
        "served_question_count": _integer(
            assessment.get("served_question_count"), field="draw size", minimum=1
        ),
    }


def _version_shape(version: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "id": _identity(version.get("id"), field="version id"),
        "version": _integer(version.get("version"), field="version", minimum=1),
    }


def question_payload(question: Mapping[str, Any]) -> dict[str, Any]:
    """Present the validated draw without changing its indexes or exposing keys."""
    kind = question.get("kind")
    if not isinstance(kind, str) or kind not in {"single", "multi", "boolean"}:
        raise text.TextCatalogError("Unknown served question kind")
    options = question.get("options")
    if not isinstance(options, list):
        raise text.TextCatalogError("Served question lacks options")
    if kind == "boolean":
        if len(options) != 2 or any(type(option) is not bool for option in options) or options[0] is options[1]:
            raise text.TextCatalogError("Served boolean lacks its original option pair")
        displayed = [text.render_text("assessment.learner.question.boolean." + str(option).lower())
                     for option in options]
    else:
        displayed = [_required_text(option, field="served option") for option in options]
    return {
        "id": _identity(question.get("id"), field="served question"),
        "n": _integer(question.get("n"), field="served question position", minimum=1),
        "kind": kind, "prompt": _required_text(question.get("prompt"), field="served prompt"),
        "options": displayed,
        "authority": _required_text(question.get("authority"), field="served authority"),
        "presentation": text.compose_presentation({"help": (
            "assessment.learner.question." + ("multi" if kind == "multi" else "single") + ".help", {},
        )}),
    }


def subtest_start_payload(started: Mapping[str, Any]) -> dict[str, Any]:
    attempt, questions = started.get("attempt"), started.get("questions")
    if not isinstance(attempt, Mapping) or attempt.get("scope") not in {"lesson", "course"}:
        raise text.TextCatalogError("Subtest start lacks its authorized attempt")
    if not isinstance(questions, list) or len(questions) != _integer(
        attempt.get("question_count"), field="attempt count", minimum=1
    ):
        raise text.TextCatalogError("Subtest start lacks its original draw")
    return {
        "attempt": {key: attempt[key] for key in (
            "id", "assessment_id", "version_id", "scope", "started_at", "question_count", "conduct_accepted_at",
        ) if key in attempt},
        "questions": [question_payload(question) for question in questions],
    }


def _source_block_number(source: Any, lesson: Mapping[str, Any]) -> int:
    """Resolve every supplied alias against the actual current lesson document."""
    if not isinstance(source, Mapping):
        raise text.TextCatalogError("Result lacks its source reference")
    source_lesson = source.get("lesson_id")
    if not isinstance(source_lesson, str):
        raise text.TextCatalogError("Result source lacks its lesson identity")
    try:
        source_lesson = str(UUID(source_lesson))
    except ValueError:
        raise text.TextCatalogError("Result source lesson identity is invalid") from None
    if source_lesson != str(lesson.get("id")):
        raise text.TextCatalogError("Result source lesson identity disagrees")
    document = lesson.get("content_document")
    blocks = document.get("blocks") if isinstance(document, Mapping) else None
    if not isinstance(blocks, list):
        raise text.TextCatalogError("Result source document is unavailable")
    indexes = []
    for key in ("block", "block_index"):
        if key in source:
            index = source[key]
            if type(index) is not int or not 0 <= index < len(blocks):
                raise text.TextCatalogError("Result source block index is unavailable")
            indexes.append(index)
    if "block_id" in source:
        block_id = source["block_id"]
        if not isinstance(block_id, str) or not block_id.strip():
            raise text.TextCatalogError("Result source block identity is unavailable")
        matches = [n for n, block in enumerate(blocks)
                   if isinstance(block, Mapping) and block.get("id") == block_id]
        if len(matches) != 1:
            raise text.TextCatalogError("Result source block identity is missing or ambiguous")
        indexes.append(matches[0])
    if not indexes or len(set(indexes)) != 1:
        raise text.TextCatalogError("Result source block aliases disagree")
    block = blocks[indexes[0]]
    if (not isinstance(block, Mapping) or not isinstance(block.get("type"), str)
            or block["type"] not in _ALLOWED_BLOCK_TYPES):
        raise text.TextCatalogError("Result source block is unavailable")
    return indexes[0] + 1


async def _lessons(lesson_ids: list[str]) -> dict[str, Mapping[str, Any]]:
    if not lesson_ids:
        return {}
    ids = list(dict.fromkeys(lesson_ids))
    rows = await assessments_repo.list_lessons_by_ids(lesson_ids=ids)
    by_id = {str(row["id"]): row for row in rows}
    if set(by_id) != set(ids):
        raise text.TextCatalogError("Canonical presentation lesson is missing")
    return by_id


def _lesson(
    lessons: Mapping[str, Mapping[str, Any]], lesson_id: Any, *, course_id: str
) -> Mapping[str, Any]:
    lesson = lessons.get(_identity(lesson_id, field="lesson id"))
    if lesson is None or str(lesson.get("course_id")) != course_id:
        raise text.TextCatalogError("Presentation lesson does not belong to the authorized course")
    return lesson


def _lesson_position(lesson: Mapping[str, Any]) -> int:
    return _integer(lesson.get("position"), field="lesson position", minimum=1)


def _item(
    item: Mapping[str, Any], *, lessons: Mapping[str, Mapping[str, Any]], course_id: str | None
) -> dict[str, Any]:
    state = item.get("state")
    if state not in {"not_completed", "locked", "cannot_complete", "must_republish"}:
        raise text.TextCatalogError("Unknown canonical checklist item state")
    result = dict(item)
    if item.get("kind") == "lesson":
        if course_id is None:
            raise text.TextCatalogError("Checklist lesson lacks its authorized course")
        lesson = _lesson(lessons, item.get("id"), course_id=course_id)
        result["title"] = _required_text(lesson.get("lesson_title"), field="lesson title")
        result["position"] = _lesson_position(lesson)
    elif item.get("kind") == "diploma_test":
        # A retired candidate's authored placement title is still a proposal.
        result["title"] = text.render_text("assessment.learner.gate.row.title_pending")
    elif item.get("kind") != "subtest":
        raise text.TextCatalogError("Unknown canonical checklist item kind")
    result["presentation"] = text.compose_presentation({
        "status": (f"assessment.learner.gate.item.{state}", {}),
    })
    return result


SCOPE_COURSE = "course"
SCOPE_LESSON = "lesson"

STEP_END_SUBTEST = "subtest"
STEP_END_DIPLOMA = "diploma"
STEP_END_NONE = "none"


def _step_number(facts: Mapping[str, Any] | None) -> int | None:
    """Return the one-based step number in the family, or None for the introduction."""
    premium_step = (facts or {}).get("premium_step")
    index = premium_step.get("index") if isinstance(premium_step, Mapping) else None
    return index if type(index) is int and index >= 1 else None


async def course_rows(
    *, user_id: str, course_id: str, family: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Order rows by eligibility checks, with placement and introductory course details resolved on the server."""
    projected = await gate.project_course_assessments(user_id=user_id, course_id=course_id)
    step_number: int | None = None
    if any(str(row["assessment"].get("scope")) == SCOPE_COURSE for row in projected):
        facts = family if family is not None else await assessments_repo.family_facts(course_id=course_id)
        step_number = _step_number(facts)
    lesson_ids: list[str] = []
    for row in projected:
        assessment, version = row["assessment"], row["version"]
        if str(assessment.get("course_id")) != course_id:
            raise text.TextCatalogError("Projected assessment is outside the authorized course")
        if assessment.get("lesson_id") is not None:
            lesson_ids.append(str(assessment["lesson_id"]))
        lesson_ids.extend(str(value) for value in (version or {}).get("lesson_ids", []))
        lesson_ids.extend(str(item["id"]) for item in row["items"] if item["kind"] == "lesson")
    lessons = await _lessons(lesson_ids)
    result = []
    for n, row in enumerate(projected, start=1):
        assessment, version = row["assessment"], row["version"]
        shaped = _assessment_shape(assessment)
        if shaped["scope"] == SCOPE_LESSON:
            placement = _lesson_position(_lesson(lessons, shaped["lesson_id"], course_id=course_id))
        elif shaped["scope"] == SCOPE_COURSE:
            version_lessons = (version or {}).get("lesson_ids")
            if not version_lessons:
                raise text.TextCatalogError("Course subtest lacks its published lesson set")
            placement = max(
                _lesson_position(_lesson(lessons, lesson_id, course_id=course_id))
                for lesson_id in version_lessons
            )
        else:
            raise text.TextCatalogError("Course projection contains a non-subtest placement")
        items = [_item(item, lessons=lessons, course_id=course_id) for item in row["items"]]
        passed = row.get("passed_attempt")
        # A course sub-test on a step speaks of the step (DCTA02 §3); a lesson sub-test,
        # and a course sub-test on a course that is no step, keep today's words.
        step_words = shaped["scope"] == SCOPE_COURSE and step_number is not None
        fields: dict[str, text.TextField]
        if step_words:
            fields = {
                "title": ("assessment.learner.subtest.row.title.course", {
                    "steg": step_number, "antal": shaped["served_question_count"],
                }),
                "intro_title": ("assessment.learner.subtest.intro.title.course", {"steg": step_number}),
                "purpose": ("assessment.learner.subtest.purpose", {}),
            }
        else:
            fields = {
                "title": ("assessment.learner.subtest.row.title", {
                    "n": n, "lektion": placement, "antal": shaped["served_question_count"],
                }),
                "intro_title": ("assessment.learner.subtest.intro.title", {"n": n, "total": len(projected)}),
            }
        fields["intro_body"] = ("assessment.learner.subtest.intro.body", {"antal": shaped["served_question_count"]})
        if row["state"] == "passed":
            if passed is None:
                raise text.TextCatalogError("Passed subtest lacks its attempt")
            fields["status"] = ("assessment.learner.subtest.row.passed", {
                "rätt": _integer(passed.get("correct_count"), field="passed score"),
                "antal": _integer(passed.get("question_count"), field="passed count", minimum=1),
                "datum": text.format_date(passed.get("submitted_at")),
            })
        elif any(item["state"] == "must_republish" for item in items):
            fields["status"] = ("assessment.learner.subtest.row.retired", {})
        elif row["state"] == "ready":
            fields["status"] = ("assessment.learner.subtest.row.ready", {})
        elif row["state"] == "locked":
            lesson_items = [item for item in items if item["kind"] == "lesson"]
            if not lesson_items:
                raise text.TextCatalogError("Locked subtest lacks a canonical prerequisite")
            if step_words:
                # `kvar`: the lessons of the step in the sub-test's own lesson set without
                # completion evidence (Law 11 as amended by ACA02 §4.4).
                fields["status"] = ("assessment.learner.subtest.row.locked.course", {"kvar": len(lesson_items)})
            else:
                fields["status"] = ("assessment.learner.subtest.row.locked", {"lektion": lesson_items[0]["position"]})
        else:
            raise text.TextCatalogError("Unknown canonical subtest state")
        result.append(
            {
                "assessment": shaped,
                "version": _version_shape(version),
                "state": row["state"],
                "required": bool(row.get("required", True)),
                "items": items,
                "passed_at": passed.get("submitted_at") if passed else None,
                "n": n,
                "total": len(projected),
                "after_lesson_position": placement,
                "step_number": step_number if shaped["scope"] == SCOPE_COURSE else None,
                "presentation": text.compose_presentation(fields),
                **(
                    {"correct_count": passed["correct_count"], "question_count": passed["question_count"]}
                    if passed
                    else {}
                ),
            }
        )
    return result


async def diploma_pointer(
    *, facts: Mapping[str, Any], rows: list[Mapping[str, Any]]
) -> dict[str, Any] | None:
    if not facts.get("course_family_id"):
        return None
    family_test = facts.get("diploma_assessment")
    published = family_test is not None and await assessments_repo.latest_published_version(
        assessment_id=_identity(family_test.get("id"), field="diploma test id")
    ) is not None
    last = facts.get("last_course") or None
    steps = facts.get("steps") or []
    last_step_number = None
    if last is not None:
        last_step_number = next(
            (n for n, step in enumerate(steps, start=1) if str(step["id"]) == str(last["id"])), None
        )
    this_step_number = _step_number(facts)
    is_last_course = bool(facts.get("is_last_course"))
    # ACA03: a closed publication can remain visible without being required.
    remaining = [row for row in rows if row.get("required", True) and row["state"] != "passed"]
    course_subtest = next((row for row in remaining if row["assessment"]["scope"] == SCOPE_COURSE), None)
    target: dict[str, Any] = {"kind": STEP_END_NONE, "assessment_id": None}
    if published and this_step_number is not None:
        if course_subtest is not None:
            target = {"kind": STEP_END_SUBTEST, "assessment_id": course_subtest["assessment"]["id"]}
        elif is_last_course:
            target = {"kind": STEP_END_DIPLOMA, "assessment_id": str(family_test["id"])}
    fields: dict[str, text.TextField] = {}
    if published and this_step_number is not None and not is_last_course and last_step_number is not None:
        fields["row"] = ("assessment.learner.gate.pointer.row", {"sista": last_step_number, "kvar": len(remaining)})
    if target["kind"] == STEP_END_SUBTEST:
        fields["step_end"] = ("assessment.learner.gate.pointer.step_end", {"steg": this_step_number})
    elif target["kind"] == STEP_END_DIPLOMA:
        fields["step_end"] = ("assessment.learner.gate.pointer.last_step_end", {})
    return {
        "exists": family_test is not None,
        "published": published,
        "last_step_index": last_step_number,
        "last_course_id": str(last["id"]) if last is not None else None,
        "last_course_title": last.get("title") if last is not None else None,
        "this_step_index": this_step_number,
        "subtests_remaining_in_course": len(remaining),
        "step_end_target": target,
        # Nothing to show is an empty presentation, never an empty sentence.
        "presentation": text.compose_presentation(fields) if fields else {},
    }


def _credential_record_args(credential: Mapping[str, Any]) -> dict[str, str | int]:
    """Complete original facts, never a fallback to today's definition."""
    _required_text(credential.get("credential_id"), field="credential identity")
    _required_text(credential.get("examiner_signature_name"), field="issued examiner")
    if credential.get("issued_by_authority") != "aveli":
        raise text.TextCatalogError("Missing or invalid original issuing authority")
    if not isinstance(credential.get("status"), str) or credential["status"] not in {"active", "revoked"}:
        raise text.TextCatalogError("Unknown credential status")
    return {
        "titel": _required_text(credential.get("title"), field="issued title"),
        "nummer": _required_text(credential.get("credential_number"), field="credential number"),
        "datum": text.format_date(credential.get("issued_at")),
        "version": _integer(credential.get("assessment_version"), field="issued version", minimum=1),
    }


def _issued_credential(credential: Mapping[str, Any]) -> dict[str, Any]:
    original = _credential_record_args(credential)
    if credential["status"] == "revoked":
        return {
            **credential,
            "presentation": text.compose_presentation({
                "title": ("credential.revoked.title", {}),
                "body": ("credential.revoked.body", {}),
                "record": ("credential.revoked.record", original),
            }),
            "profile_action_available": False,
        }
    available = bool(badge_projection_service.SURFACE_LIT)
    fields: dict[str, text.TextField] = {
        "title": ("credential.issued.title", {"titel": _required_text(credential.get("title"), field="issued title")}),
        "number": (
            "credential.issued.number",
            {"nummer": _required_text(credential.get("credential_number"), field="credential number")},
        ),
        "issued_by": (
            "credential.issued.issued_by",
            {
                "datum": text.format_date(credential.get("issued_at")),
                "version": _integer(credential.get("assessment_version"), field="issued version", minimum=1),
            },
        ),
        "examiner": (
            "credential.issued.examiner",
            {"namn": _required_text(credential.get("examiner_signature_name"), field="issued examiner")},
        ),
        "profile_hint": ("credential.issued.profile_hint" if available else "credential.issued.profile_pending", {}),
    }
    return {
        **credential, "presentation": text.compose_presentation(fields),
        "profile_action_available": available,
    }


def _missing_summary(checklist: list[dict[str, Any]]) -> tuple[dict[str, int], str | None]:
    items = [item for entry in checklist for item in entry["items"]]
    counts = {
        "lessons": sum(item["kind"] == "lesson" for item in items),
        "subtests": sum(item["kind"] == "subtest" for item in items),
    }
    if counts["lessons"] and counts["subtests"]:
        summary = text.render_text("assessment.learner.gate.saknas.lessons_and_subtests", facts={
            "lektioner": counts["lessons"], "delprov": counts["subtests"],
        })
    elif counts["lessons"]:
        summary = text.render_text("assessment.learner.gate.saknas.lessons", facts={"lektioner": counts["lessons"]})
    elif counts["subtests"]:
        summary = text.render_text("assessment.learner.gate.saknas.subtests", facts={"delprov": counts["subtests"]})
    elif any(item["state"] == "must_republish" for item in items):
        summary = text.render_text("assessment.learner.gate.item.must_republish")
    else:
        summary = None
    return counts, summary


async def diploma_gate_payload(*, user_id: str, course_family_id: str) -> dict[str, Any] | None:
    """Completion and administrative readiness stay distinct in the rendered gate."""
    projected = await gate.project_diploma_gate(user_id=user_id, course_family_id=course_family_id)
    if projected is None:
        return None
    assessment, version = projected["assessment"], projected["version"]
    if assessment.get("scope") != "family" or str(assessment.get("course_family_id")) != course_family_id:
        raise text.TextCatalogError("Projected diploma is outside the authorized family")
    definition = (await credentials_repo.get_definition(course_family_id=course_family_id)
                  if projected["state"] != "passed" else None)
    title_allowed = (
        assessment_readiness_service.approved_title(definition)
        and assessment_readiness_service.recorded_second_reading(version)
    )
    approved_title = definition["title"] if title_allowed and definition else None
    shaped = _assessment_shape(assessment)
    shaped["title"] = approved_title if title_allowed else text.render_text("assessment.learner.gate.row.title_pending")
    checklist = projected.get("checklist", [])
    lessons = await _lessons([
        str(item["id"]) for entry in checklist for item in entry["items"] if item["kind"] == "lesson"
    ])
    checklist = [
        {**entry, "items": [
            _item(item, lessons=lessons, course_id=str(entry["course_id"]) if entry.get("course_id") else None)
            for item in entry["items"]
        ]}
        for entry in checklist
    ]
    counts, missing = _missing_summary(checklist)
    # ACA02 §5.10: the teacher's draw and Aveli's part are two facts; the served draw is their sum.
    aveli_part = len(await assessments_repo.list_published_aveli_conduct_questions())
    draw_size = shaped["served_question_count"] + aveli_part
    cooldown_hours = int(assessment_attempt_service.DIPLOMA_COOLDOWN.total_seconds() // 3600)
    readiness = projected["issuance_readiness"]
    payload: dict[str, Any] = {
        "course_family_id": course_family_id, "assessment": shaped, "version": _version_shape(version),
        "state": projected["state"], "learner_state": projected["learner_state"],
        "issuance_readiness": readiness, "checklist": checklist, "missing_counts": counts,
        "credential_title": approved_title, "draw_size": draw_size, "cooldown_hours": cooldown_hours,
        "family_eligible": projected["family_eligible"],
        "family_step_count": projected["family_step_count"],
    }
    fields: dict[str, text.TextField] = {
        "intro_title": ("assessment.learner.diploma.intro.title", {}),
        "unsaved_answers": ("assessment.learner.attempt.unsaved_answers", {}),
        "intro_body": ("assessment.learner.diploma.intro.body", {
            "lararens": shaped["served_question_count"], "aveli": aveli_part, "karens_timmar": cooldown_hours,
        }),
    }
    examiner = (definition or {}).get("examiner_signature_name")
    if isinstance(examiner, str) and examiner.strip():
        payload["examiner_signature_name"] = examiner
        fields["examiner"] = ("assessment.learner.diploma.intro.examiner", {"namn": examiner})
    conduct_version = credential_conduct_service.current_approved_version()
    if conduct_version is not None:
        payload["conduct_text_version"] = conduct_version
    if projected["state"] == "passed":
        passed = projected.get("passed_attempt")
        if not passed:
            raise text.TextCatalogError("Passed diploma lacks its attempt")
        original = await assessment_attempt_service.read_result(user_id=user_id, attempt_id=str(passed["id"]))
        if original and original.get("diploma_progress", {}).get("state") == "pending_practice":
            payload.update({k: original[k] for k in ("diploma_progress", "diploma_actions", "credential")})
            payload["passed_at"] = passed["submitted_at"]
            fields["status"] = ("assessment.learner.gate.row.passed_pending", {})
            payload["presentation"] = text.compose_presentation(fields)
            return payload
        credential = await credentials_repo.get_credential_by_attempt(attempt_id=str(passed["id"]))
        if credential is None:
            raise text.TextCatalogError("Passed diploma lacks its issued credential")
        if (str(credential.get("assessment_attempt_id")) != str(passed["id"])
                or str(credential.get("assessment_version_id")) != str(passed.get("version_id"))
                or str(credential.get("user_id")) != user_id
                or str(credential.get("course_family_id")) != course_family_id):
            raise text.TextCatalogError("Issued diploma does not belong to the original attempt")
        issued_version = await assessments_repo.get_version(version_id=_identity(
            credential.get("assessment_version_id"), field="issued version identity"))
        if issued_version is None or str(issued_version.get("assessment_id")) != str(assessment["id"]):
            raise text.TextCatalogError("Issued diploma lacks its original version")
        try:
            summary = credential_service.credential_summary(
                credential,
                assessment_version=_integer(issued_version.get("version"), field="issued version", minimum=1),
            )
        except credential_service.CredentialResultUnavailableError as exc:
            raise text.TextCatalogError("Issued diploma lacks complete original facts") from exc
        payload["credential"] = _issued_credential(summary)
        payload["passed_at"] = passed["submitted_at"]
        payload["credential_title"] = summary["title"]
        payload["assessment"]["title"] = summary["title"]
        payload["examiner_signature_name"] = summary["examiner_signature_name"]
        fields["examiner"] = ("credential.issued.examiner", {"namn": summary["examiner_signature_name"]})
        fields["title"] = ("assessment.learner.gate.row.credential", _credential_record_args(summary))
        fields["status"] = (
            ("assessment.learner.gate.row.credential_revoked", {}) if summary["status"] == "revoked"
            else ("assessment.learner.gate.row.credential", _credential_record_args(summary))
        )
    elif readiness["state"] == "blocked" or not projected["family_eligible"]:
        fields["status"] = ("assessment.learner.administration.title", {})
    elif projected["state"] == "ready":
        fields["status"] = ("assessment.learner.gate.row.ready", {"antal": draw_size})
    elif projected["state"] == "locked" and missing is not None:
        fields["status"] = ("assessment.learner.gate.row.locked", {"saknas": missing})
    else:
        raise text.TextCatalogError("Diploma gate lacks a canonical status explanation")
    if projected["learner_state"] != "passed":
        attempts = await attempts_repo.list_attempts_for_assessment(
            user_id=user_id, assessment_id=str(assessment["id"])
        )
        failed = [
            attempt["submitted_at"]
            for attempt in attempts
            if attempt.get("passed") is False and attempt.get("submitted_at") is not None
        ]
        if failed:
            next_attempt_at = max(failed) + assessment_attempt_service.DIPLOMA_COOLDOWN
            if next_attempt_at > datetime.now(timezone.utc):
                payload["next_attempt_at"] = next_attempt_at
                fields["cooldown"] = (
                    "assessment.learner.diploma.cooldown",
                    {"tidpunkt": text.format_datetime(next_attempt_at)},
                )
    payload["presentation"] = {
        "title": text.diploma_gate_title(
            title=approved_title, title_approved=bool(title_allowed), second_reading_recorded=bool(title_allowed)
        ),
        **text.compose_presentation(fields),
    }
    return payload


async def result_payload(result: Mapping[str, Any], *, assessment: Mapping[str, Any]) -> dict[str, Any]:
    """Render an authorized submitted result, preserving its exact machine facts."""
    payload = dict(result)
    if type(result.get("passed")) is not bool:
        raise text.TextCatalogError("Result lacks its canonical pass fact")
    if result.get("scope") == "subtest" and assessment.get("scope") in {"lesson", "course"}:
        course_id = _identity(assessment.get("course_id"), field="result course")
        wrong = result["wrong_positions"]
        lesson_ids = list(
            dict.fromkeys(_identity(item.get("lesson_id"), field="wrong source lesson") for item in wrong
                          if item.get("source_block_ref") != {})
        )
        source_rows = await assessments_repo.list_operator_source_lessons(lesson_ids=lesson_ids) if lesson_ids else []
        lessons = {str(row["id"]): row for row in source_rows}
        if set(lessons) != set(lesson_ids) or len(source_rows) != len(lessons):
            raise text.TextCatalogError("Result source lessons are missing or ambiguous")
        payload["wrong_positions"] = []
        for item in wrong:
            if item.get("source_block_ref") == {}:
                if item.get("lesson_id") is not None:
                    raise text.TextCatalogError("Independent question has a source lesson")
                label = text.compose_presentation({"label": (
                    "assessment.learner.subtest.result.wrong_item_without_source", {
                        "n": _integer(item.get("position"), field="wrong position", minimum=1),
                    },
                )})
                payload["wrong_positions"].append({**item, "presentation": label})
                continue
            lesson = _lesson(lessons, item.get("lesson_id"), course_id=course_id)
            label = text.compose_presentation({"label": ("assessment.learner.subtest.result.wrong_item", {
                "n": _integer(item.get("position"), field="wrong position", minimum=1),
                "lektion": _required_text(lesson.get("lesson_title"), field="wrong source lesson title"),
                "block": _source_block_number(item.get("source_block_ref"), lesson),
            })})
            payload["wrong_positions"].append({**item, "presentation": label})
        state = "passed" if result["passed"] else "failed"
        payload["presentation"] = text.compose_presentation({
            "title": (f"assessment.learner.subtest.result.{state}.title", {
                "rätt": _integer(result.get("correct_count"), field="result score"),
                "antal": _integer(result.get("question_count"), field="result count", minimum=1),
            }),
        })
    elif result.get("scope") == "family" and assessment.get("scope") == "family":
        if result["passed"]:
            credential = result.get("credential")
            if credential is None and (result.get("diploma_progress") or {}).get("state") == "pending_practice":
                progress = result["diploma_progress"]
                if not progress.get("qualification_round_ref") or not progress.get("requirements_version_ref"):
                    raise text.TextCatalogError("Pending result lacks exact pin")
                payload["presentation"] = text.compose_presentation({
                    "title": ("assessment.learner.diploma.result.passed_pending.title", {}),
                    "body": ("assessment.learner.diploma.result.passed_pending.body", {}),
                })
                return payload
            if not isinstance(credential, Mapping):
                raise text.TextCatalogError("Passed diploma result lacks its issued credential")
            payload["credential"] = _issued_credential(credential)
            payload["presentation"] = payload["credential"]["presentation"]
            payload["profile_action_available"] = payload["credential"]["profile_action_available"]
        else:
            payload["presentation"] = text.compose_presentation({
                "title": ("assessment.learner.diploma.result.failed.title", {
                    "procent": _integer(result.get("percent_correct"), field="result percentage"),
                }),
                "body": (("assessment.learner.diploma.result.failed.body", {
                    "tidpunkt": text.format_datetime(result["next_attempt_at"]),
                }) if result.get("next_attempt_at") is not None else (
                    "assessment.learner.diploma.result.failed.requirement", {}
                )),
            })
    else:
        raise text.TextCatalogError("Result scope does not match its authorized assessment")
    return payload


def _attempt_action(
    payload: dict[str, Any], *, assessment_id: Any, family_id: Any, attempt_id: Any = None, reason: Any = None
) -> dict[str, text.TextField]:
    """Render an action already selected by ASMT; never derive eligibility here."""
    action = payload.get("next_action")
    if action == "resume":
        payload["action_target"] = {"attempt_id": _identity(attempt_id, field="resume attempt")}
        return {"cta": ("assessment.learner.attempt.resume", {})}
    if action == "start":
        payload["action_target"] = {
            "assessment_id": _identity(assessment_id, field="next assessment"),
            "course_family_id": _identity(family_id, field="next family"),
        }
        return {"cta": ("assessment.learner.attempt.next.start", {}),
                "next": ("assessment.learner.attempt.next.available", {})}
    if action == "wait":
        return {"cooldown": ("assessment.learner.attempt.next_start", {
            "tidpunkt": text.format_datetime(payload.get("next_attempt_at")),
        })}
    if action == "back":
        if reason in {"unavailable", "blocked"}:
            return {"next": (f"assessment.learner.attempt.next.{reason}", {})}
        return {}
    raise text.TextCatalogError("Unknown canonical attempt action")


async def family_attempt_payload(lifecycle: Mapping[str, Any]) -> dict[str, Any]:
    state = lifecycle.get("state")
    if state not in {"open", "submitted", "aborted", "closed_legacy", "closed_retired"}:
        raise text.TextCatalogError("Unknown canonical attempt state")
    source = lifecycle.get("attempt")
    if not isinstance(source, Mapping) or source.get("scope") != "family":
        raise text.TextCatalogError("Family lifecycle lacks its authorized attempt")
    attempt = {key: source[key] for key in (
        "id", "assessment_id", "version_id", "version", "scope", "course_family_id", "title",
        "started_at", "question_count", "conduct_accepted_at",
    ) if key in source}
    version = _integer(attempt.get("version"), field="attempt version", minimum=1)
    payload: dict[str, Any] = {"state": state, "attempt": attempt, "next_action": lifecycle.get("next_action")}
    if lifecycle.get("next_attempt_at") is not None:
        payload["next_attempt_at"] = lifecycle["next_attempt_at"]
    if lifecycle.get("command") is not None:
        payload["command"] = {key: lifecycle["command"][key] for key in (
            "id", "action", "resolution", "original_http_status", "replayed",
        )}
    fields: dict[str, text.TextField] = {"identity": ("assessment.learner.attempt.identity", {
        "version": version, "tidpunkt": text.format_datetime(attempt.get("started_at")),
    })}
    if state == "submitted":
        # Keep the established flat result fields and its single presentation
        # authority. No new grading or credential issuance occurs in this read.
        result = {key: lifecycle[key] for key in (
            "scope", "attempt_id", "submitted_at", "passed", "percent_correct", "credential", "next_attempt_at", "diploma_progress", "diploma_actions",
        ) if key in lifecycle}
        rendered = await result_payload(result, assessment={"scope": "family"})
        payload.update(rendered)
    elif state == "open":
        questions = lifecycle.get("questions")
        if not isinstance(questions, list) or len(questions) != _integer(
            attempt.get("question_count"), field="attempt count", minimum=1
        ):
            raise text.TextCatalogError("Open attempt lacks its original draw")
        payload["questions"] = [question_payload(question) for question in questions]
        fields.update({
            "title": ("assessment.learner.attempt.open.title", {}),
            "body": ("assessment.learner.attempt.resume.body", {}),
            "unsaved_answers": ("assessment.learner.attempt.unsaved_answers", {}),
            "leave_hint": ("assessment.learner.attempt.leave_hint", {}),
            "cancel_body": ("assessment.learner.attempt.cancel.body", {
                "karens_timmar": int(assessment_attempt_service.DIPLOMA_COOLDOWN.total_seconds() // 3600),
            }),
        })
    else:
        closure = lifecycle.get("closure")
        expected_reason = {
            "aborted": "voluntary_cancel",
            "closed_legacy": "legacy_parallel",
            "closed_retired": "version_retired",
        }[state]
        if not isinstance(closure, Mapping) or closure.get("reason") != expected_reason:
            raise text.TextCatalogError("Attempt closure does not match its state")
        payload["closure"] = {key: closure[key] for key in (
            "reason", "closed_at", "retained_attempt_id", "retirement_version_id", "transition_ref",
        ) if key in closure}
        args = ({"tidpunkt": text.format_datetime(closure.get("closed_at"))} if state == "aborted"
                else {"version": version} if state == "closed_retired" else {})
        fields.update({"title": (f"assessment.learner.attempt.{state}.title", {}),
                       "body": (f"assessment.learner.attempt.{state}.body", args)})
        retained = closure.get("retained_attempt")
        if isinstance(retained, Mapping):
            retained_id = _identity(retained.get("id"), field="retained attempt")
            if retained_id != str(closure.get("retained_attempt_id")):
                raise text.TextCatalogError("Retained attempt identity differs from closure")
            payload["closure"]["retained_attempt"] = {
                "id": retained_id,
                "version": _integer(retained.get("version"), field="retained version", minimum=1),
                "started_at": retained.get("started_at"), "state": retained.get("state"),
                "href": f"/assessments/attempts/{retained_id}",
                "label": text.render_text("assessment.learner.attempt.open"),
            }
            fields["retained"] = ("assessment.learner.attempt.legacy.retained", {
                "version": payload["closure"]["retained_attempt"]["version"],
                "tidpunkt": text.format_datetime(retained.get("started_at")),
            })
    fields.update(_attempt_action(payload, assessment_id=attempt.get("assessment_id"),
                                  family_id=attempt.get("course_family_id"),
                                  attempt_id=lifecycle.get("resume_attempt_id"),
                                  reason=lifecycle.get("next_action_reason")))
    payload["presentation"] = {**payload.get("presentation", {}), **text.compose_presentation(fields)}
    return payload


async def family_attempt_state_payload(overview: Mapping[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "course_family_id": _identity(overview.get("course_family_id"), field="attempt family"),
        "open_attempt": None,
        "closures": [],
        "next_action": overview.get("next_action"),
    }
    if overview.get("next_attempt_at") is not None:
        payload["next_attempt_at"] = overview["next_attempt_at"]
    opened = overview.get("open_attempt")
    if opened is not None:
        payload["open_attempt"] = await family_attempt_payload(opened)
    for number, closure in enumerate(overview.get("closures", []), start=1):
        card = await family_attempt_payload(closure)
        card["display_number"] = number
        payload["closures"].append(card)
    fields = _attempt_action(
        payload, assessment_id=overview.get("assessment_id"), family_id=payload["course_family_id"],
        attempt_id=overview.get("resume_attempt_id"),
        reason=overview.get("next_action_reason"),
    )
    fields["title"] = ("assessment.learner.attempt.open.title" if opened is not None
                       else "assessment.learner.diploma.intro.title", {})
    if opened is None:
        fields["body"] = ("assessment.learner.attempt.legacy.no_open", {})
    payload["presentation"] = text.compose_presentation(fields)
    return payload
