"""DCSA01 studio composition after the route's existing authorization boundary.

Pure composers keep machine facts separate from catalog-owned sentences. Async
loaders only follow the already authorized placement's lesson set; a question's
submitted source reference never authorizes a lookup of another lesson.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

from ..assessment_sources import canonical_source_lesson_id
from .assessment_review_readiness import (
    GenerationInProgress, ReviewBankSize, ReviewQuestionProblem, ReviewReadiness, ReviewStepShortfalls, ReviewUnapproved,
)
from .assessment_presentation_service import (
    TextCatalogError,
    compose_presentation,
    compose_refusal,
    render_text,
)

STUDIO = "assessment.studio."
OPERATOR = "assessment.operator."
_STATIC_PUBLICATION_REASONS = frozenset({
    "no_draft", "empty_lesson_set", "title_not_approved", "signature_missing",
    "definition_missing", "assessment_not_bound", "conduct_unavailable",
    "examiner_missing", "boolean_in_diploma", "operator_approval",
    "qa_confirmation", "draw_out_of_law", "aveli_part_missing",
    "requirements_not_published", "question_invalid",
})
_REASON_ALIASES = {
    "quality_assurance_missing": "qa_confirmation",
    "version_not_approved": "operator_approval",
}
_COMMAND_REFUSAL_TEXTS = {
    "question_creation_conflict": STUDIO + "question.creation_conflict",
    "draft_changed": STUDIO + "question.draft_changed",
    "question_changed": STUDIO + "question.draft_changed",
    "question_save_unavailable": STUDIO + "question.save_unavailable",
    "review_changed": STUDIO + "save_failed",
}
# ACA02 §5.6–§5.9 / DCTA02 §2: every refusal code of the Studio amendment has its own
# catalog sentence; an unknown code still falls to the neutral `save_failed`.
_AMENDMENT_REFUSAL_TEXTS = {
    "family_not_diploma_eligible": STUDIO + "diploma.ineligible",
    "course_not_diploma_step": STUDIO + "placement.refused.course_not_diploma_step",
    "placement_invalid": STUDIO + "placement.refused.placement_invalid",
    "assessment_published": STUDIO + "placement.refused.assessment_published",
    "assessment_has_attempts": STUDIO + "placement.refused.assessment_has_attempts",
    "family_assessment_missing": STUDIO + "generate.refused.family_assessment_missing",
    "nothing_to_fill": STUDIO + "generate.refused.nothing_to_fill",
    "generation_in_progress": STUDIO + "generate.refused.generation_in_progress",
    "subtest_missing": STUDIO + "publish.refused.subtest_missing",
    "no_published_version": STUDIO + "version.refused.no_published_version",
    "draft_exists": STUDIO + "version.refused.draft_exists",
    "signature_locked": STUDIO + "signature.refused.signature_locked",
    "examiner_name_missing": STUDIO + "signature.refused.account_name_missing",
}
_DRAW_LOCK_REASONS = frozenset({"published", "operator_approved"})
_APPROVAL_LOST_REASONS = frozenset({"questions_changed", "lessons_changed", "settings_changed"})


def command_status(text_id: str, **facts: str | int) -> dict[str, str]:
    return compose_presentation({"status": (text_id, facts)})


def refusal(code: str, *, facts: Mapping[str, Any] | None = None,
            operator: bool = False, generation: bool = False,
            bank: bool = False) -> dict[str, Any]:
    mapped = _REASON_ALIASES.get(code, code)
    message_args: dict[str, Any] | None = None
    field = (facts or {}).get("field")
    if code == "comparison_changed":
        text_id = (OPERATOR if operator else STUDIO) + "review_request.comparison_changed"
    elif code == "diploma_duplicate_subtest" and not operator:
        text_id = STUDIO + ("review_request." if bank else "question.") + "duplicate_subtest"
    elif code == "question_invalid" and field == "source_block_ref" and bank and not operator:
        text_id = STUDIO + "review_request.blocked.question_source"
    elif code == "question_invalid" and field in ({"correct", "options"} if operator else {
        "correct", "options", "source_block_ref", "explanation",
    }):
        suffix = {"correct": "invalid_key", "options": "invalid_options",
                  "source_block_ref": "invalid_source", "explanation": "missing_explanation"}[field]
        text_id = (OPERATOR + "bank." if operator else STUDIO + "question.") + suffix
    elif code == "review_locked" and not operator:
        text_id = STUDIO + "review_request.locked"
    elif operator:
        suffix = {"no_draft": "bank.refused.empty",
                  "question_invalid": "bank.refused.invalid_question"}.get(code, "command_failed")
        text_id = OPERATOR + suffix
    elif code == "draw_locked":
        # The reason is a fact the client may branch on and the sentence's only variant.
        reason = str((facts or {}).get("reason") or "")
        if reason not in _DRAW_LOCK_REASONS:
            raise TextCatalogError("Draw lock refusal lacks its reason")
        text_id = STUDIO + "placement.refused.draw_locked." + reason
    elif code in _AMENDMENT_REFUSAL_TEXTS:
        text_id = _AMENDMENT_REFUSAL_TEXTS[code]
        if code == "generation_in_progress":
            message_args = {"kurs": str((facts or {}).get("kurs") or "")}
        elif code == "subtest_missing":
            courses = (facts or {}).get("courses") or []
            message_args = {"kurser": ", ".join(str(c.get("title") or "") for c in courses)}
    elif bank and code in {
        "version_frozen", "bank_too_small", "unapproved", "family_share_incomplete",
        "family_share_invalid_source", "empty_lesson", "title_blank",
    }:
        text_id = STUDIO + "review_request.blocked." + code
    elif generation:
        text_id = STUDIO + "generate.unavailable"
    elif code in _COMMAND_REFUSAL_TEXTS:
        text_id = _COMMAND_REFUSAL_TEXTS[code]
    elif mapped in _STATIC_PUBLICATION_REASONS:
        text_id = STUDIO + "publish.refused." + mapped
    else:
        text_id = STUDIO + "save_failed"
    return compose_refusal(code, text_id=text_id, facts=facts, message_args=message_args)


def review_readiness_refusals(readiness: ReviewReadiness) -> list[dict[str, Any]]:
    """Render the same observed blockers without rereading a changing generation run."""
    rows: dict[str, dict[str, Any]] = {}
    for blocker in readiness.blockers:
        if blocker.code not in rows:
            if isinstance(blocker, ReviewBankSize):
                rows[blocker.code] = compose_refusal(
                    blocker.code, text_id=STUDIO + "review_request.bank_size",
                    facts={"bank": blocker.current, "required": blocker.required},
                    message_args={"antal": blocker.current, "krav": blocker.required},
                )
            elif isinstance(blocker, ReviewUnapproved):
                rows[blocker.code] = compose_refusal(
                    blocker.code, text_id=STUDIO + "publish.refused.unapproved",
                    facts={"count": blocker.count}, message_args={"n": blocker.count},
                )
            elif isinstance(blocker, ReviewStepShortfalls):
                messages = [
                    render_text(STUDIO + "review_request.step_quota", facts={
                        "steg": step, "godkanda": approved, "krav": quota,
                    })
                    for step, approved, quota in blocker.steps
                ]
                rows[blocker.code] = compose_refusal(
                    blocker.code, text_id=STUDIO + "review_request.step_shortfalls",
                    message_args={"steg": " ".join(messages)},
                    facts={"steps": [{"step_index": step, "approved": approved, "quota": quota}
                                     for step, approved, quota in blocker.steps]},
                )
            else:
                facts = None
                if isinstance(blocker, GenerationInProgress):
                    facts = {"kurs": blocker.course_title}
                elif isinstance(blocker, ReviewQuestionProblem) and blocker.field:
                    facts = {"field": blocker.field}
                rows[blocker.code] = refusal(blocker.code, facts=facts, bank=True)
    return list(rows.values())


def source_block_options(lesson: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Real, writable source references with readable excerpts, without an AI text threshold."""
    from ..repositories import assessments as repo
    from .assessment_question_generation_provider import extract_lesson_text

    document = lesson.get("content_document")
    if not isinstance(document, dict) or not isinstance(document.get("blocks"), list):
        return []
    extracted = extract_lesson_text(
        lesson_id=str(lesson["id"]), lesson_title=str(lesson.get("lesson_title") or ""),
        content_document=document,
    )
    text_by_index = {block.block_index: block.text for block in extracted.blocks}
    raw_blocks = document["blocks"]
    id_counts = Counter(
        block["id"] for block in raw_blocks
        if isinstance(block, dict) and isinstance(block.get("id"), str) and block["id"].strip()
    )
    options = []
    for index, block in enumerate(raw_blocks):
        source: dict[str, Any] = {"block": index}
        try:
            repo.validate_source_block(source, document)
        except repo.AssessmentQuestionInvalidError:
            continue
        block_id = block.get("id")
        if isinstance(block_id, str) and id_counts[block_id] == 1:
            source["block_id"] = block_id
        text = text_by_index.get(index)
        if text:
            # This is authored lesson content, never a text-catalog template.
            label = text if len(text) <= 180 else text[:179].rstrip() + "…"
        else:
            # Manual authoring also permits media and CTA sources. A source
            # selector must not remove those existing choices or invent text.
            kind = block["type"]
            if kind == "media" and block.get("media_type") in {"image", "audio", "video", "document"}:
                kind = block["media_type"]
            label = render_text(STUDIO + f"question.source.block.option.{kind}", facts={"n": index + 1})
        options.append({**source, "presentation": {"label": label}})
    return options


