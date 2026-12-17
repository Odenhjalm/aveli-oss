from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Any
import unicodedata
from uuid import UUID

from psycopg.rows import dict_row

from ..assessment_sources import canonical_source_lesson_id


NORMALIZATION_FORMAT = "diploma-prompt-nfkc-casefold-whitespace-v1"


class ComparisonChangedError(RuntimeError):
    code = "comparison_changed"

    def __init__(self) -> None:
        super().__init__(self.code)


class DiplomaDuplicateSubtestError(RuntimeError):
    code = "diploma_duplicate_subtest"

    def __init__(self, *, question_ids: Sequence[str] = (),
                 comparison_question_ids: Sequence[str] = ()) -> None:
        # Only target IDs belong in privileged UI feedback. Source IDs remain
        # internal evidence; neither prompts nor keys appear in the exception.
        self.question_ids = tuple(sorted(set(map(str, question_ids))))
        self.comparison_question_ids = tuple(sorted(set(map(str, comparison_question_ids))))
        super().__init__(self.code)


@dataclass(frozen=True)
class ComparisonQuestion:
    assessment_id: str
    version_id: str
    version: int
    question_id: str
    source_lesson_id: str | None
    prompt: str


@dataclass(frozen=True)
class ComparisonVersion:
    assessment_id: str
    version_id: str
    version: int
    scope: str
    course_id: str
    lesson_id: str | None
    status: str
    published: bool
    retired: bool


@dataclass(frozen=True)
class ComparisonContext:
    format: str
    revision: str
    lesson_id: str | None
    course_id: str | None
    questions: tuple[ComparisonQuestion, ...]
    versions: tuple[ComparisonVersion, ...] = ()

    @property
    def has_comparisons(self) -> bool:
        return bool(self.questions)

    def provider_payload(self) -> dict[str, Any]:
        """Explicit key-free projection for the provider adapter."""
        return {
            "format": self.format, "revision": self.revision,
            "lesson_id": self.lesson_id, "course_id": self.course_id,
            "questions": [asdict(question) for question in self.questions],
        }

    def provenance(self) -> dict[str, Any]:
        """Bind generation to observed source versions without copying prompts."""
        return {
            "format": self.format, "revision": self.revision,
            "lesson_id": self.lesson_id, "course_id": self.course_id,
            "versions": [asdict(version) for version in self.versions],
        }


