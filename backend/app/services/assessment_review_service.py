from __future__ import annotations

import hashlib
import json
from typing import Any, Sequence

from psycopg.rows import dict_row

from ..db import pool
from ..repositories import assessments as repo, assessment_reviews as reviews, credentials
from . import diploma_owner_authority as authority
from . import assessment_diploma_comparison_service as comparison
from .assessment_presentation_service import compose_presentation
from .assessment_review_readiness import (
    GenerationInProgress, ReviewBankSize, ReviewQuestionProblem, ReviewReadiness,
    ReviewStepShortfalls, ReviewUnapproved, StaticReviewBlocker,
)


class ReviewRefused(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 409, reasons: list[str] | None = None,
                 question_ids: Sequence[str] = ()):
        self.code, self.status_code, self.reasons = code, status_code, reasons or []
        self.question_ids = tuple(question_ids)
        super().__init__(code)


async def _assert_comparison(*, assessment: dict, version: dict, conn: Any) -> None:
    questions = await repo.list_version_questions(version_id=str(version["id"]), conn=conn)
    try:
        await comparison.validate_bank(assessment=assessment, questions=questions, conn=conn)
    except comparison.DiplomaDuplicateSubtestError as exc:
        raise ReviewRefused(exc.code, question_ids=exc.question_ids) from exc


async def readiness(*, assessment: dict, version: dict, conn: Any) -> ReviewReadiness:
    """Teacher completeness, without circular title/operator/Aveli approvals."""
    if version.get("published_at") or version.get("retired_at") or assessment.get("status") == "retired":
        return ReviewReadiness((StaticReviewBlocker("version_frozen"),))
    questions = await repo.list_version_questions(version_id=str(version["id"]), conn=conn)
    keys = await repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=conn)
    blockers = []
    try:
        await repo._validate_teacher_bank(assessment=assessment, questions=questions, keys=keys, conn=conn)
    except repo.AssessmentQuestionInvalidError as exc:
        blockers.append(ReviewQuestionProblem(exc.field))
    except comparison.DiplomaDuplicateSubtestError:
        blockers.append(StaticReviewBlocker("diploma_duplicate_subtest"))
    bank_size = sum(q.get("authored_by_authority") == "teacher" for q in questions)
    minimum = repo.BANK_RATIO_DIPLOMA * int(assessment["served_question_count"])
    if bank_size < minimum:
        blockers.append(ReviewBankSize(bank_size, minimum))
    unapproved = sum(not q.get("approved_at") for q in questions)
    if unapproved:
        blockers.append(ReviewUnapproved(unapproved))
    if not (await repo.family_eligibility(course_family_id=str(assessment["course_family_id"]), conn=conn))["eligible"]:
        blockers.append(StaticReviewBlocker("family_not_diploma_eligible"))
    lesson_ids = await repo.compute_lesson_set(assessment=assessment, conn=conn)
    allocation = await repo.family_bank_allocation(
        assessment=assessment, version=version, questions=questions, lesson_ids=lesson_ids, conn=conn
    )
    shortfalls = tuple(
        (share["step_index"], share["approved"], share["quota"])
        for share in allocation["shares"] if share["missing"]
    )
    if shortfalls:
        blockers.append(ReviewStepShortfalls(shortfalls))
    reasons = []
    if allocation["invalid_sources"]:
        reasons.append("family_share_invalid_source")
    material = await repo.lesson_material_refusal(questions=questions, lesson_ids=lesson_ids, conn=conn)
    if material:
        reasons.append(material)
    definition = await credentials.get_definition(course_family_id=str(assessment["course_family_id"]), conn=conn)
    from .assessment_readiness_service import definition_refusals

    reasons.extend(
        r
        for r in definition_refusals(definition, assessment_id=str(assessment["id"]), require_active=False)
        if r != "title_not_approved"
    )
    if definition and not str(definition.get("title") or "").strip():
        reasons.append("title_blank")
    blockers.extend(StaticReviewBlocker(code) for code in dict.fromkeys(reasons))
    active_run = await repo.active_family_generation_run(
        course_family_id=str(assessment["course_family_id"]), conn=conn
    )
    if active_run:
        from .assessment_generation_service import plan_run
        plan = await plan_run(course_id=str(active_run["course_id"]), conn=conn)
        if any(t.counts and t.need > 0 and str(t.draft["id"]) == str(version["id"]) for t in plan.targets):
            return ReviewReadiness((*blockers, GenerationInProgress(course_title=active_run["course_title"])))
    return ReviewReadiness(tuple(blockers))