def lesson_options(lessons: Sequence[Mapping[str, Any]], *,
                   source_lessons: Mapping[str, Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    options = [{
        "lesson_id": str(lesson["id"]),
        "lesson_title": lesson["lesson_title"],
        "position": int(lesson["position"]),
        "presentation": compose_presentation({"label": (
            STUDIO + "placement.lesson.option",
            {"n": int(lesson["position"]), "lektion": lesson["lesson_title"]},
        )}),
    } for lesson in lessons]
    if source_lessons is not None:
        for option in options:
            source = source_lessons.get(option["lesson_id"])
            option["source_blocks"] = source_block_options(source) if source is not None else []
    return options


def question_presentation(question: Mapping[str, Any],
                          lessons: Mapping[str, Mapping[str, Any]], *,
                          has_comparisons: bool | None = None,
                          duplicate_subtest: bool = False) -> dict[str, Any]:
    result = dict(question)
    kind = question.get("kind")
    if kind in {"single", "multi", "boolean"}:
        result["presentation"] = compose_presentation({"help": (STUDIO + f"question.{kind}.help", {})})
    if has_comparisons is not None:
        result.setdefault("presentation", {}).update(compose_presentation({"checklist": (
            STUDIO + "checklist." + ("diploma_rephrased" if has_comparisons else "diploma_without_subtests"), {}),
        }))
    if duplicate_subtest:
        result.setdefault("presentation", {}).update(compose_presentation({"duplicate_subtest": (
            STUDIO + "question.duplicate_subtest", {}),
        }))
    if any(type(option) is bool for option in question.get("options", [])):
        result.setdefault("presentation", {}).update(
            compose_presentation({"label": (STUDIO + "question.kind.boolean", {})})
        )
    source = question.get("source_block_ref")
    if not isinstance(source, Mapping):
        return result
    lesson = lessons.get(str(source.get("lesson_id") or ""))
    if lesson is None:
        lesson = lessons.get(canonical_source_lesson_id(source))
    block = source.get("block", source.get("block_index"))
    # Stored source labels/numbers are data. Do not invent a label from a UUID,
    # a missing source, or an unauthorized lesson named by submitted content.
    if lesson is None or not lesson.get("lesson_title"):
        return result
    if not ((type(block) is int and block >= 0) or
            (isinstance(block, str) and block.strip())):
        return result
    result.setdefault("presentation", {}).update(compose_presentation({"source": (
        STUDIO + "review.source", {"lektion": lesson["lesson_title"], "block": block},
    )}))
    return result


async def comparison_contexts(*, assessment: Mapping[str, Any],
                              questions: Sequence[Mapping[str, Any]], conn: Any = None) -> dict:
    """Read-only comparison facts after the caller's authoring authorization."""
    if assessment.get("scope") != "family" or not questions:
        return {}
    from . import assessment_diploma_comparison_service as comparison
    if conn is not None:
        return await comparison.contexts_for_questions(
            assessment=assessment, questions=questions, conn=conn)
    from ..db import pool
    async with pool.connection() as owned:
        async with owned.transaction():
            async with owned.cursor() as cur:
                await cur.execute("set transaction isolation level repeatable read, read only")
            return await comparison.contexts_for_questions(
                assessment=assessment, questions=questions, conn=owned)


def duplicate_targets(questions: Sequence[Mapping[str, Any]], contexts: Mapping[str | None, Any]) -> list[str]:
    """Only candidate IDs leave this projection; comparison IDs/keys stay private."""
    from .assessment_diploma_comparison_service import duplicate_question_ids, question_context
    return [str(q["id"]) for q in questions
            if (context := question_context(q, contexts)) is not None
            and duplicate_question_ids(q["prompt"], context)]


def question_with_context(question: Mapping[str, Any], lessons: Mapping[str, Mapping[str, Any]],
                          contexts: Mapping[str | None, Any]) -> dict[str, Any]:
    from .assessment_diploma_comparison_service import duplicate_question_ids, question_context
    context = question_context(question, contexts)
    return question_presentation(
        question, lessons, has_comparisons=context.has_comparisons if context is not None else None,
        duplicate_subtest=context is not None and bool(duplicate_question_ids(question["prompt"], context)),
    )


async def question_with_comparison(*, assessment: Mapping[str, Any], question: Mapping[str, Any],
                                   lessons: Mapping[str, Mapping[str, Any]], conn: Any = None) -> dict[str, Any]:
    contexts = await comparison_contexts(assessment=assessment, questions=[question], conn=conn)
    return question_with_context(question, lessons, contexts)


def definition_presentation(definition: Mapping[str, Any] | None, *, operator: bool = False,
                            signature_locked: bool | None = None) -> dict[str, Any] | None:
    if definition is None:
        return None
    field = "proposed_title" if operator else "title"
    text_id = OPERATOR + "title.proposed" if operator else STUDIO + "title.preview"
    result = {**definition, "presentation": compose_presentation({field: (
        text_id, {"titel": definition["title"]},
    )})}
    if signature_locked is not None:
        # ACA02 §5.8: the signature is per family and locked by the first issued credential.
        result["signature_locked"] = bool(signature_locked)
    return result


def family_presentation(
    facts: Mapping[str, Any], *, generation_share: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The family facts of ACA02 §5.2 for one course's Studio window, with the sentences the
    window shows finished here (DCTA02 §2): the hint to the last course, the order to create
    the diploma test first, the ineligibility and the step button's confirmation."""
    diploma = facts.get("diploma_assessment")
    last = facts.get("last_course")
    result: dict[str, Any] = {
        "is_intro_course": bool(facts.get("is_intro_course")),
        "is_step": bool(facts.get("is_step")),
        "is_last_course": bool(facts.get("is_last_course")),
        "diploma_eligible": bool(facts.get("diploma_eligible")),
        "premium_step": facts.get("premium_step"),
        "last_course": last,
        "diploma_assessment": {"id": str(diploma["id"]), "title": diploma["title"]} if diploma else None,
    }
    fields: dict[str, Any] = {}
    if result["is_step"] and not result["is_last_course"] and last:
        fields["home_hint"] = (STUDIO + "diploma.home_hint", {})
    if result["is_step"] and not result["diploma_eligible"]:
        fields["ineligible"] = (STUDIO + "diploma.ineligible", {})
        fields["create_confirm"] = (STUDIO + "step.create_confirm.no_diploma", {})
    elif result["is_step"] and diploma is None and last:
        fields["diploma_first"] = (STUDIO + "step.diploma_first", {})
    elif result["is_step"] and diploma is not None:
        need = int(generation_share["need"]) if generation_share is not None else 0
        fields["create_confirm"] = (
            (STUDIO + "step.create_confirm", {"saknas": need}) if need > 0
            else (STUDIO + "step.create_confirm.no_diploma", {})
        )
    result["presentation"] = compose_presentation(fields) if fields else {}
    return result


def family_share_presentation(share: Mapping[str, Any], *, quota: int) -> dict[str, Any]:
    """The step's share of the diploma test (ACA02 §5.2, Law 19a) with its status line.
    ``published`` says the count comes from the published version because no draft is open."""
    return {
        "quota": int(quota),
        "drafted": int(share["drafted"]),
        "approved": int(share["approved"]),
        "need": int(share["need"]),
        "published": bool(share.get("published", False)),
        "presentation": compose_presentation(
            {
                "share": (
                    STUDIO + "step.diploma_share",
                    {
                        "godkanda": int(share["approved"]),
                        "kvot": int(quota),
                        "befintliga": int(share["drafted"]),
                        "saknas": int(share["need"]),
                    },
                )
            }
        ),
    }


def diploma_draw_options() -> list[dict[str, Any]]:
    """The lawful draws of a diploma test, default twenty, each with its confirmation sentence
    (ASMT01 §7 through ACA02 §4.9; DCTA02 `diploma.create_confirm`)."""
    from ..repositories import assessments as repo

    return [
        {
            "draw": draw,
            "bank": repo.BANK_RATIO_DIPLOMA * draw,
            "default": draw == repo.DIPLOMA_DRAW_DEFAULT,
            "presentation": compose_presentation(
                {
                    "label": (STUDIO + "placement.draw.value", {"antal": draw}),
                    "create_confirm": (
                        STUDIO + "diploma.create_confirm",
                        {"antal": draw, "bank": repo.BANK_RATIO_DIPLOMA * draw},
                    ),
                }
            ),
        }
        for draw in repo.DIPLOMA_DRAW_RANGE
    ]


def operator_approval_presentation(approval: Mapping[str, Any]) -> dict[str, str]:
    """The operator approval's state as the sentence the last course's window shows (ACA02
    §5.2; DCTA02 §2): standing, or lost with the reason the kept record gives (DCSA01 §3.2 as
    amended by ACA02 §7.1). A missing approval shows nothing; an unknown state or reason never
    reaches a widget."""
    state = str(approval.get("state") or "")
    if state == "approved":
        return compose_presentation({"operator_approval": (STUDIO + "version.operator_approved", {})})
    if state == "invalidated":
        reason = str(approval.get("reason") or "")
        if reason not in _APPROVAL_LOST_REASONS:
            raise TextCatalogError("Approval loss lacks its reason")
        return compose_presentation({"operator_approval": (STUDIO + "version.operator_approval_lost." + reason, {})})
    if state == "missing":
        return {}
    raise TextCatalogError("Unknown operator approval state")


def generation_presentation(run: Mapping[str, Any]) -> dict[str, Any]:
    # Explicit response fields prevent provider errors/prompts/diagnostics from
    # drifting into the teacher payload as the generation implementation grows.
    visible = {
        "id", "run_id", "course_id", "requested_by", "model", "register_row",
        "status", "input_lesson_count", "output_question_count", "requested_at",
        "started_at", "completed_at", "no_text_lessons", "text_lesson_count",
        "course_title", "unapproved_draft_count", "progress", "written",
        "release_reason", "reused", "rephrase_rejected_count",
    }
    result = {key: value for key, value in run.items() if key in visible}
    suffix = {"requested": "running", "running": "running", "completed": "completed",
              "failed": "failed"}.get(str(run.get("status")), "unavailable")
    fields: dict[str, Any] = {"status": (STUDIO + "generate." + suffix, {})}
    kurs = str(run.get("course_title") or "")
    if suffix in {"completed", "failed"}:
        # ACA02 §5.4: the sentence is chosen from the run's drafts that remain unapproved,
        # derived, never the stored total. Completed with drafts left names the count and the
        # course, with none left is its own sentence; failed or released with drafts left says
        # what remains, with none left is the plain failure.
        remaining = run.get("unapproved_draft_count")
        if type(remaining) is not int:
            raise TextCatalogError("Terminal run lacks its derived draft count")
        if suffix == "completed":
            fields["status"] = ((STUDIO + "generate.completed", {"n": remaining, "kurs": kurs}) if remaining > 0
                                else (STUDIO + "generate.completed_none", {}))
        elif remaining > 0:
            fields["status"] = (STUDIO + "generate.aborted", {"n": remaining, "kurs": kurs})
    progress = run.get("progress")
    if isinstance(progress, Mapping):
        if suffix == "running":
            fields["progress"] = (STUDIO + "generate.progress", {
                "klara": int(progress.get("lessons_done") or 0), "alla": int(progress.get("lessons_total") or 0),
                "n": int(progress.get("drafts_so_far") or 0)})
        if int(progress.get("lessons_skipped") or 0) > 0:
            # Identify lessons with no valid generated questions alongside the status.
            fields["skipped"] = (STUDIO + "generate.skipped", {"n": int(progress["lessons_skipped"])})
    if run.get("reused") is True:
        # Law 19b: a second request got the family's active run back; the window says so.
        fields["reused"] = (STUDIO + "generate.refused.generation_in_progress", {"kurs": kurs})
    if isinstance(run.get("no_text_lessons"), list):
        fields["no_text"] = (STUDIO + "generate.no_text", {"n": len(run["no_text_lessons"])})
    rejected = run.get("rephrase_rejected_count", 0)
    if type(rejected) is not int or rejected < 0:
        raise TextCatalogError("Invalid rejected reformulation count")
    if rejected > 0:
        fields["rephrase_rejected"] = (STUDIO + "generate.rephrase_rejected", {"antal": rejected})
    result["presentation"] = compose_presentation(fields)
    return result


def generation_gate_presentation(generation: Mapping[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {"cta": (STUDIO + "generate.cta", {})}
    active = generation.get("active_run")
    if isinstance(active, Mapping):
        fields["blocked"] = (STUDIO + "generate.refused.generation_in_progress",
                             {"kurs": str(active.get("course_title") or "")})
    elif not generation.get("can_generate"):
        targets = generation.get("targets", [])
        if not targets:
            reason = "no_draft"
        elif not any(target.get("text_lessons", 0) > 0 for target in targets):
            reason = "no_source_text"
        else:
            reason = "nothing_to_fill"
        fields["blocked"] = (STUDIO + "generate.refused." + reason, {})
    return compose_presentation(fields)


def publication_details(*, assessment: Mapping[str, Any], questions: Sequence[Mapping[str, Any]],
                        reasons: Sequence[str], lessons: Mapping[str, Mapping[str, Any]],
                        empty_lesson_ids: Sequence[str],
                        missing_subtest_courses: Sequence[Mapping[str, Any]] = (),
                        family_allocation: Mapping[str, Any] | None = None,
                        duplicate_question_ids: Sequence[str] = ()) -> list[dict[str, Any]]:
    details = []
    draw = int(assessment["served_question_count"])
    # These are the repository's ASMT01 thresholds, not a client estimate.
    from ..repositories import assessments as repo

    ratio = repo.BANK_RATIO_DIPLOMA if assessment["scope"] == "family" else repo.BANK_RATIO_SUBTEST
    for reason in reasons:
        if reason == "diploma_duplicate_subtest":
            details.append(refusal(reason, facts={"question_ids": list(duplicate_question_ids)}, bank=True))
        elif reason == "empty_lesson":
            if not empty_lesson_ids:
                raise TextCatalogError("Empty-lesson refusal lacks an authorized lesson")
            for lesson_id in empty_lesson_ids:
                lesson = lessons.get(str(lesson_id))
                if lesson is None:
                    raise TextCatalogError("Empty-lesson refusal lacks an authorized lesson")
                details.append(
                    compose_refusal(
                        reason,
                        text_id=STUDIO + "publish.refused.empty_lesson",
                        facts={"lesson_id": str(lesson_id), "lesson_title": lesson["lesson_title"]},
                        message_args={"lektion": lesson["lesson_title"]},
                    )
                )
        elif reason == "bank_too_small":
            details.append(
                compose_refusal(
                    reason,
                    text_id=STUDIO + "publish.refused.bank_too_small",
                    facts={
                        "required": ratio * draw,
                        "draw": draw,
                        "bank": sum(q.get("authored_by_authority") == "teacher" for q in questions),
                    },
                    message_args={"krav": ratio * draw, "urval": draw},
                )
            )
        elif reason == "subtest_missing":
            # Law 11a (ACA02 §5.7): the refusal names the steps without a published sub-test.
            if not missing_subtest_courses:
                raise TextCatalogError("Sub-test refusal lacks its courses")
            details.append(refusal(reason, facts={"courses": [
                {"id": str(course["id"]), "title": course["title"]} for course in missing_subtest_courses]}))
        elif reason == repo.PUBLICATION_REFUSAL_FAMILY_SHARE_INCOMPLETE:
            if family_allocation is None:
                raise TextCatalogError("Family-share refusal lacks its allocation")
            for share in family_allocation["shares"]:
                if share["missing"]:
                    details.append(
                        compose_refusal(
                            reason,
                            text_id=STUDIO + "publish.refused." + reason,
                            facts={
                                key: share[key]
                                for key in ("course_id", "course_title", "step_index", "approved", "quota", "missing")
                            },
                            message_args={
                                "steg": share["step_index"],
                                "godkanda": share["approved"],
                                "krav": share["quota"],
                            },
                        )
                    )
        elif reason == repo.PUBLICATION_REFUSAL_FAMILY_SHARE_INVALID_SOURCE:
            if family_allocation is None:
                raise TextCatalogError("Family-source refusal lacks its allocation")
            for source in family_allocation["invalid_sources"]:
                details.append(
                    compose_refusal(
                        reason,
                        text_id=STUDIO + "publish.refused." + reason,
                        facts=source,
                        message_args={"position": source["position"]},
                    )
                )
        elif reason in {"unapproved", "no_source"}:
            count = sum(q.get("approved_at") is None for q in questions) if reason == "unapproved" else sum(
                not isinstance(q.get("source_block_ref"), dict) for q in questions)
            details.append(
                compose_refusal(
                    reason,
                    text_id=STUDIO + "publish.refused." + reason,
                    facts={"count": count},
                    message_args={"n": count},
                )
            )
        else:
            details.append(refusal(reason))
    return details


async def authorized_lessons(assessment: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    from ..repositories import assessments as repo

    ids = await repo.compute_lesson_set(assessment=dict(assessment))
    return {str(row["id"]): row for row in await repo.list_lessons_by_ids(lesson_ids=ids)}


async def missing_subtest_courses(assessment: Mapping[str, Any], reasons: Sequence[str]) -> list[dict[str, Any]]:
    """The steps a `subtest_missing` refusal names (Law 11a), read only when the reason stands."""
    from ..repositories import assessments as repo

    if repo.PUBLICATION_REFUSAL_SUBTEST_MISSING not in reasons:
        return []
    return await repo.list_steps_without_published_subtest(course_family_id=str(assessment["course_family_id"]))


async def allocation_for_refusals(
    assessment: Mapping[str, Any], reasons: Sequence[str], *, version: dict[str, Any] | None,
    questions: list[dict[str, Any]], conn: Any | None = None,
) -> dict[str, Any] | None:
    from ..repositories import assessments as repo

    if not {repo.PUBLICATION_REFUSAL_FAMILY_SHARE_INCOMPLETE,
            repo.PUBLICATION_REFUSAL_FAMILY_SHARE_INVALID_SOURCE}.intersection(reasons):
        return None
    return await repo.family_bank_allocation(
        assessment=dict(assessment), version=version, questions=questions, conn=conn,
    )


async def placement_row(assessment: Mapping[str, Any], *, actor_user_id: str | None = None) -> dict[str, Any]:
    from ..repositories import assessments as repo

    assessment_id = str(assessment["id"])
    draft = await repo.get_draft_version(assessment_id=assessment_id)
    published = await repo.get_published_version(assessment_id=assessment_id)
    questions = await repo.list_version_questions(version_id=str(draft["id"])) if draft else []
    # Publishing freezes a bank; it does not make its questions disappear from
    # the overview when there is no new draft yet.
    visible_bank = questions if draft is not None else (
        await repo.list_version_questions(version_id=str(published["id"])) if published else [])
    lessons = await authorized_lessons(assessment)
    duplicate_ids: list[str] = []
    reasons = await repo.publication_refusals(assessment_id=assessment_id, duplicate_question_ids=duplicate_ids)
    empty_ids = await repo.list_empty_lessons(lesson_ids=list(lessons)) if "empty_lesson" in reasons else []
    missing_steps = await missing_subtest_courses(assessment, reasons)
    draw = int(assessment["served_question_count"])
    family = assessment["scope"] == "family"
    bank_size = sum(q.get("authored_by_authority") == "teacher" for q in visible_bank) if family else len(visible_bank)
    versions = await repo.list_versions(assessment_id=assessment_id)
    # ACA02 §5.2: what the teacher may do with the placement, decided here, not by the client.
    ever_published = any(v.get("published_at") is not None for v in versions)
    lock_reason = repo.draw_lock_reason_of(versions)
    fields = {"draw": (STUDIO + "placement.draw.value", {"antal": draw})}
    if draft is not None:
        candidate = int(draft["version"])
        next_version = max([candidate, *(int(v["version"]) for v in versions)]) + 1
        served = draw + len(await repo.list_published_aveli_conduct_questions()) if family else draw
        fields.update({
            "publish_title": (STUDIO + "publish.title", {"n": candidate}),
            "publish_body": (STUDIO + "publish.body." + ("diploma" if family else "subtest"),
                             {"antal": served, "bank": bank_size, "nästa": next_version}),
        })
    presentation = compose_presentation(fields)
    title = assessment["title"]
    if not isinstance(title, str) or not title.strip():
        raise TextCatalogError("Placement lacks its authorized title")
    if assessment["scope"] == "lesson":
        lesson = lessons.get(str(assessment.get("lesson_id")))
        if lesson is not None:
            title = render_text(STUDIO + "placement.row", facts={"titel": title, "lektion": lesson["lesson_title"]})
    presentation["title"] = title
    can_delete = not ever_published and str(assessment.get("status")) not in {"published", "retired"}
    can_new_version = ever_published and draft is None
    # DCTA02 §2 / DCTA01 §1.1: the two confirmations carry a number, so the server finishes
    # them, each only while the act it confirms is open. Deletion takes the draft's proposals
    # with it; the new version gets the number POST …/versions assigns — the one after the
    # highest version, which is the latest published since no draft stands when the act is open.
    if can_delete:
        presentation["delete_confirm"] = render_text(STUDIO + "placement.delete_confirm", facts={"n": len(questions)})
    if can_new_version:
        presentation["new_version_confirm"] = render_text(
            STUDIO + "version.new_confirm", facts={"n": max(int(v["version"]) for v in versions) + 1})
    row = {
        "assessment": dict(assessment),
        "draft_version": draft,
        "published_version": published,
        "bank_size": bank_size,
        "draw_size": draw,
        "publication_refusals": reasons,
        "publication_refusal_details": publication_details(
            assessment=assessment,
            questions=questions,
            reasons=reasons,
            lessons=lessons,
            empty_lesson_ids=empty_ids,
            missing_subtest_courses=missing_steps,
            duplicate_question_ids=duplicate_ids,
            family_allocation=await allocation_for_refusals(assessment, reasons, version=draft, questions=questions),
        ),
        "can_delete": can_delete,
        "draw_locked": {"locked": lock_reason is not None, "reason": lock_reason},
        "can_new_version": can_new_version,
        "presentation": presentation,
    }
    if family:
        from .assessment_review_service import projection

        row.update(
            await projection(
                assessment=dict(assessment), version=draft or published, role="studio", actor_user_id=actor_user_id
            )
        )
        # ACA02 §5.2: the family placement carries the operator approval's state and the
        # reason of a loss; a sub-test needs no operator (Law 17).
        approval = await repo.operator_approval_state(assessment_id=assessment_id)
        row["operator_approval"] = approval
        if approval is not None:
            presentation.update(operator_approval_presentation(approval))
    return row


async def draft_payload(*, assessment: Mapping[str, Any], draft: Mapping[str, Any],
                        questions: Sequence[Mapping[str, Any]],
                        bank_questions: Sequence[Mapping[str, Any]] | None = None,
                        actor_user_id: str | None = None) -> dict[str, Any]:
    """The draft bank for the teacher. ``questions`` is what the window shows and what the review
    header counts — the whole bank, or one course's selection (ACA02 §5.5); the publication
    refusals and their counts are always the whole bank's (``bank_questions``, defaulting to
    the selection when they are the same)."""
    from ..repositories import assessments as repo

    bank = list(bank_questions) if bank_questions is not None else list(questions)
    lessons = await authorized_lessons(assessment)
    source_lessons = {
        str(row["id"]): row
        for row in await repo.list_operator_source_lessons(lesson_ids=list(lessons))
        if str(row["id"]) in lessons
    }
    duplicate_ids: list[str] = []
    reasons = await repo.publication_refusals(assessment_id=str(assessment["id"]), duplicate_question_ids=duplicate_ids)
    empty_ids = await repo.list_empty_lessons(lesson_ids=list(lessons)) if "empty_lesson" in reasons else []
    missing_steps = await missing_subtest_courses(assessment, reasons)
    contexts = await comparison_contexts(assessment=assessment, questions=bank)
    from .assessment_review_service import projection

    return {
        **await projection(
            assessment=dict(assessment), version=dict(draft), role="studio", actor_user_id=actor_user_id
        ),
        "assessment_id": str(assessment["id"]),
        "version": {"id": str(draft["id"]), "version": int(draft["version"])},
        "questions": [question_with_context(q, lessons, contexts) for q in questions],
        "lesson_options": lesson_options(list(lessons.values()), source_lessons=source_lessons),
        "publication_refusals": reasons,
        "publication_refusal_details": publication_details(
            assessment=assessment,
            questions=bank,
            reasons=reasons,
            lessons=lessons,
            empty_lesson_ids=empty_ids,
            missing_subtest_courses=missing_steps,
            duplicate_question_ids=duplicate_ids,
            family_allocation=await allocation_for_refusals(assessment, reasons, version=dict(draft), questions=bank),
        ),
        "presentation": compose_presentation(
            {"review_header": (STUDIO + "review.header", {"n": sum(q.get("approved_at") is None for q in questions)})}
        ),
    }


def course_presentation(rows: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    return compose_presentation({"bank_status": (STUDIO + "bank.status", {
        "n": sum(int(row["bank_size"]) for row in rows),
        "publicerade": sum(row.get("published_version") is not None for row in rows),
        "antal": len(rows),
    })})


def operator_bank_presentation(version: int, count: int) -> dict[str, str]:
    return compose_presentation({
        "status": (OPERATOR + "bank.status", {"version": version, "antal": count}),
        "publish_title": (OPERATOR + "bank.publish.title", {"version": version}),
        "publish_body": (OPERATOR + "bank.publish.body", {"antal": count}),
    })
