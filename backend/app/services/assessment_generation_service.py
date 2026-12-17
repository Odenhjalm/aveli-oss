
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from ..db import pool
from ..repositories import assessments as assessments_repo
from ..repositories import course_achievements
from . import assessment_diploma_comparison_service as comparison_service
from .assessment_question_generation_provider import (
    ASSESSMENT_GENERATION_REGISTER_ROW,
    MAX_QUESTIONS_PER_CALL,
    AssessmentGenerationError,
    AssessmentQuestionGenerationProvider,
    LessonTextInput,
    build_configured_assessment_question_generation_provider,
    extract_lesson_text,
)
from .assessment_question_validation import AssessmentQuestionValidationError, validate_question

logger = logging.getLogger(__name__)

# The job runs after the request returns, as the key-art job does. Tests set it False
# to await the run in the request.
RUN_IN_BACKGROUND = True

STATUS_REQUESTED = "requested"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
ACTIVE_STATUSES = frozenset(assessments_repo.GENERATION_RUN_ACTIVE_STATUSES)

# Law 19b's one constant lives in the repository, where the release is written; read it here.
STALE_RUN_MINUTES = assessments_repo.GENERATION_RUN_STALE_MINUTES
RELEASED_STALE = assessments_repo.GENERATION_RUN_RELEASED_STALE

# Refusal codes of the request (ACA02 §5.3): no target with a text lesson needs drafts.
NOTHING_TO_FILL = "nothing_to_fill"
# Skip a lesson if the provider returned no valid question for it.
NO_VALID_QUESTIONS_CODES = frozenset({"assessment_generation_openai_no_valid_questions"})

_background_tasks: set[asyncio.Task[None]] = set()


def _minimum_bank(assessment: dict[str, Any]) -> int:
    draw = int(assessment["served_question_count"])
    ratio = (
        assessments_repo.BANK_RATIO_DIPLOMA
        if str(assessment["scope"]) == "family"
        else assessments_repo.BANK_RATIO_SUBTEST
    )
    return ratio * draw


async def _in_transaction(conn: Any | None, execute):
    """The caller's connection when given (the caller commits), else one transaction of our own."""
    if conn is not None:
        return await execute(conn)
    async with pool.connection() as active_conn:  # type: ignore
        async with active_conn.transaction():  # type: ignore[attr-defined]
            return await execute(active_conn)


async def _in_generation_transaction(execute):
    try:
        return await _in_transaction(None, execute)
    except comparison_service.ComparisonChangedError as exc:
        raise AssessmentGenerationError("comparison_changed", status_code=409) from exc
    except comparison_service.DiplomaDuplicateSubtestError as exc:
        raise AssessmentGenerationError("diploma_duplicate_subtest", status_code=409,
                                        question_ids=tuple(exc.question_ids)) from exc
    except assessments_repo.AssessmentPublicationRefusedError as exc:
        code = next((code for code in ("review_locked", "review_changed") if code in exc.reasons),
                    "assessment_generation_source_changed")
        raise AssessmentGenerationError(code, status_code=409) from exc
    except (assessments_repo.AssessmentVersionFrozenError, assessments_repo.AssessmentVersionNotFoundError,
            assessments_repo.AssessmentNotFoundError) as exc:
        raise AssessmentGenerationError("assessment_generation_version_frozen", status_code=409) from exc
    except (assessments_repo.AssessmentQuestionInvalidError, assessments_repo.AssessmentQuestionNotFoundError) as exc:
        raise AssessmentGenerationError("assessment_generation_question_changed", status_code=409) from exc


async def _course_lessons(course_id: str, *, conn: Any | None = None) -> list[LessonTextInput]:
    rows = await assessments_repo.list_course_lessons_with_content(course_id=course_id, conn=conn)
    return [
        extract_lesson_text(
            lesson_id=str(row["id"]), lesson_title=str(row.get("lesson_title") or ""),
            content_document=row.get("content_document"), content_markdown=row.get("content_markdown"),
        )
        for row in rows
    ]


@dataclass
class RunTarget:
    """One draft bank a run feeds, with the lessons it may draw from and what it still lacks."""

    assessment: dict[str, Any]
    draft: dict[str, Any]
    pool: list[LessonTextInput]
    need: int
    share: int | None = None  # the step's diploma share (Law 19a); the family target only
    existing: int = 0
    approved: int = 0

    @property
    def counts(self) -> bool:
        """Law 19b: a target's need counts only when it has at least one text lesson."""
        return bool(self.pool)