def normalize_prompt(prompt: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", prompt).casefold().split())


def assert_revision(context: ComparisonContext, expected_revision: str) -> None:
    if context.revision != expected_revision:
        raise ComparisonChangedError()


def duplicate_question_ids(prompt: str, context: ComparisonContext) -> tuple[str, ...]:
    normalized = normalize_prompt(prompt)
    return tuple(sorted({question.question_id for question in context.questions
                         if normalize_prompt(question.prompt) == normalized}))


def validate_candidate(prompt: str, context: ComparisonContext, *,
                       question_id: str | None = None) -> None:
    duplicates = duplicate_question_ids(prompt, context)
    if duplicates:
        raise DiplomaDuplicateSubtestError(
            question_ids=[question_id] if question_id is not None else [],
            comparison_question_ids=duplicates,
        )


def _source_invalid() -> RuntimeError:
    # Reuse the already-public source refusal; the late import avoids a
    # repository/service import cycle without introducing another policy code.
    from ..repositories.assessments import AssessmentQuestionInvalidError
    return AssessmentQuestionInvalidError(field="source_block_ref", reason="invalid_reference")


async def context_for_lesson(*, assessment: Mapping[str, Any], lesson_id: str,
                             conn: Any) -> ComparisonContext:
    """Compare this lesson and the step's questions without a lesson source."""
    if assessment.get("scope") != "family":
        raise ValueError("diploma comparison requires a family assessment")
    try:
        source_id = str(UUID(str(lesson_id)))
        family_id = str(UUID(str(assessment["course_family_id"])))
    except (ValueError, TypeError, KeyError) as exc:
        raise _source_invalid() from exc
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select l.course_id::text as course_id
            from app.lessons l join app.courses c on c.id=l.course_id
            where l.id=%s::uuid and not l.retired and c.course_group_id=%s::uuid
              and c.visibility='public' and c.required_enrollment_source='purchase'""",
            (source_id, family_id),
        )
        lesson = await cur.fetchone()
        if lesson is None:
            raise _source_invalid()
        course_id = lesson["course_id"]
    return await _read_context(family_id=family_id, course_id=course_id,
                               source_id=source_id, conn=conn)


async def context_for_family(*, assessment: Mapping[str, Any], conn: Any) -> ComparisonContext:
    """A manual question without a source is compared with the entire family."""
    if assessment.get("scope") != "family":
        raise ValueError("diploma comparison requires a family assessment")
    try:
        family_id = str(UUID(str(assessment["course_family_id"])))
    except (ValueError, TypeError, KeyError) as exc:
        raise _source_invalid() from exc
    return await _read_context(family_id=family_id, course_id=None, source_id=None, conn=conn)


async def _read_context(*, family_id: str, course_id: str | None,
                        source_id: str | None, conn: Any) -> ComparisonContext:
    """Bind live drafts and the newest publication before testing retirement.

    Empty versions stay in the revision, including lesson placements in the
    same step: they can acquire a question without a source at any time.
    """
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select a.id::text as assessment_id, a.scope::text as scope,
                a.course_id::text as course_id, a.lesson_id::text as lesson_id,
                a.status::text as status, v.id::text as version_id, v.version,
                v.published_at is not null as published,
                r.version_id is not null as retired,
                q.id::text as question_id, q.position, q.prompt, q.source_block_ref
            from app.assessments a
            join app.courses c on c.id=a.course_id
            join app.assessment_versions v on v.assessment_id=a.id
            left join app.assessment_version_retirements r on r.version_id=v.id
            left join app.assessment_questions q on q.version_id=v.id
            where a.course_family_id=%s::uuid and c.course_group_id=a.course_family_id
              and c.visibility='public' and c.required_enrollment_source='purchase'
              and (%s::uuid is null or a.course_id=%s::uuid)
              and a.scope in ('lesson','course') and a.status<>'retired'
              and (a.scope='course' or exists(select 1 from app.lessons l
                  where l.id=a.lesson_id and l.course_id=a.course_id and not l.retired))
              and ((v.published_at is null and r.version_id is null)
                or v.id=(select p.id from app.assessment_versions p
                    where p.assessment_id=a.id and p.published_at is not null
                    order by p.version desc,p.id desc limit 1))
            order by a.id,v.version,v.id,q.position,q.id""",
            (family_id, course_id, course_id),
        )
        rows = await cur.fetchall()
    versions: dict[str, ComparisonVersion] = {}
    questions: list[ComparisonQuestion] = []
    bound_questions: list[dict[str, Any]] = []
    for row in rows:
        version = ComparisonVersion(**{name: row[name] for name in ComparisonVersion.__dataclass_fields__})
        versions.setdefault(version.version_id, version)
        if version.retired or row["question_id"] is None:
            continue
        question_source_id = canonical_source_lesson_id(row["source_block_ref"])
        source_free = row["source_block_ref"] == {}
        if not source_free and (question_source_id is None
                                or (source_id is not None and question_source_id != source_id)):
            continue
        question = ComparisonQuestion(
            assessment_id=version.assessment_id, version_id=version.version_id,
            version=version.version, question_id=row["question_id"],
            source_lesson_id=question_source_id, prompt=row["prompt"],
        )
        questions.append(question)
        bound_questions.append({**asdict(question), "position": row["position"],
                                "source_block_ref": row["source_block_ref"]})
    binding = {
        "format": NORMALIZATION_FORMAT, "family_id": family_id,
        "course_id": course_id, "lesson_id": source_id,
        "versions": [asdict(version) for version in versions.values()],
        "questions": bound_questions,
    }
    revision = hashlib.sha256(json.dumps(binding, sort_keys=True, ensure_ascii=False,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()
    return ComparisonContext(NORMALIZATION_FORMAT, revision, source_id, course_id,
                             tuple(questions), tuple(versions.values()))


async def contexts_for_questions(*, assessment: Mapping[str, Any],
                                 questions: Sequence[Mapping[str, Any]], conn: Any,
                                 strict: bool = False) -> dict[str | None, ComparisonContext]:
    """Read per lesson and once for source-free questions; invalid refs assert nothing.

    The strict form is used by validation after the ordinary structural/source
    checks. Presentation callers may omit malformed/stale sources, for which
    the existing source feedback applies instead of a false 'no subtests' claim.
    """
    if assessment.get("scope") != "family":
        return {}
    from ..repositories.assessments import AssessmentQuestionInvalidError
    lesson_ids = set()
    source_free = False
    for question in questions:
        if question.get("source_block_ref") == {}:
            source_free = True
            continue
        lesson_id = canonical_source_lesson_id(question.get("source_block_ref"))
        if lesson_id is None:
            if strict:
                raise _source_invalid()
        else:
            lesson_ids.add(lesson_id)
    contexts: dict[str | None, ComparisonContext] = {}
    if source_free:
        contexts[None] = await context_for_family(assessment=assessment, conn=conn)
    for lesson_id in sorted(lesson_ids):
        try:
            contexts[lesson_id] = await context_for_lesson(
                assessment=assessment, lesson_id=lesson_id, conn=conn)
        except AssessmentQuestionInvalidError:
            if strict:
                raise
    return contexts


def question_context(question: Mapping[str, Any],
                     contexts: Mapping[str | None, ComparisonContext]) -> ComparisonContext | None:
    """Only an explicit empty source may use the family comparison context."""
    source = question.get("source_block_ref")
    if source == {}:
        return contexts.get(None)
    lesson_id = canonical_source_lesson_id(source)
    return contexts.get(lesson_id) if lesson_id is not None else None


async def validate_bank(*, assessment: Mapping[str, Any],
                        questions: Sequence[Mapping[str, Any]], conn: Any
                        ) -> dict[str | None, ComparisonContext]:
    contexts = await contexts_for_questions(assessment=assessment, questions=questions,
                                            conn=conn, strict=True)
    rejected: list[str] = []
    sources: list[str] = []
    for question in questions:
        context = question_context(question, contexts)
        if context is None:
            continue
        duplicates = duplicate_question_ids(question["prompt"], context)
        if duplicates:
            target = question.get("id") or question.get("question_id")
            if target is not None:
                rejected.append(str(target))
            sources.extend(duplicates)
    if sources:
        raise DiplomaDuplicateSubtestError(question_ids=rejected, comparison_question_ids=sources)
    return contexts