async def projection(*, assessment: dict, version: dict | None, role: str,
                     actor_user_id: str | None = None, conn: Any | None = None) -> dict:
    if assessment.get("scope") != "family" or version is None:
        return {}
    if conn is None:
        async with pool.connection() as active:
            return await projection(
                assessment=assessment, version=version, role=role, actor_user_id=actor_user_id, conn=active
            )
    from . import assessment_review_notification_service as notices
    from . import studio_assessment_presentation_service as presentation
    current_snapshot, revision = await reviews.snapshot(version_id=str(version["id"]), conn=conn)
    head = await reviews.head(version_id=str(version["id"]), conn=conn)
    state = head["state"] if head else None
    frozen = bool(version.get("published_at") or version.get("retired_at") or assessment.get("status") == "retired")
    editable = not frozen and state not in {"requested", "approved", "published"}
    readiness_result = (
        await readiness(assessment=assessment, version=version, conn=conn)
        if editable else ReviewReadiness()
    )
    reasons = readiness_result.codes
    actions = []
    if role == "studio":
        if editable and not reasons:
            actions = ["request"]
        elif not frozen and state in {"requested", "approved"}:
            actions = ["withdraw"] + (["publish"] if state == "approved" else [])
    elif not frozen:
        try:
            binding = authority._approved_binding()
            eligible = actor_user_id is not None and str(binding.subject_user_id) == actor_user_id
            if eligible:
                subject = await (
                    await conn.execute(
                        "select role::text,deletion_state::text from app.auth_subjects where user_id=%s::uuid",
                        (actor_user_id,),
                    )
                ).fetchone()
                eligible = subject is not None and tuple(subject) == ("admin", "active")
        except authority.DiplomaOwnerAuthorityError:
            eligible = False
        if eligible and state in {"requested", "approved"}:
            actions = (["approve"] if state == "requested" else []) + ["return"]
    fields = {}
    prefix = "assessment." + role + ".review_request."
    n = int(version["version"])
    if role == "studio":
        fields.update({"confirm_body": (prefix + "confirm.body", {"version": n}),
                       "withdraw_body": (prefix + "withdraw.body", {"version": n})})
    if state:
        key = prefix + state
        if state == "published":
            key = "assessment.operator.version.published"
        if role == "operator" and state not in {"requested", "withdrawn"}:
            key = "assessment.operator.version." + (
                "approved" if state == "approved" else "published" if state == "published" else "draft"
            )
        fields["status"] = (
            key,
            {"version": n} if key.endswith(".requested") or (role == "studio" and state != "published") else {},
        )
    if state == "invalidated" and head and head.get("reason") == "comparison_changed":
        fields["comparison_changed"] = (prefix + "comparison_changed", {})
    review = {
        "submission_id": str(head["submission_id"]) if head else None,
        "state": state,
        "review_revision": head["revision_hash"] if head and not editable else revision,
        "editable": editable,
        "actions": actions,
        "reason": head.get("reason") if head else None,
        "event_id": str(head["last_event_id"]) if head else None,
        "presentation": compose_presentation(fields) if fields else {},
    }
    # Complex publication counts have their own rich existing projection. The
    # review readiness keeps the stable reason code and catalog-owned sentence.
    refusal_rows = presentation.review_readiness_refusals(readiness_result)
    return {
        "review": review,
        "review_revision": review["review_revision"],
        "review_readiness": {"ready": editable and not reasons, "refusals": refusal_rows},
        "review_notices": await notices.review_notices(
            assessment_id=str(assessment["id"]), actor_user_id=actor_user_id, role=role, conn=conn
        )
        if actor_user_id
        else [],
    }


def _request_hash(action: str, assessment_id: str, submission_id: str | None, revision: str,
                  reviewed: Sequence[str], reason: str | None, version_number: int | None) -> str:
    value = {"action": action, "assessment_id": assessment_id, "submission_id": submission_id,
             "revision": revision, "reviewed_question_ids": list(reviewed), "reason": reason,
             "version_number": version_number}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def command_presentation(action: str, version: int) -> dict:
    if action == "approved":
        return compose_presentation({"status": ("assessment.operator.approve.done", {"n": version})})
    if action == "published":
        return compose_presentation({"status": ("assessment.operator.version.published", {})})
    return compose_presentation({"status": ("assessment.studio.review_request." + action, {"version": version})})


