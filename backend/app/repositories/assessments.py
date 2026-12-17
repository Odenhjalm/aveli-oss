
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..assessment_sources import canonical_source_lesson_id
from ..db import pool
from . import course_achievements
from ..services.assessment_question_validation import (
    AssessmentQuestionValidationError,
    validate_bank,
    validate_question,
)
from ..utils.lesson_document_validator import _ALLOWED_BLOCK_TYPES
from . import credentials as credentials_repo


# --------------------------------------------------------------------------- errors


class AssessmentNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment does not exist")


class AssessmentVersionNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment version does not exist")


class AssessmentQuestionNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment question does not exist")


class AssessmentPlacementConflictError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("an assessment already exists for this placement")


class AssessmentInvalidPlacementError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment placement does not match its scope")


class AssessmentDrawOutOfLawError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment draw size is outside ASMT01 section 7")


class AssessmentTitleBlankError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment title is blank")


class AssessmentVersionFrozenError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("published assessment version is immutable")


class AssessmentDraftExistsError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment already has a draft version")


class AssessmentQuestionPositionConflictError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment question position is taken")


class AssessmentQuestionCreationConflictError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment question creation identity conflicts")


class AssessmentQuestionSaveUnavailableError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment question save was refused by database invariants")


class AssessmentQuestionChangedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment question changed since the editor read")


class AssessmentQuestionInvalidError(RuntimeError):
    def __init__(self, *, field: str | None = None, reason: str | None = None) -> None:
        self.field = field
        self.reason = reason
        super().__init__("assessment question violates its constraints")


class AssessmentPublicationRefusedError(RuntimeError):
    """Publication refused; ``reasons`` are ACS01 section 2 / ACA01 section 4.1 codes."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = list(reasons)
        super().__init__("assessment publication refused: " + ", ".join(self.reasons))


class AssessmentDrawLockedError(RuntimeError):
    """The draw size is fixed (ACA02 §5.6, DCSA01 §3.2 as amended); ``reason`` is
    ``published`` or ``operator_approved``."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"assessment draw size is locked: {reason}")


class AssessmentPublishedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("a placement with a published version is never deleted (ASMT01 Law 8, Law 15)")


class AssessmentHasAttemptsError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("a placement with attempts is never deleted (ASMT01 Law 10)")


class AssessmentNoPublishedVersionError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment has no published version to copy")


_ASSESSMENT_COLUMNS = """
    id,
    course_family_id,
    scope,
    course_id,
    lesson_id,
    title,
    served_question_count,
    status,
    author_user_id,
    created_at,
    updated_at
"""

_VERSION_COLUMNS = """
    v.id,
    v.assessment_id,
    v.version,
    v.published_at,
    v.published_by,
    v.question_bank_hash,
    v.lesson_ids,
    v.operator_approved_by,
    v.operator_approved_at,
    v.created_at,
    r.retired_at,
    r.retired_lesson_id
"""

# The key is not here, and nothing in this module adds it to a question row.
_QUESTION_COLUMNS = """
    id,
    version_id,
    position,
    kind,
    prompt,
    options,
    explanation,
    source_block_ref,
    authored_by_authority,
    source,
    approved_by,
    approved_at,
    created_at
"""

_AVELI_QUESTION_COLUMNS = """
    id,
    version,
    position,
    kind,
    prompt,
    options,
    explanation,
    status,
    approved_by,
    approved_at,
    created_at
"""

FORBIDDEN_QUESTION_ROW_KEYS = frozenset({"correct"})

PUBLICATION_REFUSAL_NO_DRAFT = "no_draft"
PUBLICATION_REFUSAL_QUESTION_INVALID = "question_invalid"
PUBLICATION_REFUSAL_BANK_TOO_SMALL = "bank_too_small"
PUBLICATION_REFUSAL_UNAPPROVED = "unapproved"
PUBLICATION_REFUSAL_NO_SOURCE = "no_source"
PUBLICATION_REFUSAL_BOOLEAN_IN_DIPLOMA = "boolean_in_diploma"
PUBLICATION_REFUSAL_EMPTY_LESSON = "empty_lesson"
PUBLICATION_REFUSAL_OPERATOR_APPROVAL = "operator_approval"
PUBLICATION_REFUSAL_QA_CONFIRMATION = "qa_confirmation"
PUBLICATION_REFUSAL_AVELI_PART_MISSING = "aveli_part_missing"
PUBLICATION_REFUSAL_EMPTY_LESSON_SET = "empty_lesson_set"
PUBLICATION_REFUSAL_DEFINITION_MISSING = "definition_missing"
PUBLICATION_REFUSAL_TITLE_NOT_APPROVED = "title_not_approved"
PUBLICATION_REFUSAL_SIGNATURE_MISSING = "signature_missing"
PUBLICATION_REFUSAL_ASSESSMENT_NOT_BOUND = "assessment_not_bound"
PUBLICATION_REFUSAL_EXAMINER_MISSING = "examiner_missing"
PUBLICATION_REFUSAL_CONDUCT_UNAVAILABLE = "conduct_unavailable"
PUBLICATION_REFUSAL_FAMILY_NOT_ELIGIBLE = "family_not_diploma_eligible"
# ASMT01 Law 11a (ACA02 §4.5): the diploma test is publishable only when every step carries a
# published, unretired course sub-test; the refusal names the courses.
PUBLICATION_REFUSAL_SUBTEST_MISSING = "subtest_missing"
PUBLICATION_REFUSAL_FAMILY_SHARE_INCOMPLETE = "family_share_incomplete"
PUBLICATION_REFUSAL_FAMILY_SHARE_INVALID_SOURCE = "family_share_invalid_source"

# ASMT01 Law 7: bank ratio per scope, counted on the teacher's questions.
BANK_RATIO_SUBTEST = 5
BANK_RATIO_DIPLOMA = 3

# ACA02 §5.6 / DCSA01 §3.2 as amended: why a draw size cannot change.
DRAW_LOCK_PUBLISHED = "published"
DRAW_LOCK_OPERATOR_APPROVED = "operator_approved"

# DCSA01 §3.2 as amended by ACA02 §7.1: the operator approval's state on the diploma draft and
# the reason the Studio read explains its loss from.
OPERATOR_APPROVAL_APPROVED = "approved"
OPERATOR_APPROVAL_MISSING = "missing"
OPERATOR_APPROVAL_INVALIDATED = "invalidated"
APPROVAL_LOST_QUESTIONS_CHANGED = "questions_changed"
APPROVAL_LOST_LESSONS_CHANGED = "lessons_changed"
APPROVAL_LOST_SETTINGS_CHANGED = "settings_changed"

# ASMT01 §7 through ACA02 §4.9: the diploma test's lawful draw, default twenty.
DIPLOMA_DRAW_DEFAULT = 20
DIPLOMA_DRAW_RANGE = range(20, 26)

# ASMT01 Law 19b (ACA02 §4.8): the thirty minutes the law carries as one constant in the code,
# not in §7. A `requested` run older than this counted from its request, or a `running` run
# without a new draft for this long counted from its latest draft or else from its start, is
# released `failed` with this error code by any read or request that meets it.
GENERATION_RUN_STALE_MINUTES = 30
GENERATION_RUN_RELEASED_STALE = "released_stale"
GENERATION_RUN_ACTIVE_STATUSES = ("requested", "running")


def _constraint_name(exc: PsycopgError) -> str | None:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None)


def _map_assessment_error(exc: PsycopgError) -> RuntimeError | None:
    if getattr(exc.diag, "message_primary", None) == "assessment_review_locked":
        return AssessmentPublicationRefusedError(["review_locked"])
    constraint_name = _constraint_name(exc)
    if constraint_name in (
        "assessments_one_per_lesson_idx",
        "assessments_one_per_course_idx",
        "assessments_one_per_family_idx",
    ):
        return AssessmentPlacementConflictError()
    if constraint_name == "assessments_scope_placement_check":
        return AssessmentInvalidPlacementError()
    if constraint_name == "assessments_draw_size_in_law_check":
        return AssessmentDrawOutOfLawError()
    if constraint_name == "assessments_title_not_blank_check":
        return AssessmentTitleBlankError()
    return None


def _map_question_error(exc: PsycopgError) -> RuntimeError | None:
    primary = getattr(exc.diag, "message_primary", None)
    if primary == "assessment_review_locked":
        return AssessmentPublicationRefusedError(["review_locked"])
    if primary == "assessment_source_invalid":
        return AssessmentQuestionSaveUnavailableError()
    if primary == "assessment_integrity_invalid":
        return AssessmentQuestionSaveUnavailableError()
    constraint_name = _constraint_name(exc)
    if constraint_name == "assessment_questions_pkey":
        return AssessmentQuestionCreationConflictError()
    if constraint_name == "assessment_questions_version_position_key":
        return AssessmentQuestionPositionConflictError()
    if constraint_name and constraint_name.startswith("assessment_questions_"):
        return AssessmentQuestionInvalidError()
    if constraint_name and constraint_name.startswith("assessment_answer_keys_"):
        return AssessmentQuestionInvalidError()
    message = str(exc)
    if "immutable" in message and "Law 8" in message:
        return AssessmentVersionFrozenError()
    return None


async def _run(conn: Any | None, execute):
    if conn is not None:
        await conn.execute("select set_config('app.assessment_protocol','1',true)")
        return await execute(conn)
    async with pool.connection() as active_conn:  # type: ignore
        await active_conn.execute("select set_config('app.assessment_protocol','1',true)")
        result = await execute(active_conn)
        await active_conn.commit()
        return result


async def _run_question_write(conn: Any | None, execute):
    """Map known write refusals after the owned transaction has rolled back.

    Deferred pair constraints run at COMMIT, after the INSERT/UPDATE catch. An
    unknown commit/transport failure remains uncertain. Callers supplying their
    own connection retain responsibility for its eventual transaction boundary.
    """
    try:
        return await _run(conn, execute)
    except PsycopgError as exc:
        mapped = _map_question_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise


async def reserve_diploma_requirement_context(
    *, course_family_id: str, subject_ids: list[str], conn: Any,
) -> bool:
    """Reserve the full ASMT participant set before any DPP family lock.

    DPP and assessment publication/start must not acquire the family before a
    teacher or retained notification recipient that ASMT will later reserve.
    Discovery is repeated under the family lock; changed scope is a retry, not
    permission to acquire a newly discovered subject in reverse order.
    """
    from . import diploma_requirements
    from ..services import assessment_review_notification_service as notices

    await conn.execute("select app.assessment_lock_protocol()")
    recipients = await notices.review_recipient_subject_ids(
        family_ids=[course_family_id], conn=conn
    )
    subjects = sorted(set(map(str, subject_ids)) | set(map(str, recipients)))
    await diploma_requirements.lock(conn, subjects, [course_family_id])
    current = await notices.review_recipient_subject_ids(
        family_ids=[course_family_id], conn=conn
    )
    return set(map(str, current)).issubset(subjects)


async def reserve_assessment_references(
    *, course_family_id: str, subject_ids: list[str], conn: Any, core_for_share: bool = False,
) -> None:
    from . import assessment_reviews
    await assessment_reviews.reserve_source_change(family_ids=[course_family_id], subject_ids=subject_ids, conn=conn)
    async with conn.cursor() as cur:
        active = await course_achievements.lock_protocol(conn=conn)
        if subject_ids:
            await cur.execute(
                "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) order by user_id "
                + ("for update" if active else "for key share"),
                (sorted(set(subject_ids)),),
            )
            await cur.fetchall()
        await cur.execute("select id from app.course_families where id=%s::uuid "
                          + ("for share" if core_for_share else "for key share"), (course_family_id,))
        await cur.fetchall()
    if active:
        from .courses import _prepare_course_family_mutation

        await _prepare_course_family_mutation(conn, [course_family_id], subject_ids=subject_ids)


async def lock_assessment_family(*, course_family_id: str, conn: Any) -> None:
    """Share the existing course mutex in passive and enforced phases.

    Existing source/subject/core reservations precede this helper. The runtime
    advisory covers newly created passive families too; the established ASMT
    guard additionally coordinates enforced SQL writers. No row is adopted.
    """
    from .courses import _acquire_course_family_locks

    await _acquire_course_family_locks(conn, (course_family_id,))


async def lock_assessment_family_read(*, course_family_id: str, conn: Any) -> None:
    """Keep a multi-query projection stable while allowing other family reads.

    Match writers' guard-before-advisory order. No evidence is inserted, and a
    missing active guard is rejected by the existing SQL authority. Protocol
    activation cannot change the missing-guard rule during this transaction.
    """
    async with conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute(
            "select family_id from app.assessment_family_protocols where family_id=%s::uuid for share",
            (course_family_id,),
        )
        if await cur.fetchone() is None:
            await cur.execute("select app.assessment_lock_family(%s::uuid)", (course_family_id,))
        await cur.execute(
            "select pg_advisory_xact_lock_shared(hashtextextended(%s,0))",
            (f"app.courses.family:{course_family_id}",),
        )


async def lock_assessment_candidate(*, assessment_id: str, conn: Any) -> dict[str, Any]:
    discovered = await get_assessment(assessment_id=assessment_id, conn=conn)
    if discovered is None:
        raise AssessmentNotFoundError()
    await reserve_assessment_references(
        course_family_id=str(discovered["course_family_id"]), subject_ids=[], conn=conn,
    )
    await lock_assessment_family(course_family_id=str(discovered["course_family_id"]), conn=conn)
    async with conn.cursor() as cur:
        await cur.execute("select id from app.assessments where id = %s::uuid for update", (assessment_id,))
        if await cur.fetchone() is None:
            raise AssessmentNotFoundError()
    assessment = await get_assessment(assessment_id=assessment_id, conn=conn)
    assert assessment is not None
    return assessment