@dataclass
class RunPlan:
    lessons: list[LessonTextInput]
    targets: list[RunTarget] = field(default_factory=list)

    @property
    def text_lessons(self) -> list[LessonTextInput]:
        return [lesson for lesson in self.lessons if lesson.has_text]

    @property
    def need(self) -> int:
        return sum(target.need for target in self.targets if target.counts)

    def needed(self) -> dict[str, int]:
        """The need per kind of target for the Studio read (ACA02 §5.2)."""
        result = {"lessons": 0, "subtest": 0, "family_share": 0, "total": self.need}
        for target in self.targets:
            if not target.counts:
                continue
            scope = str(target.assessment["scope"])
            key = {"lesson": "lessons", "course": "subtest", "family": "family_share"}[scope]
            result[key] += target.need
        return result


def spread_evenly(need: int, lesson_count: int) -> list[int]:
    """Law 19a: the drafts a target still needs, spread evenly over its text lessons — the
    floor to every lesson and one more to the first ``need mod lessons`` of them."""
    if lesson_count <= 0 or need <= 0:
        return [0] * max(0, lesson_count)
    base, extra = divmod(int(need), lesson_count)
    return [base + (1 if index < extra else 0) for index in range(lesson_count)]


async def plan_run(*, course_id: str, conn: Any | None = None) -> RunPlan:
    lessons = await _course_lessons(course_id, conn=conn)
    plan = RunPlan(lessons=lessons)
    text_lessons = plan.text_lessons
    by_id = {lesson.lesson_id: lesson for lesson in text_lessons}
    placements = await assessments_repo.list_course_assessments(course_id=course_id, conn=conn)
    facts = await assessments_repo.family_facts(course_id=course_id, conn=conn)
    family_test = facts["diploma_assessment"] if facts["is_step"] else None
    if family_test is not None:
        placements.append(family_test)
    # Commit delprov drafts before capturing comparison for the diploma share.
    # The placement query's incidental ordering must not decide this boundary.
    for assessment in sorted(placements, key=lambda row: str(row["scope"]) == "family"):
        if str(assessment.get("status")) == "retired":
            continue
        draft = await assessments_repo.get_draft_version(assessment_id=str(assessment["id"]), conn=conn)
        if draft is None:
            continue
        scope = str(assessment["scope"])
        if scope == "lesson":
            pool = [by_id[str(assessment["lesson_id"])]] if str(assessment["lesson_id"]) in by_id else []
        else:
            pool = list(text_lessons)
        if scope == "family":
            counted = await assessments_repo.count_family_share(
                family_assessment_id=str(assessment["id"]), course_id=course_id, conn=conn
            )
            share = counted["quota"]
            need = counted["need"]
            plan.targets.append(RunTarget(assessment=assessment, draft=draft, pool=pool, need=need, share=share,
                                          existing=counted["drafted"], approved=counted["approved"]))
        else:
            bank = await assessments_repo.list_version_questions(version_id=str(draft["id"]), conn=conn)
            existing = len(bank)
            need = max(0, _minimum_bank(assessment) - existing)
            plan.targets.append(RunTarget(assessment=assessment, draft=draft, pool=pool, need=need, existing=existing))
    return plan


def _validated_generated_question(*, scope: str, lesson: LessonTextInput, question: Any) -> dict[str, Any]:
    """Validate the provider's values before translating its tuple transport to JSON."""
    index = getattr(question, "source_block_index", None)
    if type(index) is not int:
        raise AssessmentQuestionValidationError("source_block_ref", "invalid_block_index")
    block = next((block for block in lesson.blocks if block.block_index == index), None)
    if block is None:
        raise AssessmentQuestionValidationError("source_block_ref", "unknown_block")
    options = getattr(question, "options", None)
    # GeneratedQuestion uses a tuple as its transport. A string or other object
    # must never become a valid JSON options array through list(value).
    if isinstance(options, tuple):
        options = list(options)
    source_block_ref = {"lesson_id": lesson.lesson_id, "block": index}
    if block.block_id is not None:
        source_block_ref["block_id"] = block.block_id
    post = {"kind": "single", "prompt": getattr(question, "prompt", None), "options": options,
            "explanation": getattr(question, "explanation", None), "source_block_ref": source_block_ref}
    correct = [getattr(question, "correct_index", None)]
    validate_question(scope=scope, bank_authority="teacher", question=post, correct=correct,
                      require_source=True)
    return {**post, "correct": correct}