async def command(*, action: str, assessment_id: str, actor_user_id: str, command_id: str,
                  expected_review_revision: str, submission_id: str | None = None,
                  reviewed_question_ids: Sequence[str] = (), reason: str | None = None,
                  version_number: int | None = None, conn: Any | None = None) -> dict:
    if conn is None:
        async with pool.connection() as active:
            async with active.transaction():
                return await command(
                    action=action,
                    assessment_id=assessment_id,
                    actor_user_id=actor_user_id,
                    command_id=command_id,
                    expected_review_revision=expected_review_revision,
                    submission_id=submission_id,
                    reviewed_question_ids=reviewed_question_ids,
                    reason=reason,
                    version_number=version_number,
                    conn=active,
                )
    initial = await repo.get_assessment(assessment_id=assessment_id, conn=conn)
    if initial is None:
        raise ReviewRefused("assessment_not_found", status_code=404)
    if initial["scope"] != "family":
        raise ReviewRefused("not_a_diploma_test")
    family_id = str(initial["course_family_id"])
    if action == "published" and not await repo.reserve_diploma_requirement_context(
        course_family_id=family_id, subject_ids=[actor_user_id], conn=conn,
    ):
        raise ReviewRefused("review_changed")
    await reviews.reserve_source_change(family_ids=[family_id], subject_ids=[actor_user_id], conn=conn)
    await repo.reserve_assessment_references(course_family_id=family_id, subject_ids=[actor_user_id], conn=conn)
    verified = None
    if action in {"approved", "returned"}:
        try:
            verified = await authority.require_diploma_owner_actor(actor_user_id, conn=conn)
        except authority.DiplomaOwnerAuthorityError as exc:
            raise ReviewRefused("access_denied", status_code=403) from exc
    else:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "select role::text,deletion_state::text from app.auth_subjects where user_id=%s::uuid", (actor_user_id,)
            )
            actor = await cur.fetchone()
        family = await repo.get_course_family(course_family_id=family_id, conn=conn)
        if (
            not actor
            or actor["deletion_state"] != "active"
            or actor["role"] not in {"teacher", "admin"}
            or str(family["teacher_id"]) != actor_user_id
        ):
            raise ReviewRefused("access_denied", status_code=403)
    await conn.execute(
        "select pg_advisory_xact_lock(hashtextextended(%s,0))",
        ("assessment-review-command:" + actor_user_id + ":" + command_id,),
    )
    digest = _request_hash(
        action, assessment_id, submission_id, expected_review_revision, reviewed_question_ids, reason, version_number
    )
    previous = await reviews.command(actor_user_id=actor_user_id, command_id=command_id, conn=conn)
    if previous:
        if previous["request_hash"] != digest:
            raise ReviewRefused("review_changed")
        saved = await reviews.submission(submission_id=str(previous["submission_id"]), conn=conn)
        if str(saved["original_assessment_id"]) != assessment_id:
            raise ReviewRefused("review_changed")
        version = await repo.get_version(version_id=str(saved["original_version_id"]), conn=conn)
        return {
            "event_id": str(previous["id"]),
            "created": False,
            "replayed": True,
            "presentation": command_presentation(previous["event_type"], int(saved["snapshot"]["version"]["version"])),
            **(
                await projection(
                    assessment=initial,
                    version=version,
                    role="operator" if action in {"approved", "returned"} else "studio",
                    actor_user_id=actor_user_id,
                    conn=conn,
                )
            ),
            "version": version,
        }
    try:
        assessment = await repo.lock_assessment_authoring(assessment_id=assessment_id, conn=conn)
    except repo.AssessmentPublicationRefusedError as exc:
        raise ReviewRefused("review_changed") from exc
    family = await repo.get_course_family(course_family_id=family_id, conn=conn)
    if str(assessment["course_family_id"]) != family_id or (
        action in {"requested", "withdrawn", "published"} and str(family["teacher_id"]) != actor_user_id
    ):
        raise ReviewRefused("review_changed")
    if action == "requested":
        version = await repo.get_draft_version(assessment_id=assessment_id, conn=conn)
    else:
        saved = await reviews.submission(submission_id=submission_id, conn=conn) if submission_id else None
        if not saved or str(saved["original_assessment_id"]) != assessment_id:
            raise ReviewRefused("review_request_missing")
        version = await repo.get_version(version_id=str(saved["original_version_id"]), conn=conn)
    if version is None:
        raise ReviewRefused("no_draft")
    if version_number is not None and int(version["version"]) != version_number:
        if not any(
            int(v["version"]) == version_number
            for v in await repo.list_versions(assessment_id=assessment_id, conn=conn)
        ):
            raise ReviewRefused("version_not_found", status_code=404)
        raise ReviewRefused("review_changed")
    if version.get("published_at") or version.get("retired_at") or assessment.get("status") == "retired":
        raise ReviewRefused("version_frozen")
    await conn.execute("select id from app.assessment_versions where id=%s::uuid for update", (str(version["id"]),))
    current_snapshot, revision = await reviews.snapshot(version_id=str(version["id"]), conn=conn)
    head = await reviews.head(version_id=str(version["id"]), conn=conn)
    if action == "requested":
        if head and head["state"] in {"requested", "approved", "published"}:
            raise ReviewRefused("review_locked")
        if revision != expected_review_revision:
            raise ReviewRefused("review_changed")
        reasons = (await readiness(assessment=assessment, version=version, conn=conn)).codes
        if "diploma_duplicate_subtest" in reasons:
            await _assert_comparison(assessment=assessment, version=version, conn=conn)
        if reasons:
            raise ReviewRefused("review_not_ready", reasons=reasons)
        try:
            binding = authority._approved_binding()
        except authority.DiplomaOwnerAuthorityError as exc:
            raise ReviewRefused("access_denied", status_code=403) from exc
        saved = await reviews.insert_submission(
            assessment_id=assessment_id, version_id=str(version["id"]), submitted_by=actor_user_id, conn=conn
        )
        event = await reviews.append_event(
            submission=saved,
            event_type=action,
            actor_user_id=actor_user_id,
            command_id=command_id,
            request_hash=digest,
            source_ref=reviews.binding_reference(binding),
            conn=conn,
        )
    else:
        if not head or str(head["submission_id"]) != submission_id or head["revision_hash"] != expected_review_revision:
            raise ReviewRefused("review_changed")
        allowed = {
            "approved": {"requested"},
            "published": {"approved"},
            "withdrawn": {"requested", "approved"},
            "returned": {"requested", "approved"},
        }
        if head["state"] not in allowed.get(action, set()):
            raise ReviewRefused("review_changed")
        if revision != head["revision_hash"]:
            raise ReviewRefused("review_changed")
        if action == "approved":
            from .operator_assessment_service import validate_reading, OperatorAssessmentRefused
            questions = await repo.list_version_questions(version_id=str(version["id"]), conn=conn)
            try:
                validate_reading(questions=questions, reviewed_question_ids=reviewed_question_ids)
            except OperatorAssessmentRefused as exc:
                raise ReviewRefused(exc.code) from exc
            reasons = (await readiness(assessment=assessment, version=version, conn=conn)).codes
            if "diploma_duplicate_subtest" in reasons:
                await _assert_comparison(assessment=assessment, version=version, conn=conn)
            if reasons:
                raise ReviewRefused("review_not_ready", reasons=reasons)
            keys = await repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=conn)
            bank_hash = await repo.draft_question_bank_hash(
                assessment=assessment, questions=questions, keys=keys, conn=conn
            )
            lessons = await repo.compute_lesson_set(assessment=assessment, conn=conn)
            await conn.execute(
                """update app.assessment_versions set operator_approved_by=%s::uuid,
                operator_approved_at=clock_timestamp(),question_bank_hash=%s,lesson_ids=%s::uuid[] where id=%s::uuid""",
                (actor_user_id, bank_hash, lessons, str(version["id"])),
            )
        elif action in {"withdrawn", "returned"}:
            if action == "returned" and (not isinstance(reason, str) or not reason.strip() or len(reason) > 2000):
                raise ReviewRefused("reason_required")
            await conn.execute(
                (
                    'update app.assessment_versions set operator_approved_by=null,operator_approved_at=null where '
                    'id=%s::uuid'
                ),
                (str(version["id"]),),
            )
        elif action == "published":
            await _assert_comparison(assessment=assessment, version=version, conn=conn)
        # A published head precedes the assessment status write so SQL's author
        # edit lock sees the final state. Its deferred check binds the publication.
        event = await reviews.append_event(
            submission=saved,
            event_type=action,
            actor_user_id=actor_user_id,
            command_id=command_id,
            request_hash=digest,
            previous_event_id=str(head["last_event_id"]),
            reason=reason,
            source_ref=reviews.binding_reference(verified) if verified else None,
            reviewed_question_ids=reviewed_question_ids if action == "approved" else None,
            conn=conn,
        )
        if action == "published":
            version = await repo.publish_version(
                assessment_id=assessment_id, published_by=actor_user_id, conn=conn, review_submission_id=submission_id
            )
    await credentials.recompute_definition_readiness(course_family_id=family_id, conn=conn)
    version = await repo.get_version(version_id=str(version["id"]), conn=conn)
    return {
        "event_id": str(event["id"]),
        "created": action == "requested",
        "replayed": False,
        "version": version,
        "presentation": command_presentation(action, int(version["version"])),
        **await projection(
            assessment=assessment,
            version=version,
            role="operator" if action in {"approved", "returned"} else "studio",
            actor_user_id=actor_user_id,
            conn=conn,
        ),
    }