async def _lock_version_owner(*, version_id: str, conn: Any) -> dict[str, Any]:
    version = await get_version(version_id=version_id, conn=conn)
    if version is None:
        raise AssessmentVersionNotFoundError()
    await lock_assessment_candidate(assessment_id=str(version["assessment_id"]), conn=conn)
    async with conn.cursor() as cur:
        await cur.execute("select id from app.assessment_versions where id = %s::uuid for update", (version_id,))
        if await cur.fetchone() is None:
            raise AssessmentVersionNotFoundError()
    current = await get_version(version_id=version_id, conn=conn)
    assert current is not None
    if current.get("published_at") is not None:
        raise AssessmentVersionFrozenError()
    return current


async def _invalidate_draft_approval(*, assessment_id: str, conn: Any) -> None:
    """Clears the approver and the time on the draft; the reviewed bank hash and lesson set
    stay as the record the Studio read explains the loss from (DCSA01 §3.2 as amended by
    ACA02 §7.1). The schema requires only the by/at pair, and the hash only at publication."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.assessment_versions
               set operator_approved_by = null, operator_approved_at = null
             where assessment_id = %s::uuid and published_at is null
               and operator_approved_by is not null
            """, (assessment_id,),
        )
    from . import assessment_reviews
    assessment = await get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment:
        await assessment_reviews.invalidate_changed(
            family_ids=[str(assessment["course_family_id"])], conn=conn, source_ref="assessment_bank:" + assessment_id
        )


_PLACEMENT_IDENTITY_FIELDS = ("scope", "course_family_id", "course_id", "lesson_id")


def _placement_identity(assessment: dict[str, Any]) -> tuple[str | None, ...]:
    return tuple(str(assessment[key]) if assessment.get(key) is not None else None
                 for key in _PLACEMENT_IDENTITY_FIELDS)


async def _lock_publication_sources(*, assessment_id: str, conn: Any) -> tuple[dict[str, Any], set[str]]:
    async with conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
    assessment = await get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment is None:
        raise AssessmentNotFoundError()
    await reserve_assessment_references(
        course_family_id=str(assessment["course_family_id"]), subject_ids=[], conn=conn,
    )
    lesson_ids = await compute_lesson_set(assessment=assessment, conn=conn)
    async with conn.cursor() as cur:
        await cur.execute(
            """select id from app.lessons where id=any(%s::uuid[])
               order by id for update""", (lesson_ids,),
        )
        locked_ids = {str(row[0]) for row in await cur.fetchall()}
        # The Studio CAS updates lesson_contents directly. Lesson locks alone
        # cannot protect a reviewed document from that writer.
        await cur.execute(
            """select lesson_id from app.lesson_contents where lesson_id=any(%s::uuid[])
               order by lesson_id for share""", (sorted(locked_ids),),
        )
        await cur.fetchall()
    await lock_assessment_family(course_family_id=str(assessment["course_family_id"]), conn=conn)
    return assessment, locked_ids


async def lock_assessment_authoring(*, assessment_id: str, conn: Any) -> dict[str, Any]:
    discovered, locked_ids = await _lock_publication_sources(assessment_id=assessment_id, conn=conn)
    assessment = await lock_assessment_candidate(assessment_id=assessment_id, conn=conn)
    if (_placement_identity(assessment) != _placement_identity(discovered)
            or not set(await compute_lesson_set(assessment=assessment, conn=conn)).issubset(locked_ids)):
        raise AssessmentPublicationRefusedError(["review_changed"])
    return assessment