async def _lock_generation_write(
    *, draft: dict[str, Any], lesson: LessonTextInput, requested_by: str, conn: Any,
    run_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    before = await assessments_repo.get_assessment(assessment_id=str(draft["assessment_id"]), conn=conn)
    if before is None:
        raise AssessmentGenerationError("assessment_generation_version_frozen", status_code=409)
    allowed = await assessments_repo.lock_generation_authority(
        requested_by=requested_by, course_family_id=str(before["course_family_id"]), conn=conn,
    )
    if not allowed:
        raise AssessmentGenerationError("assessment_generation_authority_changed", status_code=403)
    assessment, version = await assessments_repo.lock_draft_authoring(version_id=str(draft["id"]), conn=conn)
    if str(assessment["course_family_id"]) != str(before["course_family_id"]):
        raise AssessmentGenerationError("assessment_generation_source_changed", status_code=409)
    if run_id is not None:
        run = await assessments_repo.get_generation_run(run_id=run_id, for_update=True, conn=conn)
        if run is None or str(run["status"]) != STATUS_RUNNING:
            raise _RunReleased()
        if str(run["requested_by"]) != requested_by:
            raise AssessmentGenerationError("assessment_generation_authority_changed", status_code=403)
    rows = await assessments_repo.list_operator_source_lessons(lesson_ids=[lesson.lesson_id], conn=conn)
    if not rows:
        raise AssessmentGenerationError("assessment_generation_source_changed", status_code=409)
    row = rows[0]
    current = extract_lesson_text(
        lesson_id=str(row["id"]), lesson_title=str(row.get("lesson_title") or ""),
        content_document=row.get("content_document"), content_markdown=row.get("content_markdown"),
    )
    if current.source_revision != lesson.source_revision:
        raise AssessmentGenerationError("assessment_generation_source_changed", status_code=409)
    if run_id is not None and str(run["course_id"]) != str(row["course_id"]):
        raise AssessmentGenerationError("assessment_generation_source_changed", status_code=409)
    return assessment, version


async def _write_drafts(
    *,
    draft: dict[str, Any],
    lesson: LessonTextInput,
    result: Any,
    questions: list[Any],
    run_id: str,
    next_position: int,
    requested_by: str,
    input_lesson_count: int,
    output_so_far: int,
    comparison: comparison_service.ComparisonContext | None,
) -> int:
    async def _execute(conn: Any) -> int:
        assessment, _version = await _lock_generation_write(
            draft=draft, lesson=lesson, requested_by=requested_by, run_id=run_id, conn=conn,
        )
        current_comparison = await _comparison_context(assessment, lesson, conn=conn)
        _assert_comparison(current_comparison, comparison)
        existing = await assessments_repo.list_version_questions(version_id=str(draft["id"]), conn=conn)
        position = max(next_position, max((int(q["position"]) for q in existing), default=0) + 1)
        written = rejected = rephrase_rejected = 0
        for question in questions:
            try:
                post = _validated_generated_question(scope=str(assessment["scope"]), lesson=lesson, question=question)
            except AssessmentQuestionValidationError:
                rejected += 1
                continue
            if (current_comparison is not None
                    and comparison_service.duplicate_question_ids(post["prompt"], current_comparison)):
                rephrase_rejected += 1
                continue
            await assessments_repo.upsert_draft_question(
                version_id=str(draft["id"]), position=position + written,
                kind=post["kind"], prompt=post["prompt"], options=post["options"],
                explanation=post["explanation"], source_block_ref=post["source_block_ref"],
                authored_by_authority="teacher",
                source={
                    "model": result.provider_model, "provider": result.provider_name,
                    "provider_model_version": result.provider_model_version,
                    "register_row": ASSESSMENT_GENERATION_REGISTER_ROW, "run_id": run_id,
                    "provider_generation_id": result.provider_generation_id,
                    "input_hash": lesson.input_hash, "source_revision": lesson.source_revision,
                    **({"diploma_comparison": current_comparison.provenance()}
                       if current_comparison is not None else {}),
                },
                correct=post["correct"], conn=conn, locked_assessment=assessment,
            )
            written += 1
        progress = await assessments_repo.record_generation_run_progress(
            run_id=run_id, input_lesson_count=input_lesson_count,
            output_question_count=output_so_far + written, conn=conn,
            rephrase_rejected_delta=rephrase_rejected,
        )
        if progress is None:
            raise _RunReleased()
        if rejected:
            logger.info("assessment_generation_model_posts_rejected", extra={"assessment_generation": {
                "event_type": "model_posts_rejected", "run_id": run_id,
                "rejected_count": rejected, "accepted_count": written,
            }})
        return written
    return await _in_generation_transaction(_execute)


async def _comparison_context(
    assessment: dict[str, Any], lesson: LessonTextInput, *, conn: Any,
) -> comparison_service.ComparisonContext | None:
    if str(assessment["scope"]) != "family":
        return None
    return await comparison_service.context_for_lesson(
        assessment=assessment, lesson_id=lesson.lesson_id, conn=conn,
    )


def _assert_comparison(
    current: comparison_service.ComparisonContext | None,
    expected: comparison_service.ComparisonContext | None,
) -> None:
    if current is None and expected is None:
        return
    if current is None or expected is None:
        raise AssessmentGenerationError("comparison_changed", status_code=409)
    comparison_service.assert_revision(current, expected.revision)


async def _capture_comparison(
    *, draft: dict[str, Any], lesson: LessonTextInput, requested_by: str, run_id: str | None = None,
) -> comparison_service.ComparisonContext | None:
    async def _capture(conn: Any):
        assessment, _version = await _lock_generation_write(
            draft=draft, lesson=lesson, requested_by=requested_by, run_id=run_id, conn=conn,
        )
        return await _comparison_context(assessment, lesson, conn=conn)
    return await _in_generation_transaction(_capture)


async def _generate(
    provider: AssessmentQuestionGenerationProvider, *, lesson: LessonTextInput, count: int,
    variant: int, comparison: comparison_service.ComparisonContext | None,
):
    if comparison is None:
        return await provider.generate(lesson=lesson, count=count, variant=variant)
    return await provider.generate(lesson=lesson, count=count, variant=variant,
                                   purpose="diploma_share", comparison=comparison)


async def _still_running(run_id: str) -> bool:
    """Law 19b: the executor re-reads the run before every lesson and stops silently when the
    row is no longer ``running`` — released as stale by a read meanwhile."""
    current = await assessments_repo.get_generation_run(run_id=run_id)
    return current is not None and str(current["status"]) == STATUS_RUNNING


class _RunReleased(Exception):
    """The row stopped being ``running`` under the job; nothing more is written."""


async def _draft_target(
    *, target: RunTarget, run_id: str, provider: AssessmentQuestionGenerationProvider, fed: set[str], output: int,
    requested_by: str,
) -> int:
    """Fills one target lesson by lesson; returns the drafts written into it."""
    if not target.counts or target.need <= 0:
        return 0
    existing = await assessments_repo.list_version_questions(version_id=str(target.draft["id"]))
    next_position = max((int(q["position"]) for q in existing), default=0) + 1
    written_total = 0
    for lesson, to_draft in zip(target.pool, spread_evenly(target.need, len(target.pool))):
        if to_draft <= 0:
            continue
        if not await _still_running(run_id):
            raise _RunReleased()
        fed.add(lesson.lesson_id)
        variant = 0
        # Preserve the old loop's finite ceiling (one call per originally
        # missing question), without pretending rejected posts filled a slot.
        call_budget = to_draft
        while to_draft > 0 and variant < call_budget:
            if not await _still_running(run_id):
                raise _RunReleased()
            count = min(to_draft, MAX_QUESTIONS_PER_CALL)
            comparison = await _capture_comparison(
                draft=target.draft, lesson=lesson, requested_by=requested_by, run_id=run_id,
            )
            try:
                result = await _generate(provider, lesson=lesson, count=count, variant=variant,
                                         comparison=comparison)
            except AssessmentGenerationError as exc:
                if exc.code in NO_VALID_QUESTIONS_CODES:
                    # Count the skipped lesson and continue the run to completion.
                    logger.info(
                        "assessment_generation_lesson_skipped",
                        extra={
                            "assessment_generation": {
                                "event_type": "lesson_skipped",
                                "run_id": run_id,
                                "lesson_id": lesson.lesson_id,
                            }
                        },
                    )
                    break
                raise
            # Law 19a: the surplus of a generous answer is clipped before it is written.
            questions = list(result.questions)[:count]
            written = await _write_drafts(
                draft=target.draft, lesson=lesson, result=result, questions=questions, run_id=run_id,
                next_position=next_position, requested_by=requested_by,
                input_lesson_count=len(fed), output_so_far=output + written_total,
                comparison=comparison,
            )
            next_position += written
            written_total += written
            to_draft -= written
            variant += 1
            if written == 0:
                break
        # The counts so far, so an aborted run carries its number; None means the row was
        # released under the job and the job stops here.
        progress = await assessments_repo.record_generation_run_progress(
            run_id=run_id, input_lesson_count=len(fed), output_question_count=output + written_total
        )
        if progress is None:
            raise _RunReleased()
    return written_total


async def execute_run(*, run_id: str, provider: AssessmentQuestionGenerationProvider | None = None) -> dict[str, Any]:
    """Runs one requested job to completion or failure; never raises out of a failed run."""
    run = await assessments_repo.get_generation_run(run_id=run_id)
    if run is None:
        raise AssessmentGenerationError("assessment_generation_run_not_found", status_code=404)
    provider = provider or build_configured_assessment_question_generation_provider()
    taken = await assessments_repo.mark_generation_run_running(run_id=run_id)
    if taken is None:
        # Only a `requested` run may start: a second executor (a retry, a duplicate
        # scheduler) finds the row taken and does nothing.
        raise AssessmentGenerationError("assessment_generation_run_not_requested", status_code=409)
    fed: set[str] = set()  # the lessons handed to the model; `input_lesson_count`
    output = 0
    try:
        provider.assert_model_ratified()
        plan = await plan_run(course_id=str(run["course_id"]))
        for target in plan.targets:
            output += await _draft_target(target=target, run_id=run_id, provider=provider, fed=fed,
                                          output=output, requested_by=str(run["requested_by"]))
        # Guarded: a row released meanwhile is returned as it stands, never completed over it.
        return await assessments_repo.complete_generation_run(
            run_id=run_id, input_lesson_count=len(fed), output_question_count=output
        )
    except _RunReleased:
        logger.info(
            "assessment_generation_run_released",
            extra={"assessment_generation": {"event_type": "run_released", "run_id": run_id}},
        )
        current = await assessments_repo.get_generation_run(run_id=run_id)
        return current if current is not None else dict(taken)
    except AssessmentGenerationError as exc:
        logger.warning(
            "assessment_generation_run_failed",
            extra={"assessment_generation": {"event_type": "run_failed", "run_id": run_id, "error_code": exc.code}},
        )
        return await assessments_repo.fail_generation_run(run_id=run_id, error_code=exc.code)
    except Exception as exc:  # the job never leaves a run hanging in `running`
        logger.exception("assessment_generation_run_crashed", extra={"assessment_generation": {"run_id": run_id}})
        return await assessments_repo.fail_generation_run(
            run_id=run_id, error_code=f"unexpected:{type(exc).__name__}"[:120]
        )


async def _reserve_run_request(
    *, course_family_id: str | None, requested_by: str, conn: Any,
) -> None:
    """Reserve the actor before the existing family request mutex.

    Family metadata writers use actor UPDATE then core-family UPDATE. A run
    request must take the same order before its full CRED family preparation;
    upgrading a weaker core-family reservation afterwards would invert it.
    """
    from ..repositories import assessment_reviews

    await assessment_reviews.reserve_source_change(
        family_ids=[course_family_id] if course_family_id else [], subject_ids=[requested_by], conn=conn
    )
    active = await course_achievements.lock_protocol(conn=conn)
    if active:
        await conn.execute(
            "select user_id from app.auth_subjects where user_id=%s::uuid for update",
            (requested_by,),
        )
    if course_family_id:
        await assessments_repo.lock_course_family(course_family_id=course_family_id, conn=conn)
        if active:
            await assessments_repo.reserve_assessment_references(
                course_family_id=course_family_id, subject_ids=[requested_by], conn=conn,
            )


async def _request_row(
    *,
    course_id: str,
    course_family_id: str | None,
    requested_by: str,
    provider: AssessmentQuestionGenerationProvider,
    conn: Any,
) -> dict[str, Any]:
    """Law 19b inside the caller's transaction: the family row locked, stale runs released, the
    active run returned with ``reused`` when one remains; else the need is counted and, when
    something is to fill, the ``requested`` row is written. The job is not started here."""
    await _reserve_run_request(course_family_id=course_family_id, requested_by=requested_by, conn=conn)
    if course_family_id:
        await assessments_repo.release_stale_family_runs(course_family_id=course_family_id, conn=conn)
        active = await assessments_repo.active_family_generation_run(course_family_id=course_family_id, conn=conn)
        if active is not None:
            return {**active, "reused": True}
    plan = await plan_run(course_id=course_id, conn=conn)
    from ..repositories import assessment_reviews
    for target in plan.targets:
        if target.assessment["scope"] == "family" and target.counts and target.need > 0:
            head = await assessment_reviews.head(version_id=str(target.draft["id"]), conn=conn)
            if head and head["state"] in {"requested", "approved", "published"}:
                raise AssessmentGenerationError("review_locked", status_code=409)
    if plan.need <= 0:
        raise AssessmentGenerationError(NOTHING_TO_FILL, status_code=409)
    run = await assessments_repo.create_generation_run(
        course_id=course_id,
        requested_by=requested_by,
        model=provider.provider_model,
        register_row=ASSESSMENT_GENERATION_REGISTER_ROW,
        conn=conn,
    )
    return {**run, "reused": False}


async def start_run(
    run: dict[str, Any], *, provider: AssessmentQuestionGenerationProvider | None = None
) -> dict[str, Any]:
    """Schedules the job for a committed ``requested`` row (ACA02 §5.3: only after the commit);
    in the synchronous form runs it and returns the terminal row."""
    provider = provider or build_configured_assessment_question_generation_provider()
    if RUN_IN_BACKGROUND:
        task = asyncio.create_task(_run_in_background(run_id=str(run["id"]), provider=provider))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
        return run
    return {**(await execute_run(run_id=str(run["id"]), provider=provider)), "reused": False}


async def request_run(
    *, course_id: str, requested_by: str, provider: AssessmentQuestionGenerationProvider | None = None
) -> dict[str, Any]:
    provider = provider or build_configured_assessment_question_generation_provider()
    provider.assert_model_ratified()
    course = await assessments_repo.get_course_family_of_course(course_id=course_id)
    family_id = str((course or {}).get("course_group_id") or "") or None
    run = await _in_transaction(None, lambda conn: _request_row(
        course_id=course_id, course_family_id=family_id, requested_by=requested_by, provider=provider, conn=conn
    ))
    if run["reused"]:
        return run
    return await start_run(run, provider=provider)


async def request_step_run(
    *,
    course_id: str,
    course_family_id: str,
    requested_by: str,
    title: str,
    assessment_id: str | None = None,
    provider: AssessmentQuestionGenerationProvider | None = None,
) -> dict[str, Any]:
    """The step button (ACA02 §5.9): the course sub-test — scope ``course``, draw five, the
    catalog's title — with its first draft and the run's ``requested`` row in one transaction
    when the placement is missing (a placement without a draft gets one, one with a draft is
    kept), the job scheduled only after the commit. Returns ``{assessment, created, run}``;
    the run carries ``reused`` when a family run was already active."""
    provider = provider or build_configured_assessment_question_generation_provider()
    provider.assert_model_ratified()

    async def _execute(conn: Any) -> tuple[dict[str, Any], bool, dict[str, Any]]:
        await _reserve_run_request(course_family_id=course_family_id, requested_by=requested_by, conn=conn)
        placements = await assessments_repo.list_course_assessments(course_id=course_id, conn=conn)
        subtest = next(
            (a for a in placements if str(a["scope"]) == "course" and str(a.get("status")) != "retired"), None
        )
        created = False
        if subtest is None:
            subtest, _draft = await assessments_repo.create_placement_with_draft(
                course_family_id=course_family_id, scope="course", course_id=course_id, title=title,
                served_question_count=assessments_repo.BANK_RATIO_SUBTEST, author_user_id=requested_by,
                assessment_id=assessment_id, conn=conn,
            )
            created = True
        elif await assessments_repo.get_draft_version(assessment_id=str(subtest["id"]), conn=conn) is None:
            await assessments_repo.create_draft_version(assessment_id=str(subtest["id"]), conn=conn)
        run = await _request_row(
            course_id=course_id,
            course_family_id=course_family_id,
            requested_by=requested_by,
            provider=provider,
            conn=conn,
        )
        return subtest, created, run

    subtest, created, run = await _in_transaction(None, _execute)
    if not run["reused"]:
        run = await start_run(run, provider=provider)
    return {"assessment": subtest, "created": created, "run": run}


async def _run_in_background(*, run_id: str, provider: AssessmentQuestionGenerationProvider) -> None:
    try:
        await execute_run(run_id=run_id, provider=provider)
    except Exception:
        logger.exception("assessment_generation_background_failed", extra={"assessment_generation": {"run_id": run_id}})


async def release_stale_runs_of_course(course_id: str) -> str | None:
    """Law 19b's release for the reads that start from a course; returns the family id."""
    course = await assessments_repo.get_course_family_of_course(course_id=course_id)
    family_id = str((course or {}).get("course_group_id") or "") or None
    if family_id:
        await assessments_repo.release_stale_family_runs(course_family_id=family_id)
    return family_id


async def describe_run(run: dict[str, Any]) -> dict[str, Any]:
    """The run with its ``no_text`` lessons, recomputed from the course (they are not stored),
    the course's title, its progress and the drafts per placement derived from the drafts,
    the release reason, and the run's drafts that remain unapproved — the ``n`` of the status
    sentence, derived from the drafts and never from the stored total (ACA02 §5.4)."""
    run_id = str(run["id"])
    lessons = await _course_lessons(str(run["course_id"]))
    course = await assessments_repo.get_course_family_of_course(course_id=str(run["course_id"]))
    counts = await assessments_repo.run_progress(run_id=run_id)
    text_lesson_count = sum(1 for lesson in lessons if lesson.has_text)
    # Count all lessons passed to the model, including those that produced no valid draft.
    fed = int(run.get("input_lesson_count") or 0)
    status = str(run.get("status"))
    return {
        **run,
        "no_text_lessons": [
            {"lesson_id": lesson.lesson_id, "lesson_title": lesson.lesson_title, "text_length": lesson.text_length}
            for lesson in lessons
            if not lesson.has_text
        ],
        "text_lesson_count": text_lesson_count,
        "course_title": str((course or {}).get("title") or ""),
        "unapproved_draft_count": await assessments_repo.count_run_unapproved_drafts(run_id=run_id),
        "progress": {
            "lessons_done": counts["lessons_done"],
            "lessons_total": text_lesson_count,
            "lessons_skipped": max(0, fed - counts["lessons_done"]),
            "drafts_so_far": counts["drafts_so_far"],
        },
        "written": await assessments_repo.count_run_drafts(run_id=run_id),
        "release_reason": RELEASED_STALE
        if status == STATUS_FAILED and run.get("error_code") == RELEASED_STALE
        else None,
    }


async def describe_course_generation(*, course_id: str, course_family_id: str | None) -> dict[str, Any]:
    """What the Studio read says about generation for one course (ACA02 §5.2), computed after
    the stale release: whether a run can start, what each bank still lacks, the family's
    active run and its latest run while it is active or while unapproved drafts from it remain."""
    active = latest = None
    if course_family_id:
        await assessments_repo.release_stale_family_runs(course_family_id=course_family_id)
        active = await assessments_repo.active_family_generation_run(course_family_id=course_family_id)
        latest = await assessments_repo.latest_family_generation_run(course_family_id=course_family_id)
    plan = await plan_run(course_id=course_id)
    described_active = await describe_run(active) if active is not None else None
    described_latest = None
    if latest is not None:
        candidate = await describe_run(latest)
        if (str(candidate["status"]) in ACTIVE_STATUSES or int(candidate["unapproved_draft_count"]) > 0
                or int(candidate["rephrase_rejected_count"]) > 0):
            described_latest = candidate
    family_target = next((t for t in plan.targets if str(t.assessment["scope"]) == "family"), None)
    return {
        "can_generate": active is None and plan.need > 0,
        "needed": plan.needed(),
        "targets": [
            {"assessment_id": str(t.assessment["id"]), "scope": str(t.assessment["scope"]),
             "need": t.need if t.counts else 0, "text_lessons": len(t.pool), "share": t.share}
            for t in plan.targets
        ],
        "family_share": (
            {"quota": family_target.share, "drafted": family_target.existing,
             "approved": family_target.approved, "need": family_target.need}
            if family_target is not None else None
        ),
        "active_run": described_active,
        "latest_run": described_latest,
    }


async def regenerate_question(
    *, question_id: str, requested_by: str, provider: AssessmentQuestionGenerationProvider | None = None
) -> dict[str, Any]:
    """Replaces one draft question with a new draft from the same lesson, unapproved (Law 15, Law 19)."""
    provider = provider or build_configured_assessment_question_generation_provider()
    provider.assert_model_ratified()
    question = await assessments_repo.get_question(question_id=question_id)
    if question is None:
        raise AssessmentGenerationError("assessment_generation_question_not_found", status_code=404)
    version = await assessments_repo.get_version(version_id=str(question["version_id"]))
    if version is None or version.get("published_at") is not None:
        raise AssessmentGenerationError("assessment_generation_version_frozen", status_code=409)
    lesson_id = assessments_repo.canonical_source_lesson_id(question.get("source_block_ref"))
    lesson_row = await assessments_repo.get_lesson_with_content(lesson_id=lesson_id) if lesson_id else None
    if lesson_row is None:
        raise AssessmentGenerationError("assessment_generation_question_without_lesson", status_code=409)
    lesson = extract_lesson_text(
        lesson_id=lesson_id, lesson_title=str(lesson_row.get("lesson_title") or ""),
        content_document=lesson_row.get("content_document"), content_markdown=lesson_row.get("content_markdown"),
    )
    original_keys = await assessments_repo.get_answer_keys(question_ids=[question_id])

    async def _initial_check(conn: Any):
        assessment, _version = await _lock_generation_write(
            draft=version, lesson=lesson, requested_by=requested_by, conn=conn,
        )
        if await assessments_repo.get_question(question_id=question_id, conn=conn) != question:
            raise AssessmentGenerationError("assessment_generation_question_changed", status_code=409)
        if await assessments_repo.get_answer_keys(question_ids=[question_id], conn=conn) != original_keys:
            raise AssessmentGenerationError("assessment_generation_question_changed", status_code=409)
        return assessment, await _comparison_context(assessment, lesson, conn=conn)

    assessment, comparison = await _in_generation_transaction(_initial_check)
    result = await _generate(provider, lesson=lesson, count=1, variant=int(question["position"]),
                             comparison=comparison)

    async def _replace(conn: Any) -> dict[str, Any]:
        current_assessment, current_comparison = await _initial_check(conn)
        _assert_comparison(current_comparison, comparison)
        post = None
        duplicate = False
        for drafted in result.questions:
            try:
                candidate = _validated_generated_question(
                    scope=str(assessment["scope"]), lesson=lesson, question=drafted
                )
            except AssessmentQuestionValidationError:
                continue
            if (current_comparison is not None
                    and comparison_service.duplicate_question_ids(candidate["prompt"], current_comparison)):
                duplicate = True
                continue
            post = candidate
            break
        if post is None:
            if duplicate:
                raise AssessmentGenerationError("diploma_duplicate_subtest", status_code=409,
                                                question_ids=(question_id,))
            raise AssessmentGenerationError("assessment_generation_openai_no_valid_questions", status_code=502)
        edited = await assessments_repo.upsert_draft_question(
            version_id=str(version["id"]), question_id=question_id, position=int(question["position"]),
            kind=post["kind"], prompt=post["prompt"], options=post["options"], explanation=post["explanation"],
            source_block_ref=post["source_block_ref"], authored_by_authority="teacher",
            source={
                "model": result.provider_model, "provider": result.provider_name,
                "provider_model_version": result.provider_model_version,
                "register_row": ASSESSMENT_GENERATION_REGISTER_ROW, "regenerated_by": requested_by,
                "provider_generation_id": result.provider_generation_id,
                "input_hash": lesson.input_hash, "source_revision": lesson.source_revision,
                **({"diploma_comparison": current_comparison.provenance()}
                   if current_comparison is not None else {}),
            },
            correct=post["correct"], conn=conn, locked_assessment=current_assessment,
        )
        return {**edited, "correct": post["correct"]}

    return await _in_generation_transaction(_replace)
