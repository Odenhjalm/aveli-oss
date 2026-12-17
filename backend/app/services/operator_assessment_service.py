
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from ..assessment_sources import canonical_source_lesson_id
from .assessment_presentation_service import compose_presentation, compose_refusal

OP = "assessment.operator."
PAGE_SIZE = 20
_REFUSALS = frozenset(
    {
        "title_changed",
        "review_changed",
        "second_reading_missing",
        "assessment_not_found",
        "version_not_found",
        "definition_missing",
        "not_a_diploma_test",
        "access_denied",
        "version_retired",
        "version_published",
    }
)
_ASSESSMENT_FIELDS = (
    "id",
    "course_family_id",
    "scope",
    "course_id",
    "lesson_id",
    "title",
    "served_question_count",
    "status",
)
_VERSION_FIELDS = ("id", "assessment_id", "version", "published_at", "published_by",
                   "question_bank_hash", "lesson_ids", "operator_approved_by", "operator_approved_at",
                   "retired_at", "retired_lesson_id")
_DEFINITION_FIELDS = (
    "course_family_id",
    "title",
    "title_status",
    "title_approved_by",
    "title_approved_at",
    "examiner_user_id",
    "examiner_signature_name",
    "family_assessment_id",
    "quality_assurance_confirmed_by",
    "quality_assurance_confirmed_at",
    "active",
    "updated_at",
)
_QUESTION_FIELDS = ("id", "position", "kind", "prompt", "options", "explanation", "approved_by", "approved_at")
_SOURCE_FIELDS = ("lesson_id", "block", "block_index", "block_id")


class OperatorAssessmentRefused(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 409, facts: Mapping[str, Any] | None = None):
        self.code = code
        self.status_code = status_code
        self.facts = dict(facts or {})
        super().__init__(code)


def refusal_detail(error: OperatorAssessmentRefused) -> dict[str, Any]:
    review_text = {
        "review_request_missing": "review_request.missing",
        "review_changed": "review_request.changed",
        "review_locked": "review_request.changed",
        "comparison_changed": "review_request.comparison_changed",
    }
    text_id = (
        OP + review_text[error.code]
        if error.code in review_text
        else OP + "bank.refused.invalid_question"
        if error.code == "question_invalid"
        else OP + "refused." + error.code
        if error.code in _REFUSALS
        else OP + "command_failed"
    )
    if error.code == "question_invalid" and error.facts.get("field") in {"correct", "options"}:
        text_id = OP + "bank." + ("invalid_key" if error.facts["field"] == "correct" else "invalid_options")
    return compose_refusal(error.code, text_id=text_id, facts=error.facts)