async def lock_draft_authoring(
    *, version_id: str, conn: Any, locked_assessment: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    version = await get_version(version_id=version_id, conn=conn)
    if version is None:
        raise AssessmentVersionNotFoundError()
    assessment_id = str(version["assessment_id"])
    if locked_assessment is None:
        assessment = await lock_assessment_authoring(assessment_id=assessment_id, conn=conn)
    else:
        if str(locked_assessment["id"]) != assessment_id:
            raise AssessmentPublicationRefusedError(["review_changed"])
        assessment = locked_assessment
    version = await _lock_version_owner(version_id=version_id, conn=conn)
    if assessment.get("status") == "retired" or version.get("retired_at"):
        raise AssessmentVersionFrozenError()
    async with conn.cursor() as cur:
        await cur.execute(
            "select state from app.assessment_review_heads where assessment_version_id=%s::uuid for share",
            (version_id,),
        )
        head = await cur.fetchone()
    if head is not None and head[0] in {"requested", "approved", "published"}:
        raise AssessmentPublicationRefusedError(["review_locked"])
    return assessment, version


def _validate_pair(*, scope: str, authority: str, question: dict[str, Any], correct: Any) -> None:
    try:
        validate_question(scope=scope, bank_authority=authority, question=question, correct=correct)
    except AssessmentQuestionValidationError as exc:
        raise AssessmentQuestionInvalidError(field=exc.field, reason=exc.reason) from exc


def _validate_bulk_question_ids(questions: list[dict[str, Any]]) -> None:
    identities: set[str] = set()
    for question in questions:
        if question.get("question_id") is not None and question.get("creation_id") is not None:
            raise AssessmentQuestionInvalidError(field="question_id", reason="conflicting_identity")
        raw = question.get("question_id") if question.get("question_id") is not None else question.get("creation_id")
        if raw is None:
            continue
        try:
            identity = str(UUID(str(raw)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AssessmentQuestionInvalidError(field="question_id", reason="invalid_identity") from exc
        if identity in identities:
            raise AssessmentQuestionInvalidError(field="question_id", reason="duplicate_identity")
        identities.add(identity)


async def validate_teacher_question_source(
    *, assessment: dict[str, Any], source_block_ref: Any, conn: Any,
) -> None:
    """Validate all supplied aliases against a real block in the allowed lesson.

    Manual media/list/CTA sources need no generator text threshold. This read
    grants no access to the referenced lesson and never returns its contents.
    """
    if isinstance(source_block_ref, dict) and not source_block_ref:
        return
    lesson_id = canonical_source_lesson_id(source_block_ref)
    if lesson_id is None or lesson_id not in await compute_lesson_set(assessment=assessment, conn=conn):
        raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select c.course_group_id, lc.content_document
                 from app.lessons l join app.courses c on c.id=l.course_id
                 left join app.lesson_contents lc on lc.lesson_id=l.id
                where l.id=%s::uuid""", (lesson_id,),
        )
        row = await cur.fetchone()
    if row is None or str(row["course_group_id"]) != str(assessment["course_family_id"]):
        raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
    validate_source_block(source_block_ref, row["content_document"])


def validate_source_block(source_block_ref: dict[str, Any], document: Any) -> None:
    """Check block identity after the caller has resolved the allowed lesson."""
    blocks = document.get("blocks") if isinstance(document, dict) else None
    if not isinstance(blocks, list):
        raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
    indexes = []
    for alias in ("block", "block_index"):
        if alias in source_block_ref:
            index = source_block_ref[alias]
            if type(index) is not int or not 0 <= index < len(blocks):
                raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
            indexes.append(index)
    if "block_id" in source_block_ref:
        block_id = source_block_ref["block_id"]
        if not isinstance(block_id, str) or not block_id.strip():
            raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
        matches = [index for index, block in enumerate(blocks)
                   if isinstance(block, dict) and block.get("id") == block_id]
        if len(matches) != 1:
            raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
        indexes.append(matches[0])
    if not indexes or len(set(indexes)) != 1:
        raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")
    block = blocks[indexes[0]]
    if (not isinstance(block, dict) or not isinstance(block.get("type"), str)
            or block["type"] not in _ALLOWED_BLOCK_TYPES):
        raise AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")


async def _validate_teacher_bank(
    *, assessment: dict[str, Any], questions: list[dict[str, Any]], keys: dict[str, Any], conn: Any,
) -> None:
    try:
        validate_bank(scope=str(assessment["scope"]), bank_authority="teacher", questions=questions, answer_keys=keys)
    except AssessmentQuestionValidationError as exc:
        raise AssessmentQuestionInvalidError(field=exc.field, reason=exc.reason) from exc
    for question in questions:
        if str(question.get("authored_by_authority")) != "teacher":
            raise AssessmentQuestionInvalidError()
        await validate_teacher_question_source(
            assessment=assessment, source_block_ref=question.get("source_block_ref"), conn=conn
        )
    from ..services import assessment_diploma_comparison_service as comparison

    await comparison.validate_bank(assessment=assessment, questions=questions, conn=conn)


# ----------------------------------------------------------------- assessments


async def create_assessment(
    *,
    course_family_id: str,
    scope: str,
    title: str,
    served_question_count: int,
    author_user_id: str,
    course_id: str | None = None,
    lesson_id: str | None = None,
    assessment_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Creates the placement; ``assessment_id`` lets the studio's PUT create under a chosen id."""
    query = f"""
        insert into app.assessments (
            id, course_family_id, scope, course_id, lesson_id, title,
            served_question_count, author_user_id
        )
        values (
            coalesce(%s::uuid, gen_random_uuid()),
            %s::uuid, %s::app.assessment_scope, %s::uuid, %s::uuid, %s, %s, %s::uuid
        )
        returning
            {_ASSESSMENT_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        # The schema pins the shape of a placement, not that the lesson lies in the
        # course; a lesson placement outside its course is refused here (ACA02 §5.6).
        if scope in {"course", "lesson"} and course_id:
            from .courses import _lock_course_family_transition

            # A placement and a cross-family move must agree on the current
            # course family. Reserve subjects/core/source rows before the same
            # family guards used by the move, also while ASMT is passive.
            # Lesson FK locks cannot be acquired late after the family guard.
            course = await _lock_course_family_transition(
                active_conn, course_id, target_family_id=course_family_id,
                lock_lesson_rows=scope == "lesson", subject_ids=[author_user_id],
            )
            if course is None or str(course["course_group_id"]) != str(course_family_id):
                raise AssessmentInvalidPlacementError()
        if scope == "family":
            await reserve_assessment_references(
                course_family_id=course_family_id, subject_ids=[author_user_id], conn=active_conn,
            )
            await lock_assessment_family(course_family_id=course_family_id, conn=active_conn)
            if not (await family_eligibility(course_family_id=course_family_id, conn=active_conn))["eligible"]:
                raise AssessmentPublicationRefusedError([PUBLICATION_REFUSAL_FAMILY_NOT_ELIGIBLE])
        if scope == "lesson" and lesson_id and course_id:
            async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "select 1 from app.lessons where id = %s::uuid and course_id = %s::uuid",
                    (lesson_id, course_id),
                )
                if await cur.fetchone() is None:
                    raise AssessmentInvalidPlacementError()
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    query,
                    (
                        assessment_id,
                        course_family_id,
                        scope,
                        course_id,
                        lesson_id,
                        title,
                        served_question_count,
                        author_user_id,
                    ),
                )
                row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_assessment_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            raise RuntimeError("assessment insert did not return a row")
        return dict(row)

    return await _run(conn, _execute)


async def get_assessment(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_ASSESSMENT_COLUMNS}
        from app.assessments
        where id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def list_course_assessments(
    *, course_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """Sub-tests placed after a lesson of the course or after the course itself."""
    query = f"""
        select
            {_ASSESSMENT_COLUMNS}
        from app.assessments
        where course_id = %s::uuid
        order by scope asc, created_at asc, id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def get_family_assessment(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The family's diploma test placement, if one exists."""
    query = f"""
        select
            {_ASSESSMENT_COLUMNS}
        from app.assessments
        where course_family_id = %s::uuid
          and scope = 'family'::app.assessment_scope
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def update_assessment(
    *,
    assessment_id: str,
    title: str | None = None,
    served_question_count: int | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """The teacher's placement edit (ACS01 section 2 PUT): title and draw size only.

    A changed draw size is refused with :class:`AssessmentDrawLockedError` while any
    version is published or the draft carries the operator's approval (ACA02 §5.6,
    DCSA01 §3.2 as amended); before that it only drops the approval.
    """
    query = f"""
        update app.assessments
           set title = coalesce(%s, title),
               served_question_count = coalesce(%s, served_question_count),
               updated_at = now()
         where id = %s::uuid
        returning
            {_ASSESSMENT_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        previous = await lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        async with active_conn.cursor() as cur:
            await cur.execute(
                (
                    'select 1 from app.assessment_review_heads h join app.assessment_versions v on '
                    'v.id=h.assessment_version_id\n'
                    "                where v.assessment_id=%s::uuid and h.state in ('requested','approved')"
                ),
                (assessment_id,),
            )
            if await cur.fetchone():
                raise AssessmentPublicationRefusedError(["review_locked"])
        if served_question_count is not None and served_question_count != int(previous["served_question_count"]):
            reason = await draw_lock_reason(assessment_id=assessment_id, conn=active_conn)
            if reason is not None:
                raise AssessmentDrawLockedError(reason)
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (title, served_question_count, assessment_id))
                row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_assessment_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            raise AssessmentNotFoundError()
        if (title is not None and title != previous["title"]) or (
            served_question_count is not None and served_question_count != int(previous["served_question_count"])
        ):
            await _invalidate_draft_approval(assessment_id=assessment_id, conn=active_conn)
        return dict(row)

    return await _run(conn, _execute)


# --------------------------------------------------------------------- versions


async def get_version(
    *, version_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_VERSION_COLUMNS}
        from app.assessment_versions as v
        left join app.assessment_version_retirements as r
          on r.version_id = v.id
        where v.id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (version_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def get_draft_version(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_VERSION_COLUMNS}
        from app.assessment_versions as v
        left join app.assessment_version_retirements as r
          on r.version_id = v.id
        where v.assessment_id = %s::uuid
          and v.published_at is null
        order by v.version desc
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def get_published_version(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """Latest publication, only if it is still usable; never an older fallback."""
    current, _ = await published_version_for_binding(assessment_id=assessment_id, conn=conn)
    return current


async def published_version_for_binding(
    *, assessment_id: str, conn: Any | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    latest = await latest_published_version(assessment_id=assessment_id, conn=conn)
    return (latest if latest is not None and latest.get("retired_at") is None else None, latest)


async def list_versions(
    *, assessment_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    query = f"""
        select
            {_VERSION_COLUMNS}
        from app.assessment_versions as v
        left join app.assessment_version_retirements as r
          on r.version_id = v.id
        where v.assessment_id = %s::uuid
        order by v.version asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def create_draft_version(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any]:
    """The next version number as an unpublished draft. One draft at a time."""

    async def _execute(active_conn: Any) -> dict[str, Any]:
        assessment = await lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select id from app.assessments where id = %s::uuid limit 1",
                (assessment_id,),
            )
            if await cur.fetchone() is None:
                raise AssessmentNotFoundError()
            await cur.execute(
                """
                select id
                  from app.assessment_versions
                 where assessment_id = %s::uuid
                   and published_at is null
                 limit 1
                """,
                (assessment_id,),
            )
            if await cur.fetchone() is not None:
                raise AssessmentDraftExistsError()
            await cur.execute(
                """
                insert into app.assessment_versions (assessment_id, version)
                select %s::uuid, coalesce(max(version), 0) + 1
                  from app.assessment_versions
                 where assessment_id = %s::uuid
                returning id
                """,
                (assessment_id, assessment_id),
            )
            inserted = await cur.fetchone()
        if inserted is None:
            raise RuntimeError("assessment version insert did not return a row")
        version = await get_version(version_id=str(inserted["id"]), conn=active_conn)
        assert version is not None
        from . import assessment_reviews

        await assessment_reviews.invalidate_changed(
            family_ids=[str(assessment["course_family_id"])],
            source_ref="assessment_new_version:" + assessment_id,
            conn=active_conn,
        )
        return version

    return await _run(conn, _execute)


async def set_operator_approval(
    *, version_id: str, operator_user_id: str, reviewed_bank_hash: str | None = None,
    reviewed_lesson_ids: list[str] | None = None, conn: Any | None = None,
    locked_assessment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Legacy unbound attestation is closed; use the exact review command."""

    raise AssessmentPublicationRefusedError(["review_request_missing"])


def _assert_no_key(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        forbidden = FORBIDDEN_QUESTION_ROW_KEYS.intersection(row.keys())
        if forbidden:
            raise RuntimeError(
                "question rows must never carry the answer key (ASMT01 Law 9): " + ", ".join(sorted(forbidden))
            )
    return rows


async def list_version_questions(
    *, version_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """The version's questions without the answer key, in position order."""
    query = f"""
        select
            {_QUESTION_COLUMNS}
        from app.assessment_questions
        where version_id = %s::uuid
        order by position asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (version_id,))
            rows = await cur.fetchall()
        return _assert_no_key([dict(row) for row in rows])

    return await _run(conn, _execute)


async def get_questions_by_ids(
    *, question_ids: list[str], conn: Any | None = None
) -> list[dict[str, Any]]:
    """Served questions for an attempt, without the answer key, in the given order."""
    if not question_ids:
        return []
    query = f"""
        select
            {_QUESTION_COLUMNS}
        from app.assessment_questions
        where id = any(%s::uuid[])
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (question_ids,))
            rows = await cur.fetchall()
        by_id = {str(row["id"]): dict(row) for row in rows}
        ordered = [by_id[q] for q in question_ids if q in by_id]
        return _assert_no_key(ordered)

    return await _run(conn, _execute)


_QUESTION_EDITOR_FIELDS = (
    "position", "kind", "prompt", "options", "explanation", "source_block_ref", "authored_by_authority", "source",
)


def question_editor_revision(question: dict[str, Any], correct: Any) -> str:
    """Bind an editor to content and key; approval changes are not content edits."""
    payload = {"id": str(question["id"]), "version_id": str(question["version_id"]),
               **{field: question.get(field) for field in _QUESTION_EDITOR_FIELDS}, "correct": correct}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=str).encode("utf-8")).hexdigest()


async def _creation_replay(
    *, version_id: str, question: dict[str, Any], conn: Any,
) -> dict[str, Any] | None:
    """A creation identity may acknowledge the same write, never replace it."""
    creation_id = question.get("creation_id")
    if creation_id is None:
        return None
    existing = await get_question(question_id=creation_id, conn=conn)
    if existing is None:
        return None
    if str(existing["version_id"]) != version_id:
        raise AssessmentQuestionCreationConflictError()
    if any(existing.get(field) != question.get(field) for field in _QUESTION_EDITOR_FIELDS):
        raise AssessmentQuestionCreationConflictError()
    keys = await get_answer_keys(question_ids=[str(existing["id"])], conn=conn)
    if keys.get(str(existing["id"])) != question.get("correct"):
        raise AssessmentQuestionCreationConflictError()
    return existing


async def upsert_draft_question(
    *,
    version_id: str,
    position: int,
    kind: str,
    prompt: str,
    options: list[Any],
    explanation: str,
    source_block_ref: dict[str, Any],
    authored_by_authority: str,
    source: dict[str, Any],
    correct: list[Any],
    question_id: str | None = None,
    creation_id: str | None = None,
    expected_revision: str | None = None,
    conn: Any | None = None,
    locked_assessment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Insert or replace a draft question together with its key, in one transaction.

    The key goes to ``app.assessment_answer_keys`` and is not part of the returned row.
    The database refuses this on a published version (ASMT01 Law 8).
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        assessment, candidate = await lock_draft_authoring(
            version_id=version_id, conn=active_conn, locked_assessment=locked_assessment)
        _validate_bulk_question_ids([{"question_id": question_id, "creation_id": creation_id}])
        proposed = {
            "creation_id": creation_id, "position": position, "kind": kind, "prompt": prompt,
            "options": options, "explanation": explanation, "source_block_ref": source_block_ref,
            "authored_by_authority": authored_by_authority, "source": source, "correct": correct,
        }
        if expected_revision is not None:
            if question_id is None or creation_id is not None:
                raise AssessmentQuestionInvalidError(field="expected_revision", reason="edit_required")
            existing = await get_question(question_id=question_id, conn=active_conn)
            if existing is None or str(existing["version_id"]) != version_id:
                raise AssessmentQuestionNotFoundError()
            keys = await get_answer_keys(question_ids=[str(existing["id"])], conn=active_conn)
            existing_correct = keys.get(str(existing["id"]))
            if expected_revision != question_editor_revision(existing, existing_correct):
                if (existing_correct == correct
                        and all(existing.get(field) == proposed.get(field) for field in _QUESTION_EDITOR_FIELDS)):
                    return existing
                raise AssessmentQuestionChangedError()
        replay = await _creation_replay(version_id=version_id, question=proposed, conn=active_conn)
        if replay is not None:
            return replay
        _validate_pair(scope=str(assessment["scope"]), authority="teacher", question={
            "kind": kind, "prompt": prompt, "options": options, "explanation": explanation,
            "source_block_ref": source_block_ref,
        }, correct=correct)
        if authored_by_authority != "teacher":
            raise AssessmentQuestionInvalidError()
        await validate_teacher_question_source(
            assessment=assessment, source_block_ref=source_block_ref, conn=active_conn
        )
        from ..services import assessment_diploma_comparison_service as comparison

        await comparison.validate_bank(assessment=assessment, questions=[{
            "id": question_id, "prompt": prompt, "source_block_ref": source_block_ref,
        }], conn=active_conn)
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                if question_id is None:
                    await cur.execute(
                        f"""
                        insert into app.assessment_questions (
                            id, version_id, position, kind, prompt, options, explanation,
                            source_block_ref, authored_by_authority, source
                        )
                        values (
                            coalesce(%s::uuid, gen_random_uuid()), %s::uuid, %s, %s::app.assessment_question_kind, %s, %s, %s,
                            %s, %s::app.assessment_authoring_authority, %s
                        )
                        returning
                            {_QUESTION_COLUMNS}
                        """,
                        (
                            creation_id,
                            version_id,
                            position,
                            kind,
                            prompt,
                            Jsonb(options),
                            explanation,
                            Jsonb(source_block_ref),
                            authored_by_authority,
                            Jsonb(source),
                        ),
                    )
                else:
                    await cur.execute(
                        f"""
                        update app.assessment_questions
                           set position = %s,
                               kind = %s::app.assessment_question_kind,
                               prompt = %s,
                               options = %s,
                               explanation = %s,
                               source_block_ref = %s,
                               authored_by_authority = %s::app.assessment_authoring_authority,
                               source = %s,
                               approved_by = null,
                               approved_at = null
                         where id = %s::uuid
                           and version_id = %s::uuid
                        returning
                            {_QUESTION_COLUMNS}
                        """,
                        (
                            position,
                            kind,
                            prompt,
                            Jsonb(options),
                            explanation,
                            Jsonb(source_block_ref),
                            authored_by_authority,
                            Jsonb(source),
                            question_id,
                            version_id,
                        ),
                    )
                row = await cur.fetchone()
                if row is None:
                    raise AssessmentQuestionNotFoundError()
                await cur.execute(
                    """
                    insert into app.assessment_answer_keys (question_id, correct)
                    values (%s::uuid, %s)
                    on conflict (question_id) do update set correct = excluded.correct
                    """,
                    (str(row["id"]), Jsonb(correct)),
                )
        except PsycopgError as exc:
            mapped = _map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        await _invalidate_draft_approval(assessment_id=str(candidate["assessment_id"]), conn=active_conn)
        return _assert_no_key([dict(row)])[0]

    return await _run_question_write(conn, _execute)


async def upsert_draft_questions(
    *, version_id: str, questions: list[dict[str, Any]], conn: Any | None = None,
    locked_assessment: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Validate the full manual batch before writing; roll back every item together."""
    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.transaction():
            _validate_bulk_question_ids(questions)
            assessment, _ = await lock_draft_authoring(
                version_id=version_id, conn=active_conn, locked_assessment=locked_assessment)
            pending = []
            for question in questions:
                if await _creation_replay(version_id=version_id, question=question, conn=active_conn) is not None:
                    continue
                pending.append(question)
                _validate_pair(
                    scope=str(assessment["scope"]),
                    authority="teacher",
                    question=question,
                    correct=question.get("correct"),
                )
                if question.get("authored_by_authority") != "teacher":
                    raise AssessmentQuestionInvalidError()
                await validate_teacher_question_source(
                    assessment=assessment, source_block_ref=question.get("source_block_ref"), conn=active_conn
                )
            from ..services import assessment_diploma_comparison_service as comparison

            await comparison.validate_bank(assessment=assessment, questions=pending, conn=active_conn)
            return [
                await upsert_draft_question(
                    version_id=version_id, **question, conn=active_conn, locked_assessment=assessment
                )
                for question in questions
            ]

    return await _run_question_write(conn, _execute)


async def approve_question(
    *, question_id: str, approved_by: str, conn: Any | None = None
) -> dict[str, Any]:
    query = f"""
        update app.assessment_questions
           set approved_by = %s::uuid,
               approved_at = now()
         where id = %s::uuid
        returning
            {_QUESTION_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        question = await get_question(question_id=question_id, conn=active_conn)
        if question is None:
            raise AssessmentQuestionNotFoundError()
        assessment, candidate = await lock_draft_authoring(version_id=str(question["version_id"]), conn=active_conn)
        question = await get_question(question_id=question_id, conn=active_conn)
        if question is None:
            raise AssessmentQuestionNotFoundError()
        keys = await get_answer_keys(question_ids=[question_id], conn=active_conn)
        await _validate_teacher_bank(assessment=assessment, questions=[question], keys=keys, conn=active_conn)
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (approved_by, question_id))
                row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            raise AssessmentQuestionNotFoundError()
        await _invalidate_draft_approval(assessment_id=str(candidate["assessment_id"]), conn=active_conn)
        return _assert_no_key([dict(row)])[0]

    return await _run(conn, _execute)


async def delete_draft_question(
    *, question_id: str, conn: Any | None = None
) -> None:
    """Strikes a draft question and its key. Refused by the database once published."""

    async def _execute(active_conn: Any) -> None:
        question = await get_question(question_id=question_id, conn=active_conn)
        if question is None:
            raise AssessmentQuestionNotFoundError()
        _, candidate = await lock_draft_authoring(version_id=str(question["version_id"]), conn=active_conn)
        try:
            async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.assessment_answer_keys where question_id = %s::uuid",
                    (question_id,),
                )
                await cur.execute(
                    "delete from app.assessment_questions where id = %s::uuid",
                    (question_id,),
                )
                if cur.rowcount == 0:
                    raise AssessmentQuestionNotFoundError()
        except PsycopgError as exc:
            mapped = _map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        await _invalidate_draft_approval(assessment_id=str(candidate["assessment_id"]), conn=active_conn)

    return await _run(conn, _execute)


async def get_answer_keys(
    *, question_ids: list[str], conn: Any | None = None
) -> dict[str, list[Any]]:
    """The answer keys. Backend-only: the grading service and the teacher's own draft view (ACS01 §2).

    Returns ``{question_id: correct}``. Never combine the result with question rows in
    anything that leaves the backend (ASMT01 Law 9).
    """
    if not question_ids:
        return {}
    query = """
        select question_id, correct
          from app.assessment_answer_keys
         where question_id = any(%s::uuid[])
    """

    async def _execute(active_conn: Any) -> dict[str, list[Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (question_ids,))
            rows = await cur.fetchall()
        return {str(row["question_id"]): row["correct"] for row in rows}

    return await _run(conn, _execute)


# ----------------------------------------------------------------- lesson sets


async def compute_lesson_set(
    *, assessment: dict[str, Any], conn: Any | None = None
) -> list[str]:
    """The unretired lessons a version would pin at publication (ASMT01 section 3, Law 8).

    lesson placement: that lesson. course placement: the course's unretired lessons.
    family placement: the unretired lessons of the family's public premium courses, in
    family order; the intro course (required_enrollment_source = intro) and a hidden
    course are excluded (ASMT01 §3 *Lesson set* as amended by ACA02 §4.3).
    """
    scope = str(assessment["scope"])
    if scope == "lesson":
        lesson_id = assessment.get("lesson_id")
        if not lesson_id:
            return []
        query = "select id from app.lessons where id=%s::uuid and retired=false"
        params: tuple[Any, ...] = (str(lesson_id),)
    elif scope == "course":
        query = """
            select l.id
              from app.lessons as l
             where l.course_id = %s::uuid
               and l.retired = false
             order by l.position asc, l.id asc
        """
        params = (str(assessment["course_id"]),)
    else:
        query = """
            select l.id
              from app.courses as c
              join app.lessons as l
                on l.course_id = c.id
             where c.course_group_id = %s::uuid
               and c.visibility = 'public'::app.course_visibility
               and c.required_enrollment_source = 'purchase'::app.course_enrollment_source
               and l.retired = false
             order by c.group_position asc, l.position asc, l.id asc
        """
        params = (str(assessment["course_family_id"]),)

    async def _execute(active_conn: Any) -> list[str]:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [str(row[0]) for row in rows]

    return await _run(conn, _execute)


async def list_empty_lessons(
    *, lesson_ids: list[str], conn: Any | None = None
) -> list[str]:
    if not lesson_ids:
        return []
    query = """
        select l.id
          from app.lessons as l
          left join app.lesson_contents as lc
            on lc.lesson_id = l.id
         where l.id = any(%s::uuid[])
           and (
                lc.lesson_id is null
                or case when jsonb_typeof(lc.content_document -> 'blocks') = 'array'
                     then jsonb_array_length(lc.content_document -> 'blocks') = 0 else true end
           )
         order by l.position asc, l.id asc
    """

    async def _execute(active_conn: Any) -> list[str]:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_ids,))
            rows = await cur.fetchall()
        return [str(row[0]) for row in rows]

    return await _run(conn, _execute)


# ------------------------------------------------------------------ publication


async def lesson_material_refusal(
    *, questions: list[dict[str, Any]], lesson_ids: list[str], conn: Any,
) -> str | None:
    """Law 12 covers the complete placement if any question uses a lesson source."""
    if all(question.get("source_block_ref") == {} for question in questions):
        return None
    if not lesson_ids:
        return PUBLICATION_REFUSAL_EMPTY_LESSON_SET
    if await list_empty_lessons(lesson_ids=lesson_ids, conn=conn):
        return PUBLICATION_REFUSAL_EMPTY_LESSON
    return None


def _question_bank_hash(
    questions: list[dict[str, Any]], keys: dict[str, list[Any]],
    *, source_evidence: list[dict[str, Any]] | None = None,
) -> str:
    """A digest of the bank as published: questions, in position order, with their keys."""
    payload = [
        {
            "position": int(q["position"]),
            "kind": str(q["kind"]),
            "prompt": q["prompt"],
            "options": q["options"],
            "explanation": q["explanation"],
            "source_block_ref": q["source_block_ref"],
            "authored_by_authority": str(q["authored_by_authority"]),
            "correct": keys.get(str(q["id"])),
        }
        for q in sorted(questions, key=lambda item: int(item["position"]))
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    bank_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    if source_evidence is None:
        return bank_hash
    bound = {"format": "assessment-bank-sources-v1", "bank_hash": bank_hash, "sources": source_evidence}
    return hashlib.sha256(
        json.dumps(bound, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


async def draft_question_bank_hash(
    *, assessment: dict[str, Any], questions: list[dict[str, Any]],
    keys: dict[str, list[Any]], conn: Any,
) -> str:
    """Bind new reviews to source content; never rewrite a published digest."""
    lesson_ids = await compute_lesson_set(assessment=assessment, conn=conn)
    lessons = await list_operator_source_lessons(lesson_ids=lesson_ids, conn=conn)
    evidence = []
    for lesson in lessons:
        source = {name: lesson.get(name) for name in ("content_document", "content_markdown")}
        content_hash = hashlib.sha256(json.dumps(source, ensure_ascii=False, sort_keys=True,
                                                 separators=(",", ":")).encode("utf-8")).hexdigest()
        evidence.append({"lesson_id": str(lesson["id"]), "course_id": str(lesson["course_id"]),
                         "title": lesson["lesson_title"], "position": int(lesson["position"]),
                         "content_hash": content_hash})
    return _question_bank_hash(questions, keys, source_evidence=evidence)


async def publication_refusals(
    *, assessment_id: str, conn: Any | None = None, lock_definition: bool = False,
    duplicate_question_ids: list[str] | None = None,
) -> list[str]:
    """The reason codes that would block publication now (ACS01 section 2, ACA01 section 4.1).

    Facts only; the service decides how to present them. Empty means publishable.
    """

    async def _execute(active_conn: Any) -> list[str]:
        assessment = await get_assessment(assessment_id=assessment_id, conn=active_conn)
        if assessment is None:
            raise AssessmentNotFoundError()
        draft = await get_draft_version(assessment_id=assessment_id, conn=active_conn)
        if draft is None:
            return [PUBLICATION_REFUSAL_NO_DRAFT]
        reasons: list[str] = []
        scope = str(assessment["scope"])
        if scope == "family":
            from ..services import diploma_requirements

            try:
                await diploma_requirements.require_published_requirements(
                    active_conn, str(assessment["course_family_id"])
                )
            except diploma_requirements.DiplomaRequirementsError:
                reasons.append("requirements_not_published")
        if scope == "family" and not (await family_eligibility(
            course_family_id=str(assessment["course_family_id"]), conn=active_conn,
        ))["eligible"]:
            reasons.append(PUBLICATION_REFUSAL_FAMILY_NOT_ELIGIBLE)
        draw = int(assessment["served_question_count"])
        questions = await list_version_questions(version_id=str(draft["id"]), conn=active_conn)
        review_keys = await get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        from ..services import assessment_diploma_comparison_service as comparison
        try:
            await _validate_teacher_bank(assessment=assessment, questions=questions, keys=review_keys, conn=active_conn)
        except AssessmentQuestionInvalidError:
            reasons.append(PUBLICATION_REFUSAL_QUESTION_INVALID)
        except comparison.DiplomaDuplicateSubtestError as exc:
            reasons.append(exc.code)
            if duplicate_question_ids is not None:
                duplicate_question_ids.extend(exc.question_ids)
        teacher_questions = [
            q for q in questions if str(q["authored_by_authority"]) == "teacher"
        ]
        ratio = BANK_RATIO_DIPLOMA if scope == "family" else BANK_RATIO_SUBTEST
        if len(teacher_questions) < ratio * draw:
            reasons.append(PUBLICATION_REFUSAL_BANK_TOO_SMALL)
        if any(q["approved_at"] is None for q in questions):
            reasons.append(PUBLICATION_REFUSAL_UNAPPROVED)
        if any(not isinstance(q["source_block_ref"], dict) for q in questions):
            reasons.append(PUBLICATION_REFUSAL_NO_SOURCE)
        if scope == "family" and any(str(q["kind"]) == "boolean" for q in questions):
            reasons.append(PUBLICATION_REFUSAL_BOOLEAN_IN_DIPLOMA)
        lesson_ids = await compute_lesson_set(assessment=assessment, conn=active_conn)
        material = await lesson_material_refusal(questions=questions, lesson_ids=lesson_ids, conn=active_conn)
        if material:
            reasons.append(material)
        if scope == "family":
            from ..services import assessment_readiness_service, credential_conduct_service

            # ACA03: publishing a diploma does not require sub-test placements.
            # Active published sub-tests are learner duties, projected at start.
            allocation = await family_bank_allocation(
                assessment=assessment, version=draft, questions=questions,
                lesson_ids=lesson_ids, conn=active_conn,
            )
            if any(share["approved"] < share["quota"] for share in allocation["shares"]):
                reasons.append(PUBLICATION_REFUSAL_FAMILY_SHARE_INCOMPLETE)
            if allocation["invalid_sources"]:
                reasons.append(PUBLICATION_REFUSAL_FAMILY_SHARE_INVALID_SOURCE)
            if (not draft["operator_approved_by"] or not draft["operator_approved_at"]
                    or draft.get("question_bank_hash") != await draft_question_bank_hash(
                        assessment=assessment, questions=questions, keys=review_keys, conn=active_conn)
                    or [str(value) for value in draft.get("lesson_ids", [])] != lesson_ids):
                reasons.append(PUBLICATION_REFUSAL_OPERATOR_APPROVAL)
            definition = await credentials_repo.get_definition(
                course_family_id=str(assessment["course_family_id"]),
                conn=active_conn,
                for_update=lock_definition,
            )
            # First publication supplies an activation prerequisite; requiring
            # active here would make the first publication impossible (DCSA01 C2).
            for reason in assessment_readiness_service.definition_refusals(
                definition, assessment_id=assessment_id, require_active=False
            ):
                reasons.append(
                    PUBLICATION_REFUSAL_QA_CONFIRMATION
                    if reason == "quality_assurance_missing"
                    else reason
                )
            aveli_questions = await list_published_aveli_conduct_questions(conn=active_conn)
            if not aveli_questions:
                reasons.append(PUBLICATION_REFUSAL_AVELI_PART_MISSING)
            else:
                aveli_keys = await get_aveli_answer_keys(
                    question_ids=[str(q["id"]) for q in aveli_questions], conn=active_conn
                )
                try:
                    validate_bank(
                        scope="family", bank_authority="aveli", questions=aveli_questions, answer_keys=aveli_keys
                    )
                except AssessmentQuestionValidationError:
                    if PUBLICATION_REFUSAL_QUESTION_INVALID not in reasons:
                        reasons.append(PUBLICATION_REFUSAL_QUESTION_INVALID)
            if credential_conduct_service.current_approved_version() is None:
                reasons.append(PUBLICATION_REFUSAL_CONDUCT_UNAVAILABLE)
        return reasons

    return await _run(conn, _execute)


async def publish_version(
    *, assessment_id: str, published_by: str, conn: Any | None = None,
    review_submission_id: str | None = None,
) -> dict[str, Any]:
    """Publishes the draft: freezes the lesson set and the bank hash in one transaction.

    Refuses with :class:`AssessmentPublicationRefusedError` when any reason stands. From
    the returned moment on the version is immutable (ASMT01 Law 8).
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        initial = await get_assessment(assessment_id=assessment_id, conn=active_conn)
        if initial is None:
            raise AssessmentNotFoundError()
        if initial["scope"] == "family" and not await reserve_diploma_requirement_context(
            course_family_id=str(initial["course_family_id"]),
            subject_ids=[published_by], conn=active_conn,
        ):
            raise AssessmentPublicationRefusedError(["review_changed"])
        await reserve_assessment_references(
            course_family_id=str(initial["course_family_id"]), subject_ids=[published_by], conn=active_conn,
        )
        source_assessment, locked_ids = await _lock_publication_sources(
            assessment_id=assessment_id, conn=active_conn
        )
        assessment = await lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        if (_placement_identity(assessment) != _placement_identity(source_assessment)
                or not set(await compute_lesson_set(assessment=assessment, conn=active_conn)).issubset(locked_ids)):
            raise AssessmentPublicationRefusedError(["review_changed"])
        candidate = await get_draft_version(assessment_id=assessment_id, conn=active_conn)
        if candidate is not None:
            await _lock_version_owner(version_id=str(candidate["id"]), conn=active_conn)
            if str(assessment["scope"]) == "family":
                from . import assessment_reviews

                review = await assessment_reviews.head(version_id=str(candidate["id"]), conn=active_conn)
                if (
                    review is None
                    or review["state"] != "published"
                    or str(review["submission_id"]) != review_submission_id
                ):
                    raise AssessmentPublicationRefusedError(["review_request_missing"])
        if candidate is not None:
            from ..services import assessment_diploma_comparison_service as comparison
            await comparison.validate_bank(assessment=assessment, questions=await list_version_questions(
                version_id=str(candidate["id"]), conn=active_conn), conn=active_conn)
        reasons = await publication_refusals(
            assessment_id=assessment_id, conn=active_conn, lock_definition=True
        )
        if reasons:
            raise AssessmentPublicationRefusedError(reasons)
        assessment = await get_assessment(assessment_id=assessment_id, conn=active_conn)
        draft = await get_draft_version(assessment_id=assessment_id, conn=active_conn)
        assert assessment is not None and draft is not None
        questions = await list_version_questions(version_id=str(draft["id"]), conn=active_conn)
        keys = await get_answer_keys(
            question_ids=[str(q["id"]) for q in questions], conn=active_conn
        )
        lesson_ids = await compute_lesson_set(assessment=assessment, conn=active_conn)
        if not set(lesson_ids).issubset(locked_ids):
            raise AssessmentPublicationRefusedError(["review_changed"])
        bank_hash = await draft_question_bank_hash(
            assessment=assessment, questions=questions, keys=keys, conn=active_conn
        )
        if str(assessment["scope"]) == "family" and (
            draft.get("question_bank_hash") != bank_hash
            or [str(value) for value in draft.get("lesson_ids", [])] != lesson_ids
        ):
            raise AssessmentPublicationRefusedError([PUBLICATION_REFUSAL_OPERATOR_APPROVAL])
        published_bank_hash = _question_bank_hash(questions, keys)
        try:
            async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.assessment_versions
                       set published_at = now(),
                           published_by = %s::uuid,
                           question_bank_hash = %s,
                           lesson_ids = %s::uuid[]
                     where id = %s::uuid
                       and published_at is null
                    """,
                    (published_by, published_bank_hash, lesson_ids, str(draft["id"])),
                )
                if cur.rowcount != 1:
                    raise AssessmentVersionFrozenError()
                await cur.execute(
                    """
                    update app.assessments
                       set status = 'published'::app.assessment_status,
                           updated_at = now()
                     where id = %s::uuid
                    """,
                    (assessment_id,),
                )
        except PsycopgError as exc:
            mapped = _map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if str(assessment["scope"]) == "family":
            await credentials_repo.recompute_definition_readiness(
                course_family_id=str(assessment["course_family_id"]), conn=active_conn
            )
        version = await get_version(version_id=str(draft["id"]), conn=active_conn)
        assert version is not None
        if str(assessment["scope"]) != "family":
            from . import assessment_reviews

            await assessment_reviews.invalidate_changed(
                family_ids=[str(assessment["course_family_id"])],
                source_ref="assessment_publication:" + assessment_id,
                conn=active_conn,
            )
        return version

    return await _run(conn, _execute)


# ------------------------------------------------------------------ retirement


async def retirement_family_ids(*, lesson_id: str, conn: Any) -> list[str]:
    """All source and preserved assessment families affected by retirement."""
    async with conn.cursor() as cur:
        await cur.execute(
            """select distinct family_id from (
                 select c.course_group_id as family_id from app.lessons l
                 join app.courses c on c.id=l.course_id where l.id=%s::uuid
                 union select a.course_family_id from app.assessment_versions v
                 join app.assessments a on a.id=v.assessment_id
                 where v.published_at is not null and %s::uuid=any(v.lesson_ids)
                 union select course_family_id from app.assessments where lesson_id=%s::uuid
               ) families where family_id is not null order by family_id""",
            (lesson_id, lesson_id, lesson_id),
        )
        return [str(row[0]) for row in await cur.fetchall()]


async def reserve_retirement_references(
    *, lesson_id: str, subject_ids: list[str], conn: Any,
) -> list[str]:
    """Reserve actor/core references before lesson and family/assessment locks."""
    from . import assessment_reviews
    families = await retirement_family_ids(lesson_id=lesson_id, conn=conn)
    await assessment_reviews.reserve_source_change(family_ids=families, subject_ids=subject_ids, conn=conn)
    async with conn.cursor() as cur:
        active = await course_achievements.lock_protocol(conn=conn)
        if subject_ids:
            await cur.execute(
                "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) "
                "order by user_id " + ("for update" if active else "for key share"), (sorted(set(subject_ids)),),
            )
            await cur.fetchall()
    async with conn.cursor() as cur:
        await cur.execute(
            "select id from app.course_families where id=any(%s::uuid[]) order by id for key share",
            (families,),
        )
        await cur.fetchall()
    if active:
        from .courses import _prepare_course_family_mutation

        await _prepare_course_family_mutation(conn, families, subject_ids=subject_ids)
    return families


async def retire_versions_for_lesson(
    *, lesson_id: str, conn: Any | None = None, locked_family_ids: list[str] | None = None,
) -> dict[str, list[str]]:

    async def _execute(active_conn: Any) -> dict[str, list[str]]:
        from psycopg.errors import SerializationFailure
        from . import assessment_attempts as attempts_repo
        from .courses import _acquire_course_family_locks, _lock_assessment_family_protocols

        family_ids = locked_family_ids
        if family_ids is None:
            family_ids = await reserve_retirement_references(
                lesson_id=lesson_id, subject_ids=[], conn=active_conn,
            )
            async with active_conn.cursor() as cur:
                await cur.execute("select id from app.lessons where id=%s::uuid for update", (lesson_id,))
            await _acquire_course_family_locks(active_conn, family_ids)
            await _lock_assessment_family_protocols(active_conn, family_ids)
        if await retirement_family_ids(lesson_id=lesson_id, conn=active_conn) != sorted(set(family_ids)):
            raise SerializationFailure("retirement families changed; retry transaction")
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select set_config('app.assessment_protocol','1',true)")
            # Owners precede every version and attempt row. Start, submit and
            # cancel take these same family/assessment locks.
            await cur.execute(
                """select a.id from app.assessments a
                    where a.lesson_id=%s::uuid or exists(
                        select 1 from app.assessment_versions v where v.assessment_id=a.id
                          and v.published_at is not null and %s::uuid=any(v.lesson_ids))
                    order by a.id for update""", (lesson_id, lesson_id),
            )
            await cur.fetchall()
            await cur.execute(
                """select x.id,x.version_id from app.assessment_attempts x
                    join app.assessment_diploma_attempt_states s on s.attempt_id=x.id
                    join app.assessment_versions v on v.id=x.version_id
                    join app.assessments a on a.id=v.assessment_id
                    where a.scope='family' and v.published_at is not null
                      and %s::uuid=any(v.lesson_ids) and x.submitted_at is null
                      and not exists(select 1 from app.assessment_attempt_closures c where c.attempt_id=x.id)
                    order by x.id for update of x""", (lesson_id,),
            )
            closing_attempts = [(str(row[0]), str(row[1])) for row in await cur.fetchall()]
            await cur.execute(
                """
                insert into app.assessment_version_retirements (version_id, retired_lesson_id)
                select v.id, %s::uuid
                  from app.assessment_versions as v
                  left join app.assessment_version_retirements as r
                    on r.version_id = v.id
                 where v.published_at is not null
                   and r.id is null
                   and %s::uuid = any(v.lesson_ids)
                returning version_id
                """,
                (lesson_id, lesson_id),
            )
            retired_versions = [str(row[0]) for row in await cur.fetchall()]
            for attempt_id, version_id in closing_attempts:
                await attempts_repo.create_closure(
                    attempt_id=attempt_id, reason="version_retired",
                    retirement_version_id=version_id, conn=active_conn,
                )
            await cur.execute(
                """
                update app.assessments
                   set status = 'retired'::app.assessment_status,
                       updated_at = now()
                 where scope = 'lesson'::app.assessment_scope
                   and lesson_id = %s::uuid
                   and status <> 'retired'::app.assessment_status
                returning id
                """,
                (lesson_id,),
            )
            retired_placements = [str(row[0]) for row in await cur.fetchall()]
        from . import assessment_reviews
        from ..services import assessment_teacher_notice_service

        await assessment_reviews.invalidate_changed(
            family_ids=family_ids, source_ref="lesson_retired:" + lesson_id, conn=active_conn
        )
        await assessment_teacher_notice_service.record_retirement_notices(
            conn=active_conn, lesson_id=lesson_id, version_ids=retired_versions
        )
        return {
            "retired_version_ids": retired_versions,
            "retired_assessment_ids": retired_placements,
        }

    return await _run(conn, _execute)


# ------------------------------------------------------------- Aveli's part


async def list_published_aveli_conduct_questions(
    *, conn: Any | None = None
) -> list[dict[str, Any]]:
    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        head = await latest_published_aveli_bank_version(conn=active_conn)
        if head is None or not head["seal_valid"]:
            return []
        return await get_aveli_questions_by_ids(
            question_ids=[str(value) for value in head["question_ids"]], conn=active_conn,
        )
    return await _run(conn, _execute)


async def get_aveli_bank_version(*, version: int, conn: Any | None = None) -> dict[str, Any] | None:
    """Private head and a canonical content/membership check in one snapshot."""
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""
                select h.*, coalesce(h.status='published'
                    and h.question_ids=(select array_agg(q.id order by q.position,q.id)
                        from app.aveli_conduct_questions q where q.version=h.version)
                    and h.bank_hash=app.aveli_bank_hash_v1(h.version)
                    and not exists(select 1 from app.aveli_conduct_questions q
                        where q.version=h.version and (q.status<>'published'
                            or q.approved_by is null or q.approved_at is null)), false) as seal_valid
                  from app.aveli_conduct_bank_versions h where h.version=%s
            """, (int(version),))
            row = await cur.fetchone()
        return dict(row) if row else None
    return await _run(conn, _execute)


async def latest_published_aveli_bank_version(*, conn: Any | None = None) -> dict[str, Any] | None:
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor() as cur:
            await cur.execute("select max(version) from app.aveli_conduct_bank_versions where status='published'")
            version = (await cur.fetchone())[0]
        return None if version is None else await get_aveli_bank_version(version=version, conn=active_conn)
    return await _run(conn, _execute)


async def get_aveli_answer_keys(
    *, question_ids: list[str], conn: Any | None = None
) -> dict[str, list[Any]]:
    """Keys for Aveli's questions. Backend-only, grading service only (ASMT01 Law 9)."""
    if not question_ids:
        return {}
    query = """
        select question_id, correct
          from app.aveli_conduct_answer_keys
         where question_id = any(%s::uuid[])
    """

    async def _execute(active_conn: Any) -> dict[str, list[Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (question_ids,))
            rows = await cur.fetchall()
        return {str(row["question_id"]): row["correct"] for row in rows}

    return await _run(conn, _execute)


async def get_aveli_questions_by_ids(
    *, question_ids: list[str], conn: Any | None = None,
) -> list[dict[str, Any]]:
    """Private served-question lookup; absent identities remain visibly absent."""
    if not question_ids:
        return []

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"select {_AVELI_QUESTION_COLUMNS} from app.aveli_conduct_questions where id=any(%s::uuid[])",
                (question_ids,),
            )
            by_id = {str(row["id"]): dict(row) for row in await cur.fetchall()}
        return _assert_no_key([by_id[question_id] for question_id in question_ids if question_id in by_id])
    return await _run(conn, _execute)


# ------------------------------------------------------- reads for the gate


async def list_family_premium_courses(
    *, course_family_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """The family's steps in family order: its public premium courses (ASMT01 §3 *Step*, ACA02 §3).

    The intro course is excluded by its marking, never by its position (ASMT01 Law 11 as
    amended by ACA02 §4.4); a hidden course is not a step (ACA02 §4.1).
    """
    query = """
        select c.id, c.title, c.group_position
          from app.courses as c
         where c.course_group_id = %s::uuid
           and c.visibility = 'public'::app.course_visibility
           and c.required_enrollment_source = 'purchase'::app.course_enrollment_source
         order by c.group_position asc, c.id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def family_eligibility(*, course_family_id: str, conn: Any | None = None) -> dict[str, Any]:
    """Current public purchase steps and the shared two-step predicate.

    Reads do not reserve locks. A mutation must hold the family/source locks
    before using this result and keep them through commit.
    """
    courses = await list_family_premium_courses(course_family_id=course_family_id, conn=conn)
    return {"eligible": len(courses) >= 2, "courses": courses}


async def list_lessons_by_ids(
    *, lesson_ids: list[str], conn: Any | None = None
) -> list[dict[str, Any]]:
    """Lesson identity, course, position and retirement for a version's lesson set."""
    if not lesson_ids:
        return []
    query = """
        select l.id, l.course_id, l.lesson_title, l.position, l.retired
          from app.lessons as l
         where l.id = any(%s::uuid[])
         order by l.course_id asc, l.position asc, l.id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_ids,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def list_steps_without_published_subtest(
    *, course_family_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """Legacy diagnostic inventory for old `subtest_missing` response composition.

    ACA03 removes this inventory from publication requirements. It still reports
    steps without a servable course sub-test in family order; a lesson placement
    is not a course sub-test, and a closed version is not servable.
    """
    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        missing: list[dict[str, Any]] = []
        for course in await list_family_premium_courses(course_family_id=course_family_id, conn=active_conn):
            placements = await list_course_assessments(course_id=str(course["id"]), conn=active_conn)
            has_current = False
            for placement in placements:
                if placement["scope"] != "course" or placement["status"] != "published":
                    continue
                current, _ = await published_version_for_binding(assessment_id=str(placement["id"]), conn=active_conn)
                if current is not None:
                    has_current = True
                    break
            if not has_current:
                missing.append({"id": course["id"], "title": course["title"]})
        return missing

    return await _run(conn, _execute)


async def operator_approval_state(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any] | None:

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        assessment = await get_assessment(assessment_id=assessment_id, conn=active_conn)
        if assessment is None:
            raise AssessmentNotFoundError()
        draft = await get_draft_version(assessment_id=assessment_id, conn=active_conn)
        if draft is None:
            return None
        recorded_hash = draft.get("question_bank_hash")
        recorded_lessons = [str(value) for value in draft.get("lesson_ids") or []]
        if recorded_hash is None and not recorded_lessons:
            return {"state": OPERATOR_APPROVAL_MISSING, "reason": None}
        questions = await list_version_questions(version_id=str(draft["id"]), conn=active_conn)
        keys = await get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        current_hash = await draft_question_bank_hash(
            assessment=assessment, questions=questions, keys=keys, conn=active_conn
        )
        current_lessons = await compute_lesson_set(assessment=assessment, conn=active_conn)
        standing = bool(draft.get("operator_approved_by") and draft.get("operator_approved_at"))
        if standing and recorded_hash == current_hash and recorded_lessons == current_lessons:
            return {"state": OPERATOR_APPROVAL_APPROVED, "reason": None}
        if recorded_lessons != current_lessons:
            reason = APPROVAL_LOST_LESSONS_CHANGED
        elif recorded_hash != current_hash:
            reason = APPROVAL_LOST_QUESTIONS_CHANGED
        else:
            reason = APPROVAL_LOST_SETTINGS_CHANGED
        return {"state": OPERATOR_APPROVAL_INVALIDATED, "reason": reason}

    return await _run(conn, _execute)


async def list_draft_questions_for_course(
    *, version_id: str, course_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """Read the course's sourced questions and the shared independent manual pool.

    Independent questions have no invented course/material membership. They are
    visible from every step's bank; each remains one version question. No key is
    returned by this reader.
    """
    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        questions = await list_version_questions(version_id=version_id, conn=active_conn)
        source_ids = sorted({source_id for question in questions
                             if (source_id := canonical_source_lesson_id(question.get("source_block_ref")))})
        source_lessons = await list_lessons_by_ids(lesson_ids=source_ids, conn=active_conn)
        in_course = {str(lesson["id"]) for lesson in source_lessons if str(lesson["course_id"]) == course_id}
        return [question for question in questions
                if question.get("source_block_ref") == {}
                or canonical_source_lesson_id(question.get("source_block_ref")) in in_course]

    return await _run(conn, _execute)


# ------------------------------------------------- family facts (ACA02 §3)


async def latest_published_version(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The latest version ever published, retired or not: the pinned world a copy or the
    last-course rule reads (ASMT01 Law 8; ACA02 §3 *Last course*, Law 15 as amended)."""
    query = f"""
        select
            {_VERSION_COLUMNS}
        from app.assessment_versions as v
        left join app.assessment_version_retirements as r
          on r.version_id = v.id
        where v.assessment_id = %s::uuid
          and v.published_at is not null
        order by v.version desc
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def _published_family_steps(
    *, version: dict[str, Any], lessons: list[dict[str, Any]] | None = None, conn: Any,
) -> list[dict[str, Any]]:
    """Use the immutable review's course set, including steps without lessons.

    Older publications without review evidence retain their original pinned
    lesson basis. Today's public course set never defines a publication.
    """
    from . import assessment_reviews

    review = await assessment_reviews.head(version_id=str(version["id"]), conn=conn)
    if review is not None and review["state"] == "published":
        if str(review["original_version_id"]) != str(version["id"]):
            raise AssessmentQuestionInvalidError()
        return [
            {"id": str(course["id"]), "title": course["title"], "group_position": course["position"]}
            for course in review["snapshot"]["courses"]
        ]
    basis = [str(value) for value in version.get("lesson_ids") or []]
    if lessons is None:
        lessons = await list_lessons_by_ids(lesson_ids=basis, conn=conn)
    course_for_lesson = {str(lesson["id"]): str(lesson["course_id"]) for lesson in lessons}
    course_ids = list(dict.fromkeys(
        course_for_lesson[lesson_id] for lesson_id in basis if lesson_id in course_for_lesson
    ))
    if not course_ids:
        return []
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select id, title, group_position from app.courses "
            "where id = any(%s::uuid[]) order by array_position(%s::uuid[], id)",
            (course_ids, course_ids),
        )
        return [dict(row) for row in await cur.fetchall()]


async def resolve_family_last_course(
    *, course_family_id: str, steps: list[dict[str, Any]] | None = None, conn: Any | None = None
) -> dict[str, Any] | None:
    """The step whose page carries the diploma row and whose window administers the test.

    Live: the step with the highest ``group_position``. A published diploma uses
    its immutable review's course order (legacy publications use pinned lessons),
    so adding a step later never moves the row before a new version includes it.
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        family_test = await get_family_assessment(course_family_id=course_family_id, conn=active_conn)
        if family_test is not None:
            pinned = await latest_published_version(assessment_id=str(family_test["id"]), conn=active_conn)
            if pinned is not None:
                pinned_steps = await _published_family_steps(version=pinned, conn=active_conn)
                if pinned_steps:
                    return pinned_steps[-1]
        family_steps = steps if steps is not None else await list_family_premium_courses(
            course_family_id=course_family_id, conn=active_conn
        )
        return family_steps[-1] if family_steps else None

    return await _run(conn, _execute)


def diploma_share_quota(*, draw: int, step_index: int, step_count: int) -> int:
    """One step's share of the diploma test's minimum bank: three times the draw divided by
    the number of steps, the remainder falling on the last step (ASMT01 Law 19a)."""
    if step_count < 1 or step_index < 1 or step_index > step_count:
        return 0
    base, remainder = divmod(BANK_RATIO_DIPLOMA * int(draw), step_count)
    return base + (remainder if step_index == step_count else 0)


async def family_bank_allocation(
    *, assessment: dict[str, Any], version: dict[str, Any] | None = None,
    questions: list[dict[str, Any]] | None = None, lesson_ids: list[str] | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    async def _execute(active_conn: Any) -> dict[str, Any]:
        selected = version
        if selected is None:
            selected = await get_draft_version(assessment_id=str(assessment["id"]), conn=active_conn)
            if selected is None:
                selected = await latest_published_version(assessment_id=str(assessment["id"]), conn=active_conn)
        published = selected is not None and selected.get("published_at") is not None
        basis = ([str(value) for value in selected.get("lesson_ids") or []] if published
                 else lesson_ids if lesson_ids is not None
                 else await compute_lesson_set(assessment=assessment, conn=active_conn))
        lessons = await list_lessons_by_ids(lesson_ids=basis, conn=active_conn)
        if published:
            steps = await _published_family_steps(version=selected, lessons=lessons, conn=active_conn)
        else:
            steps = await list_family_premium_courses(
                course_family_id=str(assessment["course_family_id"]), conn=active_conn
            )
        shares = [{
            "course_id": str(step["id"]), "course_title": step["title"], "step_index": index,
            "quota": diploma_share_quota(draw=int(assessment["served_question_count"]),
                                          step_index=index, step_count=len(steps)),
            "drafted": 0, "approved": 0,
        } for index, step in enumerate(steps, start=1)]
        by_course = {share["course_id"]: share for share in shares}
        source_courses = {str(lesson["id"]): str(lesson["course_id"]) for lesson in lessons
                          if str(lesson["course_id"]) in by_course}
        bank = questions if questions is not None else (
            await list_version_questions(version_id=str(selected["id"]), conn=active_conn) if selected else []
        )
        invalid = []
        manual_drafted = manual_approved = 0
        for question in bank:
            if str(question.get("authored_by_authority")) != "teacher":
                continue
            if question.get("source_block_ref") == {}:
                manual_drafted += 1
                manual_approved += int(question.get("approved_at") is not None)
                continue
            source_id = canonical_source_lesson_id(question.get("source_block_ref"))
            course_id = source_courses.get(source_id)
            if course_id is None:
                invalid.append({"question_id": str(question["id"]), "position": int(question["position"]),
                                "source_lesson_id": source_id})
                continue
            share = by_course[course_id]
            share["drafted"] += 1
            share["approved"] += int(question.get("approved_at") is not None)
        # The free manual pool fills deficits in step order without asserting a
        # lesson/course source. Draft and approval coverage use separate pools:
        # unapproved manual questions can never satisfy approval readiness.
        remaining_drafted, remaining_approved = manual_drafted, manual_approved
        for share in shares:
            manual_draft_share = min(remaining_drafted, max(0, share["quota"] - share["drafted"]))
            manual_approved_share = min(remaining_approved, max(0, share["quota"] - share["approved"]))
            if manual_drafted:
                share["manual_drafted"] = manual_draft_share
                share["manual_approved"] = manual_approved_share
            share["drafted"] += manual_draft_share
            share["approved"] += manual_approved_share
            remaining_drafted -= manual_draft_share
            remaining_approved -= manual_approved_share
            share["need"] = max(0, share["quota"] - share["drafted"])
            share["missing"] = max(0, share["quota"] - share["approved"])
        result = {"shares": shares, "invalid_sources": invalid, "published": published}
        if manual_drafted:
            result["manual_pool"] = {"drafted": manual_drafted, "approved": manual_approved}
        return result

    return await _run(conn, _execute)


async def count_family_share(
    *, family_assessment_id: str, course_id: str, conn: Any | None = None
) -> dict[str, Any]:
    """ACA03: counts and quota from the same candidate or published basis."""

    async def _execute(active_conn: Any) -> dict[str, Any]:
        assessment = await get_assessment(assessment_id=family_assessment_id, conn=active_conn)
        if assessment is None:
            raise AssessmentNotFoundError()
        allocation = await family_bank_allocation(assessment=assessment, conn=active_conn)
        share = next((item for item in allocation["shares"] if item["course_id"] == course_id), {})
        return {key: int(share.get(key, 0)) for key in ("quota", "drafted", "approved", "need")} | {
            "published": allocation["published"]}

    return await _run(conn, _execute)


async def family_facts(*, course_id: str, conn: Any | None = None) -> dict[str, Any]:
    """The facts the Studio window and the learner's page share about a course's family
    (ACA02 §3, §5.1, §5.2): whether the course is the intro course, whether it is the last
    course, whether the family is diploma-eligible, the course's step number and the
    number of steps, the last course and the family's diploma test."""
    query = """
        select c.id, c.title, c.course_group_id, c.group_position,
               c.visibility::text as visibility,
               c.required_enrollment_source::text as required_enrollment_source
          from app.courses as c
         where c.id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            course = dict(await cur.fetchone() or {})
        family_id = str(course.get("course_group_id") or "")
        facts: dict[str, Any] = {
            "course_family_id": family_id or None,
            "is_intro_course": str(course.get("required_enrollment_source") or "") == "intro",
            "is_step": False,
            "is_last_course": False,
            "diploma_eligible": False,
            "premium_step": None,
            "step_count": 0,
            "last_course": None,
            "diploma_assessment": None,
            "steps": [],
        }
        if not family_id:
            return facts
        eligibility = await family_eligibility(course_family_id=family_id, conn=active_conn)
        steps = eligibility["courses"]
        last = await resolve_family_last_course(course_family_id=family_id, steps=steps, conn=active_conn)
        family_test = await get_family_assessment(course_family_id=family_id, conn=active_conn)
        index = next((n for n, step in enumerate(steps, start=1) if str(step["id"]) == course_id), None)
        facts.update({
            "is_step": index is not None,
            "is_last_course": last is not None and str(last["id"]) == course_id,
            "diploma_eligible": eligibility["eligible"],
            "premium_step": {"index": index, "total": len(steps)} if index is not None else None,
            "step_count": len(steps),
            "last_course": {"id": str(last["id"]), "title": last["title"]} if last is not None else None,
            "diploma_assessment": family_test,
            "steps": [{"id": str(step["id"]), "title": step["title"]} for step in steps],
        })
        return facts

    return await _run(conn, _execute)


def draw_lock_reason_of(versions: list[dict[str, Any]]) -> str | None:
    """Return the published state first, then operator approval for a draft, or None."""
    if any(v.get("published_at") is not None for v in versions):
        return DRAW_LOCK_PUBLISHED
    if any(v.get("published_at") is None and v.get("operator_approved_at") is not None for v in versions):
        return DRAW_LOCK_OPERATOR_APPROVED
    return None


async def draw_lock_reason(*, assessment_id: str, conn: Any | None = None) -> str | None:
    async def _execute(active_conn: Any) -> str | None:
        return draw_lock_reason_of(await list_versions(assessment_id=assessment_id, conn=active_conn))

    return await _run(conn, _execute)


async def create_placement_with_draft(
    *,
    course_family_id: str,
    scope: str,
    title: str,
    served_question_count: int,
    author_user_id: str,
    course_id: str | None = None,
    lesson_id: str | None = None,
    assessment_id: str | None = None,
    conn: Any | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The placement and its first draft in one transaction; a family placement is bound to
    an existing unbound credential definition in the same transaction (ACA02 §5.6)."""

    async def _execute(active_conn: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        assessment = await create_assessment(
            course_family_id=course_family_id, scope=scope, course_id=course_id, lesson_id=lesson_id,
            title=title, served_question_count=served_question_count, author_user_id=author_user_id,
            assessment_id=assessment_id, conn=active_conn,
        )
        draft = await create_draft_version(assessment_id=str(assessment["id"]), conn=active_conn)
        if scope == "family":
            await credentials_repo.bind_definition_assessment(
                course_family_id=course_family_id, family_assessment_id=str(assessment["id"]), conn=active_conn
            )
        return assessment, draft

    return await _run(conn, _execute)


async def assessment_has_attempts(*, assessment_id: str, conn: Any | None = None) -> bool:
    query = """
        select 1
          from app.assessment_attempts as att
          join app.assessment_versions as v on v.id = att.version_id
         where v.assessment_id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            return await cur.fetchone() is not None

    return await _run(conn, _execute)


async def delete_unpublished_assessment(*, assessment_id: str, conn: Any | None = None) -> dict[str, Any]:

    async def _execute(active_conn: Any) -> dict[str, Any]:
        assessment = await lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        versions = await list_versions(assessment_id=assessment_id, conn=active_conn)
        if (str(assessment.get("status")) in {"published", "retired"}
                or any(v.get("published_at") is not None for v in versions)):
            raise AssessmentPublishedError()
        if await assessment_has_attempts(assessment_id=assessment_id, conn=active_conn):
            raise AssessmentHasAttemptsError()
        from . import assessment_reviews
        for version in versions:
            current_review = await assessment_reviews.head(version_id=str(version["id"]), conn=active_conn)
            if current_review and current_review["state"] in {"requested", "approved", "published"}:
                raise AssessmentPublicationRefusedError(["review_locked"])
        await credentials_repo.unbind_definition_assessment(family_assessment_id=assessment_id, conn=active_conn)
        version_ids = [str(v["id"]) for v in versions]
        try:
            async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    delete from app.assessment_answer_keys
                     where question_id in (
                           select id from app.assessment_questions where version_id = any(%s::uuid[])
                     )
                    """,
                    (version_ids,),
                )
                await cur.execute(
                    "delete from app.assessment_questions where version_id = any(%s::uuid[])", (version_ids,)
                )
                await cur.execute(
                    "delete from app.assessment_versions where assessment_id = %s::uuid", (assessment_id,)
                )
                await cur.execute("delete from app.assessments where id = %s::uuid", (assessment_id,))
                if cur.rowcount != 1:
                    raise AssessmentNotFoundError()
        except PsycopgError as exc:
            mapped = _map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        await assessment_reviews.invalidate_changed(
            family_ids=[str(assessment["course_family_id"])],
            source_ref="assessment_deleted:" + assessment_id,
            conn=active_conn,
        )
        return assessment

    return await _run(conn, _execute)


async def copy_published_bank_to_draft(
    *, assessment_id: str, conn: Any | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:

    async def _copy(active_conn: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        assessment = await lock_assessment_authoring(assessment_id=assessment_id, conn=active_conn)
        # Without a published bank there is nothing to copy, whatever the draft says.
        source = await latest_published_version(assessment_id=assessment_id, conn=active_conn)
        if source is None:
            raise AssessmentNoPublishedVersionError()
        if await get_draft_version(assessment_id=assessment_id, conn=active_conn) is not None:
            raise AssessmentDraftExistsError()
        questions = await list_version_questions(version_id=str(source["id"]), conn=active_conn)
        keys = await get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        source_lesson_ids = sorted({
            source_id
            for q in questions
            if (source_id := canonical_source_lesson_id(q.get("source_block_ref")))
        })
        retired_lessons = {
            str(lesson["id"])
            for lesson in await list_lessons_by_ids(lesson_ids=source_lesson_ids, conn=active_conn)
            if lesson.get("retired")
        }
        questions = [question for question in questions
                     if canonical_source_lesson_id(question.get("source_block_ref")) not in retired_lessons]
        keys = {str(question["id"]): keys[str(question["id"])] for question in questions if str(question["id"]) in keys}
        await _validate_teacher_bank(assessment=assessment, questions=questions, keys=keys, conn=active_conn)
        draft = await create_draft_version(assessment_id=assessment_id, conn=active_conn)
        copied: list[dict[str, Any]] = []
        for question in questions:
            ref = question.get("source_block_ref") if isinstance(question.get("source_block_ref"), dict) else {}
            copied.append(await upsert_draft_question(
                version_id=str(draft["id"]),
                position=len(copied) + 1,
                kind=str(question["kind"]),
                prompt=question["prompt"],
                options=question["options"],
                explanation=question["explanation"],
                source_block_ref=dict(ref),
                authored_by_authority=str(question["authored_by_authority"]),
                source={**(question.get("source") or {}), "copied_from_version": int(source["version"]),
                        "copied_from_question_id": str(question["id"])},
                correct=keys[str(question["id"])],
                conn=active_conn,
                locked_assessment=assessment,
            ))
        return draft, copied

    async def _execute(active_conn: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        async with active_conn.transaction():
            return await _copy(active_conn)

    return await _run(conn, _execute)


async def count_run_unapproved_drafts(*, run_id: str, conn: Any | None = None) -> int:
    """The run's drafts that still exist and lack the teacher's approval: the ``n`` of the
    status sentence, never the stored total (ACA02 §5.4). A copied question is the new
    version's, never a draft remaining from the run (Law 19b), whatever ``run_id`` it carries."""
    query = """
        select count(*)::integer
          from app.assessment_questions as q
          join app.assessment_versions as v on v.id = q.version_id
         where q.source ->> 'run_id' = %s
           and q.source ->> 'copied_from_version' is null
           and q.approved_at is null
           and v.published_at is null
    """

    async def _execute(active_conn: Any) -> int:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (run_id,))
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    return await _run(conn, _execute)


async def active_family_generation_run(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The family's ``requested`` or ``running`` run, if one exists (ASMT01 Law 19b), with the
    title of the course it was started from."""
    query = """
        select r.id, r.course_id, r.requested_by, r.model, r.register_row, r.status::text as status,
               r.input_lesson_count, r.output_question_count, r.rephrase_rejected_count, r.error_code,
               r.requested_at, r.started_at, r.completed_at, c.title as course_title
          from app.assessment_generation_runs as r
          join app.courses as c on c.id = r.course_id
         where c.course_group_id = %s::uuid
           and r.status in ('requested'::app.assessment_generation_run_status,
                            'running'::app.assessment_generation_run_status)
         order by r.requested_at desc, r.id desc
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def lock_course_family(*, course_family_id: str, conn: Any) -> None:
    """Serializes the family's run requests (Law 19b): the request that holds the row decides
    whether a run is active before it writes its own."""
    async with conn.cursor() as cur:
        await cur.execute("select id from app.course_families where id = %s::uuid for update", (course_family_id,))
        if await cur.fetchone() is None:
            raise RuntimeError("course family does not exist")


async def release_stale_family_runs(
    *, course_family_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """Law 19b's release, applied by every read or request that meets the family's runs: a
    ``requested`` row older than the constant counted from its request, or a ``running`` row
    without a new draft for that long counted from its latest draft's ``created_at`` or else
    from ``started_at``, becomes ``failed`` with ``released_stale``. Returns the released rows."""
    query = f"""
        update app.assessment_generation_runs as r
           set status = 'failed'::app.assessment_generation_run_status,
               error_code = %s,
               completed_at = now()
         where r.course_id in (select c.id from app.courses as c where c.course_group_id = %s::uuid)
           and (
                (r.status = 'requested'::app.assessment_generation_run_status
                 and r.requested_at < now() - make_interval(mins => %s))
             or (r.status = 'running'::app.assessment_generation_run_status
                 and coalesce(
                        (select max(q.created_at)
                           from app.assessment_questions as q
                          where q.source ->> 'run_id' = r.id::text),
                        r.started_at, r.requested_at) < now() - make_interval(mins => %s))
           )
        {_GENERATION_RUN_RETURNING}
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (GENERATION_RUN_RELEASED_STALE, course_family_id,
                                      GENERATION_RUN_STALE_MINUTES, GENERATION_RUN_STALE_MINUTES))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def latest_family_generation_run(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The family's most recent run in any state, with the title of the course it was started
    from; the Studio read shows it while it is active or while unapproved drafts from it remain
    (ACA02 §5.2)."""
    query = """
        select r.id, r.course_id, r.requested_by, r.model, r.register_row, r.status::text as status,
               r.input_lesson_count, r.output_question_count, r.rephrase_rejected_count, r.error_code,
               r.requested_at, r.started_at, r.completed_at, c.title as course_title
          from app.assessment_generation_runs as r
          join app.courses as c on c.id = r.course_id
         where c.course_group_id = %s::uuid
         order by r.requested_at desc, r.id desc
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def run_progress(*, run_id: str, conn: Any | None = None) -> dict[str, int]:
    """The run's progress derived from its drafts (ACA02 §5.4): the distinct source lessons
    that received a draft and the drafts written so far; copies of a published bank are the
    version's, not the run's (Law 19b)."""
    query = """
        select count(distinct q.source_block_ref ->> 'lesson_id')::integer as lessons_done,
               count(*)::integer as drafts_so_far
          from app.assessment_questions as q
         where q.source ->> 'run_id' = %s
           and q.source ->> 'copied_from_version' is null
    """

    async def _execute(active_conn: Any) -> dict[str, int]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (run_id,))
            row = dict(await cur.fetchone() or {})
        return {"lessons_done": int(row.get("lessons_done") or 0), "drafts_so_far": int(row.get("drafts_so_far") or 0)}

    return await _run(conn, _execute)


async def count_run_drafts(*, run_id: str, conn: Any | None = None) -> list[dict[str, Any]]:
    """The run's drafts per placement, also for a failed run (ACA02 §5.4); copies of a
    published bank are the version's, not the run's (Law 19b)."""
    query = """
        select v.assessment_id, count(*)::integer as count
          from app.assessment_questions as q
          join app.assessment_versions as v on v.id = q.version_id
         where q.source ->> 'run_id' = %s
           and q.source ->> 'copied_from_version' is null
         group by v.assessment_id
         order by v.assessment_id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (run_id,))
            rows = await cur.fetchall()
        return [{"assessment_id": str(row["assessment_id"]), "count": int(row["count"])} for row in rows]

    return await _run(conn, _execute)


# ---------------------------------------------------------- reads for badges


async def list_learner_premium_families(
    *, user_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """The families in which the learner holds an enrollment on a premium course."""
    query = """
        select distinct c.course_group_id as course_family_id
          from app.course_enrollments as ce
          join app.courses as c on c.id = ce.course_id
         where ce.user_id = %s::uuid
           and c.course_group_id is not null
           and c.required_enrollment_source = 'purchase'::app.course_enrollment_source
         order by c.course_group_id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


# ------------------------------------------------------- reads for the studio


async def get_course_family(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = """
        select id, name, teacher_id
          from app.course_families
         where id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def list_operator_families(
    *, q: str | None = None, course_family_id: str | None = None,
    after: str | None = None, limit: int = 21, conn: Any | None = None,
) -> list[dict[str, Any]]:
    """DCSA01 C1: bounded family inventory, including absent diploma candidates.

    Project only the family and teacher identity; never account, e-mail or
    learner facts. The service owns pagination and further response filtering.
    """
    query = """
        select f.id, f.name, f.teacher_id, p.display_name as teacher_display_name
          from app.course_families f
          left join app.profiles p on p.user_id = f.teacher_id
         where (%s::uuid is null or f.id = %s::uuid)
           and (%s::uuid is null or f.id > %s::uuid)
           and (%s::text is null or f.name ilike %s or p.display_name ilike %s)
         order by f.id asc
         limit %s
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        pattern = f"%{q}%" if q else None
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id, course_family_id, after, after, q, pattern, pattern, limit))
            return [dict(row) for row in await cur.fetchall()]

    return await _run(conn, _execute)


async def list_operator_source_lessons(
    *, lesson_ids: list[str], conn: Any | None = None,
) -> list[dict[str, Any]]:
    """Referenced source documents, restricted to the authorized version's set."""
    if not lesson_ids:
        return []

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select l.id, l.course_id, l.lesson_title, l.position,
                       lc.content_document, lc.content_markdown
                  from app.lessons l
                  left join app.lesson_contents lc on lc.lesson_id = l.id
                 where l.id = any(%s::uuid[])
                 order by l.id asc
                """, (lesson_ids,),
            )
            return [dict(row) for row in await cur.fetchall()]

    return await _run(conn, _execute)


async def get_question(
    *, question_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """One question row without its key."""
    query = f"""
        select
            {_QUESTION_COLUMNS}
        from app.assessment_questions
        where id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (question_id,))
            row = await cur.fetchone()
        return _assert_no_key([dict(row)])[0] if row is not None else None

    return await _run(conn, _execute)


async def retire_assessment(
    *, assessment_id: str, conn: Any | None = None
) -> dict[str, Any]:
    """The teacher closes a placement: status ``retired``; its versions and attempts stay (Law 10)."""
    query = f"""
        update app.assessments
           set status = 'retired'::app.assessment_status,
               updated_at = now()
         where id = %s::uuid
        returning
            {_ASSESSMENT_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        initial = await get_assessment(assessment_id=assessment_id, conn=active_conn)
        if initial is None:
            raise AssessmentNotFoundError()
        await reserve_assessment_references(
            course_family_id=str(initial["course_family_id"]), subject_ids=[], conn=active_conn,
        )
        await lock_assessment_family(course_family_id=str(initial["course_family_id"]), conn=active_conn)
        await lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (assessment_id,))
            row = await cur.fetchone()
        if row is None:
            raise AssessmentNotFoundError()
        await _invalidate_draft_approval(assessment_id=assessment_id, conn=active_conn)
        return dict(row)

    return await _run(conn, _execute)


async def get_generation_run(
    *, run_id: str, conn: Any | None = None, for_update: bool = False,
) -> dict[str, Any] | None:
    query = """
        select id, course_id, requested_by, model, register_row, status::text as status,
               input_lesson_count, output_question_count, rephrase_rejected_count, error_code,
               requested_at, started_at, completed_at
          from app.assessment_generation_runs
         where id = %s::uuid
         limit 1
    """ + (" for update" if for_update else "")

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (run_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def lock_generation_authority(*, requested_by: str, course_family_id: str, conn: Any) -> bool:
    await reserve_assessment_references(
        course_family_id=course_family_id, subject_ids=[requested_by], conn=conn, core_for_share=True
    )
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute("""select role::text as role, deletion_state::text as deletion_state
                               from app.auth_subjects where user_id=%s::uuid for share""", (requested_by,))
        subject = await cur.fetchone()
        if subject is None or subject["deletion_state"] != "active" or subject["role"] != "teacher":
            return False
        await cur.execute("select teacher_id from app.course_families where id=%s::uuid for share", (course_family_id,))
        family = await cur.fetchone()
        return family is not None and str(family["teacher_id"]) == requested_by


async def family_results(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any]:
    """The teacher's results view (ACS01 §2): counts and the names of holders whose accounts
    are active; never answers, never a deleted person (ADA amendment §4)."""

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                  (
                    select count(distinct (att.user_id, a.id))
                      from app.assessment_attempts att
                      join app.assessment_versions v on v.id = att.version_id
                      join app.assessments a on a.id = v.assessment_id
                     where a.course_family_id = %s::uuid
                       and a.scope <> 'family'::app.assessment_scope
                       and att.passed = true
                  ) as passed_subtests,
                  (
                    select count(*) from app.credentials c
                     where c.course_family_id = %s::uuid
                  ) as issued_credentials,
                  (
                    select coalesce(array_agg(p.display_name order by c.issued_at asc), '{}')
                      from app.credentials c
                      join app.auth_subjects s on s.user_id = c.user_id
                      left join app.profiles p on p.user_id = c.user_id
                     where c.course_family_id = %s::uuid
                       and c.status = 'active'::app.credential_status
                       and coalesce(to_jsonb(s) ->> 'deletion_state', 'active') = 'active'
                       and p.display_name is not null
                  ) as holder_names
                """,
                (course_family_id, course_family_id, course_family_id),
            )
            row = dict(await cur.fetchone() or {})
        return {
            "passed_subtests": int(row.get("passed_subtests") or 0),
            "issued_credentials": int(row.get("issued_credentials") or 0),
            "holder_names": [str(name) for name in (row.get("holder_names") or [])],
        }

    return await _run(conn, _execute)


# -------------------------------------------------------- generation runs


async def create_generation_run(
    *, course_id: str, requested_by: str, model: str, register_row: int, conn: Any | None = None
) -> dict[str, Any]:
    """The ``requested`` row of a run (ASMT01 Law 19: model and register row recorded first)."""
    query = """
        insert into app.assessment_generation_runs (course_id, requested_by, model, register_row)
        values (%s::uuid, %s::uuid, %s, %s)
        returning id, course_id, requested_by, model, register_row, status::text as status,
                  input_lesson_count, output_question_count, rephrase_rejected_count, error_code,
                  requested_at, started_at, completed_at
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id, requested_by, model, register_row))
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("generation run insert did not return a row")
        return dict(row)

    return await _run(conn, _execute)


async def _update_generation_run(query: str, params: tuple[Any, ...], conn: Any | None) -> dict[str, Any]:
    """A terminal write guarded by status (Law 19b): when the row is no longer ``requested`` or
    ``running`` — released as stale meanwhile — nothing is written and the row is returned as it
    stands, so a released job never completes the row over the release."""

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        if row is not None:
            return dict(row)
        current = await get_generation_run(run_id=str(params[-1]), conn=active_conn)
        if current is None:
            raise RuntimeError("generation run does not exist")
        return current

    return await _run(conn, _execute)


_GENERATION_RUN_RETURNING = """
        returning id, course_id, requested_by, model, register_row, status::text as status,
                  input_lesson_count, output_question_count, rephrase_rejected_count, error_code,
                  requested_at, started_at, completed_at
"""


async def mark_generation_run_running(*, run_id: str, conn: Any | None = None) -> dict[str, Any] | None:
    """``requested`` → ``running``, atomically; None when the run is not ``requested`` (already taken)."""
    query = f"""
        update app.assessment_generation_runs
           set status = 'running'::app.assessment_generation_run_status,
               started_at = coalesce(started_at, now())
         where id = %s::uuid
           and status = 'requested'::app.assessment_generation_run_status
        {_GENERATION_RUN_RETURNING}
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (run_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def complete_generation_run(
    *, run_id: str, input_lesson_count: int, output_question_count: int, conn: Any | None = None
) -> dict[str, Any]:
    return await _update_generation_run(
        f"""
        update app.assessment_generation_runs
           set status = 'completed'::app.assessment_generation_run_status,
               input_lesson_count = %s,
               output_question_count = %s,
               completed_at = now()
         where id = %s::uuid
           and status in ('requested'::app.assessment_generation_run_status,
                          'running'::app.assessment_generation_run_status)
        {_GENERATION_RUN_RETURNING}
        """,
        (int(input_lesson_count), int(output_question_count), run_id),
        conn,
    )


async def fail_generation_run(*, run_id: str, error_code: str, conn: Any | None = None) -> dict[str, Any]:
    return await _update_generation_run(
        f"""
        update app.assessment_generation_runs
           set status = 'failed'::app.assessment_generation_run_status,
               error_code = %s,
               completed_at = now()
         where id = %s::uuid
           and status in ('requested'::app.assessment_generation_run_status,
                          'running'::app.assessment_generation_run_status)
        {_GENERATION_RUN_RETURNING}
        """,
        (str(error_code)[:200], run_id),
        conn,
    )


async def record_generation_run_progress(
    *,
    run_id: str,
    input_lesson_count: int,
    output_question_count: int,
    rephrase_rejected_delta: int = 0,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """The counts so far, written after every lesson while the run is still ``running`` (Law
    19b; KRAVSPEC 7.3): ``input_lesson_count`` is the lessons fed to the model so far and
    ``output_question_count`` the drafts written. None when the row is no longer running — the
    executor then stops silently."""
    if type(rephrase_rejected_delta) is not int or rephrase_rejected_delta < 0:
        raise ValueError("rephrase_rejected_delta must be a nonnegative integer")
    query = f"""
        update app.assessment_generation_runs
           set input_lesson_count = %s,
               output_question_count = %s,
               rephrase_rejected_count = rephrase_rejected_count + %s
         where id = %s::uuid
           and status = 'running'::app.assessment_generation_run_status
        {_GENERATION_RUN_RETURNING}
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query, (int(input_lesson_count), int(output_question_count), rephrase_rejected_delta, run_id)
            )
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def list_course_lessons_with_content(
    *, course_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    query = """
        select l.id, l.lesson_title, l.position, lc.content_document, lc.content_markdown
          from app.lessons as l
          left join app.lesson_contents as lc on lc.lesson_id = l.id
         where l.course_id = %s::uuid
           and l.retired = false
         order by l.position asc, l.id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def get_lesson_with_content(
    *, lesson_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = """
        select l.id, l.course_id, l.lesson_title, l.position, l.retired,
               lc.content_document, lc.content_markdown
          from app.lessons as l
          left join app.lesson_contents as lc on lc.lesson_id = l.id
         where l.id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def get_course_family_of_course(
    *, course_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = "select id, course_group_id, title from app.courses where id = %s::uuid limit 1"

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


# ---------------------------------------------------- Aveli's conduct bank


class AveliDraftEmptyError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Aveli's draft version holds no question")


async def _run_aveli_write(conn: Any | None, execute):
    """A caller catching a refusal must not retain a partially allocated head."""
    async def _execute(active_conn: Any):
        async with active_conn.transaction():
            return await execute(active_conn)
    return await _run(conn, _execute)


async def _lock_aveli_owner(*, conn: Any) -> None:
    async with conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute("select set_config('app.assessment_protocol','1',true)")
        await cur.execute("select id from app.aveli_conduct_bank_owner where id=1 for update")
        if await cur.fetchone() is None:
            raise RuntimeError("Aveli bank owner is missing")


async def aveli_draft_version(*, conn: Any | None = None) -> int:
    """Read the draft number without allocating a head or adopting legacy rows."""
    query = """
        select coalesce(
            (select version from app.aveli_conduct_bank_versions where status='draft'),
            (select coalesce(max(version),0)+1 from (
                select version from app.aveli_conduct_bank_versions
                union all select version from app.aveli_conduct_questions
            ) versions)
        ) as version
    """

    async def _execute(active_conn: Any) -> int:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            row = await cur.fetchone()
        return int(row["version"])

    return await _run(conn, _execute)


async def _aveli_draft_for_write(*, version: int, conn: Any) -> None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select * from app.aveli_conduct_bank_versions where version=%s for update", (int(version),))
        head = await cur.fetchone()
        if head is not None:
            if head["status"] != "draft":
                raise AssessmentVersionFrozenError()
        else:
            await cur.execute(
                "select exists(select 1 from app.aveli_conduct_questions where version=%s)", (int(version),)
            )
            if (await cur.fetchone())["exists"]:
                raise AssessmentVersionFrozenError()
            if int(version) != await aveli_draft_version(conn=conn):
                raise AssessmentVersionNotFoundError()
            await cur.execute(
                "insert into app.aveli_conduct_bank_versions(version,status,evidence_kind) values(%s,'draft','direct')",
                (int(version),),
            )
        await cur.execute(
            "select exists(select 1 from app.aveli_conduct_questions where version=%s and status<>'draft')",
            (int(version),),
        )
        if (await cur.fetchone())["exists"]:
            raise AssessmentVersionFrozenError()


async def ensure_aveli_draft_version(*, actor_user_id: str, conn: Any | None = None) -> int:
    """Allocate an empty head under the same personal authority as authoring."""
    async def _execute(active_conn: Any) -> int:
        from ..services.diploma_owner_authority import require_diploma_owner_actor
        await require_diploma_owner_actor(actor_user_id, conn=active_conn)
        await _lock_aveli_owner(conn=active_conn)
        version = await aveli_draft_version(conn=active_conn)
        await _aveli_draft_for_write(version=version, conn=active_conn)
        return version
    return await _run_aveli_write(conn, _execute)


async def list_aveli_versions(*, conn: Any | None = None) -> list[dict[str, Any]]:
    query = """
        select versions.version, count(q.id)::integer as question_count,
               coalesce(h.status='published',false) as published, max(q.approved_at) as approved_at
          from (select version from app.aveli_conduct_bank_versions
                union select version from app.aveli_conduct_questions) versions
          left join app.aveli_conduct_bank_versions h using(version)
          left join app.aveli_conduct_questions q using(version)
         group by versions.version,h.status order by versions.version
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def list_aveli_version_questions(*, version: int, conn: Any | None = None) -> list[dict[str, Any]]:
    query = f"""
        select
            {_AVELI_QUESTION_COLUMNS}
        from app.aveli_conduct_questions
        where version = %s
        order by position asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (int(version),))
            rows = await cur.fetchall()
        return _assert_no_key([dict(row) for row in rows])

    return await _run(conn, _execute)


async def upsert_aveli_draft_question(
    *,
    version: int,
    position: int,
    kind: str,
    prompt: str,
    options: list[Any],
    explanation: str,
    correct: list[Any],
    approved_by: str,
    question_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Aveli's question and its key, written and approved by the operator's own hand (Law 18, Law 19).

    The database refuses ``boolean`` (Law 6), fewer than four options, and any write on a
    published question (the version is frozen).
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        _validate_pair(scope="family", authority="aveli", question={
            "kind": kind, "prompt": prompt, "options": options, "explanation": explanation,
        }, correct=correct)
        from ..services.diploma_owner_authority import require_diploma_owner_actor
        await require_diploma_owner_actor(approved_by, conn=active_conn)
        await _lock_aveli_owner(conn=active_conn)
        await _aveli_draft_for_write(version=version, conn=active_conn)
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                if question_id is None:
                    await cur.execute(
                        f"""
                        insert into app.aveli_conduct_questions (
                            version, position, kind, prompt, options, explanation, approved_by, approved_at
                        )
                        values (%s, %s, %s::app.assessment_question_kind, %s, %s, %s, %s::uuid, now())
                        returning
                            {_AVELI_QUESTION_COLUMNS}
                        """,
                        (int(version), int(position), kind, prompt, Jsonb(options), explanation, approved_by),
                    )
                else:
                    await cur.execute(
                        f"""
                        update app.aveli_conduct_questions
                           set position = %s,
                               kind = %s::app.assessment_question_kind,
                               prompt = %s,
                               options = %s,
                               explanation = %s,
                               approved_by = %s::uuid,
                               approved_at = now()
                         where id = %s::uuid
                           and version = %s
                        returning
                            {_AVELI_QUESTION_COLUMNS}
                        """,
                        (
                            int(position),
                            kind,
                            prompt,
                            Jsonb(options),
                            explanation,
                            approved_by,
                            question_id,
                            int(version),
                        ),
                    )
                row = await cur.fetchone()
                if row is None:
                    raise AssessmentQuestionNotFoundError()
                await cur.execute(
                    """
                    insert into app.aveli_conduct_answer_keys (question_id, correct)
                    values (%s::uuid, %s)
                    on conflict (question_id) do update set correct = excluded.correct
                    """,
                    (str(row["id"]), Jsonb(correct)),
                )
        except PsycopgError as exc:
            constraint_name = _constraint_name(exc) or ""
            if constraint_name == "aveli_conduct_questions_version_position_key":
                raise AssessmentQuestionPositionConflictError() from exc
            if constraint_name.startswith("aveli_conduct_"):
                raise AssessmentQuestionInvalidError() from exc
            if "immutable" in str(exc):
                raise AssessmentVersionFrozenError() from exc
            raise
        return _assert_no_key([dict(row)])[0]

    return await _run_aveli_write(conn, _execute)


async def upsert_aveli_draft_questions(
    *, questions: list[dict[str, Any]], approved_by: str, conn: Any | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    async def _execute(active_conn: Any) -> tuple[int, list[dict[str, Any]]]:
        async with active_conn.transaction():
            _validate_bulk_question_ids(questions)
            for question in questions:
                _validate_pair(scope="family", authority="aveli", question=question, correct=question.get("correct"))
            from ..services.diploma_owner_authority import require_diploma_owner_actor
            await require_diploma_owner_actor(approved_by, conn=active_conn)
            version = await ensure_aveli_draft_version(actor_user_id=approved_by, conn=active_conn)
            rows = [await upsert_aveli_draft_question(version=version, approved_by=approved_by,
                    **question, conn=active_conn) for question in questions]
            return version, rows
    return await _run_aveli_write(conn, _execute)


async def delete_aveli_draft_question(*, question_id: str, actor_user_id: str, conn: Any | None = None) -> None:
    async def _execute(active_conn: Any) -> None:
        from ..services.diploma_owner_authority import require_diploma_owner_actor
        await require_diploma_owner_actor(actor_user_id, conn=active_conn)
        await _lock_aveli_owner(conn=active_conn)
        rows = await get_aveli_questions_by_ids(question_ids=[question_id], conn=active_conn)
        if not rows:
            raise AssessmentQuestionNotFoundError()
        await _aveli_draft_for_write(version=int(rows[0]["version"]), conn=active_conn)
        try:
            async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.aveli_conduct_answer_keys where question_id = %s::uuid", (question_id,)
                )
                await cur.execute(
                    (
                        'delete from app.aveli_conduct_questions where id = %s::uuid and status = '
                        "'draft'::app.aveli_conduct_status"
                    ),
                    (question_id,),
                )
                if cur.rowcount == 0:
                    raise AssessmentQuestionNotFoundError()
        except PsycopgError as exc:
            if "immutable" in str(exc):
                raise AssessmentVersionFrozenError() from exc
            raise

    return await _run_aveli_write(conn, _execute)


async def publish_aveli_draft(
    *, published_by: str, version: int | None = None, conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = f"""
        update app.aveli_conduct_questions
           set status = 'published'::app.aveli_conduct_status
         where version = %s
           and status = 'draft'::app.aveli_conduct_status
        returning
            {_AVELI_QUESTION_COLUMNS}
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        from ..services.diploma_owner_authority import require_diploma_owner_actor
        await require_diploma_owner_actor(published_by, conn=active_conn)
        await _lock_aveli_owner(conn=active_conn)
        selected = await aveli_draft_version(conn=active_conn) if version is None else int(version)
        questions = await list_aveli_version_questions(version=selected, conn=active_conn)
        if not questions:
            raise AveliDraftEmptyError()
        head = await get_aveli_bank_version(version=selected, conn=active_conn)
        if head is None or head["status"] != "draft":
            raise AssessmentVersionFrozenError()
        if any(row["status"] != "draft" for row in questions):
            raise AssessmentVersionFrozenError()
        if any(row["approved_by"] is None or row["approved_at"] is None for row in questions):
            raise AssessmentQuestionInvalidError(field="approved_by")
        keys = await get_aveli_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        try:
            validate_bank(scope="family", bank_authority="aveli", questions=questions, answer_keys=keys)
        except AssessmentQuestionValidationError as exc:
            raise AssessmentQuestionInvalidError(field=exc.field, reason=exc.reason) from exc
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (selected,))
            rows = await cur.fetchall()
            await cur.execute("""
                update app.aveli_conduct_bank_versions
                   set status='published', sealed_at=clock_timestamp(), published_by=%s::uuid,
                       question_ids=(select array_agg(id order by position,id)
                           from app.aveli_conduct_questions where version=%s),
                       bank_hash=app.aveli_bank_hash_v1(%s)
                 where version=%s and status='draft'
            """, (published_by, selected, selected, selected))
            if cur.rowcount != 1:
                raise AssessmentVersionFrozenError()
            await cur.execute("select app.assessment_assert_aveli_seal(%s)", (selected,))
        if not rows:
            raise AveliDraftEmptyError()
        return _assert_no_key(sorted((dict(row) for row in rows), key=lambda row: (row["position"], str(row["id"]))))

    return await _run_aveli_write(conn, _execute)
