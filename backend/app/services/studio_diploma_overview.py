"""Read the selected education's existing assessment versions in one snapshot."""

from collections import Counter

from ..assessment_sources import canonical_source_lesson_id
from ..repositories import assessments as repo
from .assessment_presentation_service import render_text
from .studio_assessment_presentation_service import family_share_presentation


def label(name, **facts):
    return render_text("assessment.studio.workspace." + name, facts=facts)


async def version_status(assessment, kind, conn):
    if assessment is None:
        return label(kind + "_missing")
    if assessment["status"] == "retired":
        return label(kind) + " · " + label("retired")
    versions = await repo.list_versions(assessment_id=str(assessment["id"]), conn=conn)
    draft = next((v for v in versions if v["published_at"] is None), None)
    latest = max(
        (v for v in versions if v["published_at"]),
        key=lambda v: v["version"],
        default=None,
    )
    parts = [label(kind)]
    if draft:
        parts.append(label("draft", version=draft["version"]))
    if latest:
        parts.append(
            label("retired")
            if latest.get("retired_at")
            else label("published", version=latest["version"])
        )
    return " · ".join(parts)


async def compose(family_id, name, conn):
    steps = await repo.list_family_premium_courses(
        course_family_id=family_id, conn=conn
    )
    last = await repo.resolve_family_last_course(
        course_family_id=family_id, steps=steps, conn=conn
    )
    final = await repo.get_family_assessment(course_family_id=family_id, conn=conn)
    shares = {}
    invalid_sources = Counter()
    if final:
        version = await repo.get_draft_version(
            assessment_id=str(final["id"]), conn=conn
        )
        if version is None:
            version = await repo.get_published_version(
                assessment_id=str(final["id"]), conn=conn
            )
        if version:
            questions = await repo.list_version_questions(
                version_id=str(version["id"]), conn=conn
            )
            allocation = await repo.family_bank_allocation(
                assessment=final, version=version, questions=questions, conn=conn
            )
            shares = {s["course_id"]: s for s in allocation["shares"]}
            if version["published_at"] is None and questions:
                lesson_ids = await repo.compute_lesson_set(assessment=final, conn=conn)
                lessons = {
                    str(lesson["id"]): lesson
                    for lesson in await repo.list_operator_source_lessons(
                        lesson_ids=lesson_ids, conn=conn
                    )
                }
                for question in questions:
                    source = question["source_block_ref"]
                    # Slot 0199: an independent manual question has no lesson
                    # reference. Absence is allowed; a supplied bad source is not.
                    if source == {}:
                        continue
                    lesson = lessons.get(canonical_source_lesson_id(source))
                    if lesson is None:
                        invalid_sources[None] += 1
                        continue
                    try:
                        repo.validate_source_block(source, lesson["content_document"])
                    except repo.AssessmentQuestionInvalidError:
                        invalid_sources[str(lesson["course_id"])] += 1

    entries = []
    for index, course in enumerate(steps, start=1):
        course_id = str(course["id"])
        placements = await repo.list_course_assessments(course_id=course_id, conn=conn)
        quiz = next((a for a in placements if a["scope"] == "course"), None)
        detail = [await version_status(quiz, "quiz", conn)]
        if share := shares.get(course_id):
            detail.append(
                family_share_presentation(share, quota=share["quota"])["presentation"][
                    "share"
                ]
            )
        if invalid_sources[course_id]:
            detail.append(label("sources", antal=invalid_sources[course_id]))
        entries.append(
            dict(
                course_id=course_id,
                title=label("step", steg=index, kurs=course["title"]),
                detail=detail,
            )
        )
    if last:
        detail = [await version_status(final, "final", conn), label("credentials")]
        if invalid_sources.total():
            detail.append(label("sources", antal=invalid_sources.total()))
        entries.append(
            dict(
                course_id=str(last["id"]),
                title=label("family"),
                detail=detail,
                family_editor=True,
            )
        )
    return dict(
        family_id=family_id, title=name, entries=entries, empty_text=label("empty")
    )