def _fields(row: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    return {name: row[name] for name in names if name in row}


def _canonical(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Review timestamps require a timezone")
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if value is None or isinstance(value, (str, int, bool, float)):
        return value
    return str(value)


def review_revision(*, assessment: Mapping[str, Any], version: Mapping[str, Any],
                    questions: Sequence[Mapping[str, Any]], bank_hash: str,
                    lesson_ids: Sequence[str]) -> str:
    """Opaque CAS binds content/key digest, identities, placement, draw and approvals.

    Operator approval itself is excluded so a repeated unchanged attestation
    can return its durable record without rewriting actor/time.
    """
    snapshot = {
        "format": "DCSA01-review-v1",
        "assessment": _fields(assessment, _ASSESSMENT_FIELDS),
        "version": {"id": version["id"], "version": int(version["version"])},
        "bank_hash": bank_hash,
        "lesson_ids": list(lesson_ids),
        "questions": [
            {
                "id": row["id"],
                "position": int(row["position"]),
                "approved_by": row.get("approved_by"),
                "approved_at": row.get("approved_at"),
                "source_block_ref": row.get("source_block_ref"),
            }
            for row in sorted(questions, key=lambda q: int(q["position"]))
        ],
    }
    return hashlib.sha256(
        json.dumps(_canonical(snapshot), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def review_minimum(questions: Sequence[Mapping[str, Any]]) -> int:
    return (len(questions) + 4) // 5


def validate_reading(*, questions: Sequence[Mapping[str, Any]], reviewed_question_ids: Sequence[str]) -> None:
    allowed = {str(row["id"]) for row in questions}
    supplied = list(reviewed_question_ids)
    if (not allowed or len(supplied) != len(set(supplied)) or
            not set(supplied).issubset(allowed) or len(supplied) < review_minimum(questions)):
        raise OperatorAssessmentRefused("second_reading_missing")


def _plain_source_text(node: Any) -> str:
    if isinstance(node, list):
        return " ".join(filter(None, (_plain_source_text(item) for item in node)))
    if not isinstance(node, Mapping):
        return ""
    pieces = [node["text"].strip()] if isinstance(node.get("text"), str) and node["text"].strip() else []
    for key in ("children", "items"):
        child = _plain_source_text(node.get(key))
        if child:
            pieces.append(child)
    return " ".join(pieces)


def project_question(question: Mapping[str, Any], lessons: Mapping[str, Mapping[str, Any]], *,
                     has_comparisons: bool = False) -> dict[str, Any]:
    """Explicit question projection: never copy keys, source metadata or account data."""
    result = _fields(question, _QUESTION_FIELDS)
    if has_comparisons:
        result["presentation"] = compose_presentation({"checklist": (
            OP + "checklist.diploma_rephrased", {}),
        })
    if any(type(option) is bool for option in question.get("options", [])):
        result.setdefault("presentation", {}).update(compose_presentation({"label": (
            "assessment.studio.question.kind.boolean", {})}))
    raw_source = question.get("source_block_ref")
    source = _fields(raw_source, _SOURCE_FIELDS) if isinstance(raw_source, Mapping) else {}
    result["source_block_ref"] = source
    lesson = lessons.get(str(source.get("lesson_id") or ""))
    if lesson is None:
        lesson = lessons.get(canonical_source_lesson_id(source))
    block_ref = source.get("block", source.get("block_index"))
    if lesson is None or not lesson.get("lesson_title"):
        return result
    if (type(block_ref) is int and block_ref >= 0) or (isinstance(block_ref, str) and block_ref.strip()):
        result.setdefault("presentation", {}).update(compose_presentation({"source": (
            OP + "review.source", {"lektion": lesson["lesson_title"], "block": block_ref})}))
    document = lesson.get("content_document")
    blocks = document.get("blocks") if isinstance(document, Mapping) else None
    if not isinstance(blocks, list):
        return result
    block = None
    if source.get("block_id"):
        block = next(
            (item for item in blocks if isinstance(item, Mapping) and str(item.get("id")) == str(source["block_id"])),
            None,
        )
    elif type(block_ref) is int and 0 <= block_ref < len(blocks):
        block = blocks[block_ref]
    if isinstance(block, Mapping) and block.get("type") not in {"media", "cta"}:
        text = _plain_source_text(block)
        if text:
            result["source_text"] = text
    return result


def project_definition(definition: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if definition is None:
        return None
    return {**_fields(definition, _DEFINITION_FIELDS), "presentation": compose_presentation({
        "proposed_title": (OP + "title.proposed", {"titel": definition["title"]}),
    })}


def second_reading_record(version: Mapping[str, Any]) -> dict[str, Any] | None:
    if not all(
        version.get(key) for key in ("operator_approved_by", "operator_approved_at", "question_bank_hash", "lesson_ids")
    ):
        return None
    return {
        "version_id": str(version["id"]),
        "version": int(version["version"]),
        "question_bank_hash": version["question_bank_hash"],
        "lesson_ids": version["lesson_ids"],
        "actor_user_id": version["operator_approved_by"],
        "recorded_at": version["operator_approved_at"],
    }


def _version_state(version: Mapping[str, Any]) -> str:
    if version.get("retired_at"):
        return "retired"
    if version.get("published_at"):
        return "published"
    return "approved" if second_reading_record(version) else "draft"


def _version_projection(version: Mapping[str, Any]) -> dict[str, Any]:
    state = _version_state(version)
    return {
        **_fields(version, _VERSION_FIELDS),
        "state": state,
        "presentation": compose_presentation({"status": (OP + "version." + state, {})}),
    }


async def inventory(*, q: str | None = None, course_family_id: str | None = None,
                    after: str | None = None, actor_user_id: str | None = None) -> dict[str, Any]:
    from ..db import pool
    from ..repositories import assessments as repo, credentials as credentials_repo

    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("set transaction isolation level repeatable read, read only")
            families = await repo.list_operator_families(
                q=q, course_family_id=course_family_id, after=after, limit=PAGE_SIZE + 1, conn=conn
            )
            if course_family_id and not families and after is None:
                raise OperatorAssessmentRefused("assessment_not_found", status_code=404)
            items = []
            for family in families[:PAGE_SIZE]:
                family_id = str(family["id"])
                assessment = await repo.get_family_assessment(course_family_id=family_id, conn=conn)
                definition = await credentials_repo.get_definition(course_family_id=family_id, conn=conn)
                versions = (
                    await repo.list_versions(assessment_id=str(assessment["id"]), conn=conn) if assessment else []
                )
                versions = sorted(versions, key=lambda row: int(row["version"]), reverse=True)
                candidate = next(
                    (row for row in versions if not row.get("published_at")), versions[0] if versions else None
                )
                shown = {"title": family["name"]}
                if candidate is not None:
                    shown.update(
                        compose_presentation(
                            {
                                "title": (
                                    OP + "list.row",
                                    {"familj": family["name"], "version": int(candidate["version"])},
                                ),
                                "status": (OP + "version." + _version_state(candidate), {}),
                            }
                        )
                    )
                items.append(
                    {
                        "course_family": {"id": family_id, "name": family["name"]},
                        "teacher": {
                            "user_id": family["teacher_id"],
                            "display_name": family.get("teacher_display_name"),
                        },
                        "assessment": _fields(assessment, _ASSESSMENT_FIELDS) if assessment else None,
                        "definition": project_definition(definition),
                        "versions": [_version_projection(row) for row in versions],
                        "candidate_version": int(candidate["version"]) if candidate else None,
                        "presentation": shown,
                        **(
                            (await _review_projection(assessment, candidate, actor_user_id, conn)) if assessment else {}
                        ),
                    }
                )
            notices = {notice["event_id"]: notice for item in items for notice in item.get("review_notices", [])}
            return {
                "items": items,
                "page_size": PAGE_SIZE,
                "review_notices": list(notices.values()),
                "next_cursor": str(families[PAGE_SIZE - 1]["id"]) if len(families) > PAGE_SIZE else None,
                "presentation": compose_presentation({"label": ("assessment.learner.question.next", {})}),
            }


async def _candidate(*, assessment_id: str, version_number: int, conn: Any) -> dict[str, Any]:
    from ..repositories import assessments as repo, credentials as credentials_repo

    assessment = await repo.get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment is None:
        raise OperatorAssessmentRefused("assessment_not_found", status_code=404)
    if str(assessment["scope"]) != "family":
        raise OperatorAssessmentRefused("not_a_diploma_test")
    version = next((row for row in await repo.list_versions(assessment_id=assessment_id, conn=conn)
                    if int(row["version"]) == version_number), None)
    if version is None:
        raise OperatorAssessmentRefused("version_not_found", status_code=404)
    family = (
        await repo.list_operator_families(course_family_id=str(assessment["course_family_id"]), limit=1, conn=conn)
    )[0]
    definition = await credentials_repo.get_definition(course_family_id=str(assessment["course_family_id"]), conn=conn)
    questions = await repo.list_version_questions(version_id=str(version["id"]), conn=conn)
    keys = await repo.get_answer_keys(question_ids=[str(row["id"]) for row in questions], conn=conn)
    lesson_ids = (
        [str(value) for value in version["lesson_ids"]]
        if version.get("published_at")
        else await repo.compute_lesson_set(assessment=assessment, conn=conn)
    )
    bank_hash = (
        version["question_bank_hash"]
        if version.get("published_at")
        else await repo.draft_question_bank_hash(assessment=assessment, questions=questions, keys=keys, conn=conn)
    )
    return {"assessment": assessment, "version": version, "family": family, "definition": definition,
            "questions": questions, "bank_hash": bank_hash, "lesson_ids": lesson_ids}


async def read_version(*, assessment_id: str, version_number: int, actor_user_id: str | None = None) -> dict[str, Any]:
    from ..db import pool
    from ..repositories import assessments as repo
    from . import assessment_readiness_service, studio_assessment_presentation_service
    from .assessment_diploma_comparison_service import question_context

    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("set transaction isolation level repeatable read, read only")
            data = await _candidate(assessment_id=assessment_id, version_number=version_number, conn=conn)
            assessment, version, family = data["assessment"], data["version"], data["family"]
            questions, definition = data["questions"], data["definition"]
            contexts = (
                await studio_assessment_presentation_service.comparison_contexts(
                    assessment=assessment, questions=questions, conn=conn
                )
                if not version.get("published_at")
                else {}
            )
            lessons = {
                str(row["id"]): row
                for row in await repo.list_operator_source_lessons(lesson_ids=data["lesson_ids"], conn=conn)
            }
            aveli = await repo.list_published_aveli_conduct_questions(conn=conn)
            fields = {
                "title": (OP + "review.title", {"familj": family["name"], "version": int(version["version"])}),
                "bank": (
                    OP + "review.bank",
                    {"bank": len(questions), "urval": int(assessment["served_question_count"]) + len(aveli)},
                ),
                "review_minimum": (
                    OP + "review.minimum",
                    {"antal": review_minimum(questions), "total": len(questions)},
                ),
                "approve_title": (OP + "approve.title", {"n": int(version["version"])}),
            }
            if family.get("teacher_display_name"):
                fields["teacher"] = (OP + "review.teacher", {"namn": family["teacher_display_name"]})
            if definition and str(definition.get("examiner_signature_name") or "").strip():
                fields["signature"] = (OP + "review.signature", {"namn": definition["examiner_signature_name"]})
            duplicate_ids: list[str] = []
            reasons = (
                await repo.publication_refusals(
                    assessment_id=assessment_id, conn=conn, duplicate_question_ids=duplicate_ids
                )
                if not version.get("published_at")
                else []
            )
            empty_ids = (
                await repo.list_empty_lessons(lesson_ids=data["lesson_ids"], conn=conn)
                if "empty_lesson" in reasons
                else []
            )
            missing_steps = (
                await repo.list_steps_without_published_subtest(
                    course_family_id=str(assessment["course_family_id"]), conn=conn
                )
                if repo.PUBLICATION_REFUSAL_SUBTEST_MISSING in reasons
                else []
            )
            details = studio_assessment_presentation_service.publication_details(
                assessment=assessment,
                questions=questions,
                reasons=reasons,
                lessons=lessons,
                empty_lesson_ids=empty_ids,
                missing_subtest_courses=missing_steps,
                duplicate_question_ids=duplicate_ids,
                family_allocation=await studio_assessment_presentation_service.allocation_for_refusals(
                    assessment, reasons, version=version, questions=questions, conn=conn
                ),
            )
            review_data = await _review_projection(assessment, version, actor_user_id, conn)
            return {
                "assessment": _fields(assessment, _ASSESSMENT_FIELDS),
                "version": _version_projection(version),
                "course_family": {"id": str(family["id"]), "name": family["name"]},
                "teacher": {"user_id": family["teacher_id"], "display_name": family.get("teacher_display_name")},
                "definition": project_definition(definition),
                "questions": [
                    project_question(
                        row,
                        lessons,
                        has_comparisons=bool(
                            (context := question_context(row, contexts))
                            and context.has_comparisons
                        ),
                    )
                    for row in questions
                ],
                "review_revision": review_data.get("review_revision"),
                "review_required_count": review_minimum(questions),
                "review_question_ids": [str(row["id"]) for row in questions],
                "approval_available": "approve" in review_data.get("review", {}).get("actions", []),
                "second_reading_record": second_reading_record(version),
                "publication_refusals": reasons,
                "publication_refusal_details": details,
                "issuance_readiness": await assessment_readiness_service.project(
                    assessment=assessment, version=version, conn=conn
                ),
                "quality_assurance_confirmed": bool(
                    definition
                    and definition.get("quality_assurance_confirmed_at")
                    and definition.get("quality_assurance_confirmed_by")
                ),
                "presentation": compose_presentation(fields),
                **review_data,
            }


async def _review_projection(assessment, version, actor_user_id, conn):
    from .assessment_review_service import projection

    return await projection(
        assessment=assessment, version=version, role="operator", actor_user_id=actor_user_id, conn=conn
    )


async def approve_version(*, assessment_id: str, version_number: int, operator_user_id: str,
                          expected_review_revision: str, reviewed_question_ids: Sequence[str],
                          submission_id: str | None = None, command_id: str | None = None) -> dict[str, Any]:
    from .assessment_review_service import command, ReviewRefused
    if not submission_id or not command_id:
        raise OperatorAssessmentRefused("review_request_missing")
    try:
        result = await command(
            action="approved",
            assessment_id=assessment_id,
            actor_user_id=operator_user_id,
            expected_review_revision=expected_review_revision,
            reviewed_question_ids=reviewed_question_ids,
            submission_id=submission_id,
            command_id=command_id,
            version_number=version_number,
        )
        return {**result, "second_reading_record": second_reading_record(result["version"])}
    except ReviewRefused as exc:
        facts = {"reasons": exc.reasons}
        if question_ids := getattr(exc, "question_ids", ()):
            facts["question_ids"] = list(question_ids)
        raise OperatorAssessmentRefused(exc.code, status_code=exc.status_code, facts=facts) from exc


async def approve_title(*, family_id: str, expected_title: str, expected_definition_updated_at: datetime,
                        operator_user_id: str) -> dict[str, Any]:
    from ..db import pool
    from ..repositories import assessments as repo, credentials as credentials_repo

    async with pool.connection() as conn:
        async with conn.transaction():
            from .diploma_owner_authority import require_diploma_owner_actor, DiplomaOwnerAuthorityError
            from ..repositories import assessment_reviews

            await assessment_reviews.reserve_source_change(
                family_ids=[family_id], subject_ids=[operator_user_id], conn=conn
            )
            try:
                await require_diploma_owner_actor(operator_user_id, conn=conn)
            except DiplomaOwnerAuthorityError as exc:
                raise OperatorAssessmentRefused("access_denied", status_code=403) from exc
            await credentials_repo.lock_definition_scope(
                course_family_id=family_id, subject_ids=[operator_user_id], conn=conn
            )
            if await repo.get_course_family(course_family_id=family_id, conn=conn) is None:
                raise OperatorAssessmentRefused("assessment_not_found", status_code=404)
            try:
                definition = await credentials_repo.approve_definition_title(
                    course_family_id=family_id,
                    expected_title=expected_title,
                    expected_definition_updated_at=expected_definition_updated_at,
                    operator_user_id=operator_user_id,
                    conn=conn,
                )
            except credentials_repo.DefinitionApprovalRefusedError as exc:
                raise OperatorAssessmentRefused(exc.reason) from exc
            return {
                "definition": project_definition(definition),
                "presentation": compose_presentation({"status": (OP + "title.approved", {})}),
            }
