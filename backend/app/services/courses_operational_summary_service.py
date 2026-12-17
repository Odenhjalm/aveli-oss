from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from .. import schemas
from ..schemas.courses_operational_summary import (
    COURSE_ACCESS_AUTHORITY,
    COURSE_AND_LESSON_EDITOR_AUTHORITY,
    COURSE_COVER_READ_AUTHORITY,
    COURSE_DOMAIN_AUTHORITY,
    COURSE_DRIP_SCHEDULE_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    COURSE_PUBLIC_SURFACE_AUTHORITY,
    LESSON_IDENTITY_AUTHORITY,
    LESSON_MEDIA_EDGE_AUTHORITY,
    MEDIA_PIPELINE_AUTHORITY,
    CoursesDelegatedActionAvailability,
    CoursesOperationalSummaryDelegatedActionReference,
    CoursesOperationalSummaryEnvelope,
    CoursesOperationalSummaryFreshness,
    CoursesOperationalSummaryMeaning,
    CoursesOperationalSummaryProjectionReference,
    CoursesOperationalSummarySourceReference,
)


from ..observability.unknown_values import observe_unknown_value

AUTHORITY_PHASE = "COURSE-SPH.1"
AUTHORITY_OWNER = "course_authority"

_DEGRADED_CTA_TYPES = {"blocked", "unavailable"}
_DEGRADED_LESSON_REASONS = {"no_access", "completion_order_blocked"}
_DEGRADED_RELEASE_REASONS = {"access_missing", "source_invalid"}
_DRIP_MODES = {"legacy_uniform_drip", "custom_lesson_offsets"}

# The full closed set app.resolve_course_drip_mode can return. _DRIP_MODES is
# the subset that carries drip-schedule meaning; no_drip_immediate_access is a
# deliberate exclusion, not an oversight. Anything outside this set means a mode
# exists that nobody told this surface about — which is exactly how
# "custom_lesson_drip" stayed dead here for the life of the file.
_KNOWN_DRIP_MODES = _DRIP_MODES | {"no_drip_immediate_access"}


def _dedupe_strings(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value for value in values if value}))


def _produced_at(produced_at: datetime | None) -> datetime:
    return produced_at if produced_at is not None else datetime.now(UTC)


def _ensure_typed_sequence(
    name: str,
    items: Sequence[object] | None,
    accepted_types: tuple[type[object], ...],
) -> tuple[object, ...]:
    if items is None:
        return ()
    if isinstance(items, (str, bytes, dict)):
        raise ValueError(
            f"courses envelope accepts only typed {name} projections, not raw payloads"
        )
    accepted = tuple(items)
    invalid = [item for item in accepted if not isinstance(item, accepted_types)]
    if invalid:
        raise ValueError(
            f"courses envelope accepts only typed {name} projections, not raw payloads"
        )
    return accepted


def _studio_courses(
    items: Sequence[schemas.StudioCourseSummary | schemas.StudioCourseDetail] | None,
) -> tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...]:
    return _ensure_typed_sequence(
        "studio course",
        items,
        (schemas.StudioCourseSummary, schemas.StudioCourseDetail),
    )


def _course_entry_views(
    items: Sequence[schemas.CourseEntryViewResponse] | None,
) -> tuple[schemas.CourseEntryViewResponse, ...]:
    return _ensure_typed_sequence(
        "Course Entry View",
        items,
        (schemas.CourseEntryViewResponse,),
    )


def _course_entry_summaries(
    items: Sequence[schemas.CourseEntrySummary] | None,
) -> tuple[schemas.CourseEntrySummary, ...]:
    return _ensure_typed_sequence(
        "Course Entry Summary",
        items,
        (schemas.CourseEntrySummary,),
    )


def _lesson_views(
    items: Sequence[schemas.LessonViewResponse] | None,
) -> tuple[schemas.LessonViewResponse, ...]:
    return _ensure_typed_sequence(
        "Lesson View",
        items,
        (schemas.LessonViewResponse,),
    )


def _lesson_release_projections(
    items: Sequence[schemas.CourseAccessLessonReleaseProjection] | None,
) -> tuple[schemas.CourseAccessLessonReleaseProjection, ...]:
    return _ensure_typed_sequence(
        "Course Access lesson release",
        items,
        (schemas.CourseAccessLessonReleaseProjection,),
    )


def _has_any_input(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> bool:
    return any(
        (
            studio_courses,
            course_entry_views,
            course_entry_summaries,
            lesson_views,
            lesson_release_projections,
        )
    )


def _has_conflicting_studio_course_identity(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
) -> bool:
    course_groups: dict[str, set[str]] = {}
    required_sources: dict[str, set[str]] = {}
    for course in studio_courses:
        course_id = str(course.id)
        course_groups.setdefault(course_id, set()).add(str(course.course_group_id))
        if course.required_enrollment_source is not None:
            required_sources.setdefault(course_id, set()).add(
                course.required_enrollment_source
            )
    return any(len(groups) > 1 for groups in course_groups.values()) or any(
        len(sources) > 1 for sources in required_sources.values()
    )


def _entry_view_is_degraded(entry_view: schemas.CourseEntryViewResponse) -> bool:
    if entry_view.cta.type in _DEGRADED_CTA_TYPES or not entry_view.cta.enabled:
        return True
    if entry_view.access.is_in_drip and not entry_view.lessons:
        return True
    return any(
        not lesson.availability.can_open
        and lesson.availability.reason_code in _DEGRADED_LESSON_REASONS
        for lesson in entry_view.lessons
    )


def _lesson_view_is_degraded(lesson_view: schemas.LessonViewResponse) -> bool:
    if not lesson_view.access.has_access:
        return True
    if lesson_view.cta is not None and (
        lesson_view.cta.type in _DEGRADED_CTA_TYPES or not lesson_view.cta.enabled
    ):
        return True
    return (
        not lesson_view.progression.unlocked
        and lesson_view.progression.reason in _DEGRADED_LESSON_REASONS
    )


def _release_projection_is_degraded(
    release: schemas.CourseAccessLessonReleaseProjection,
) -> bool:
    return release.reason_code in _DEGRADED_RELEASE_REASONS


def _freshness_for(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> CoursesOperationalSummaryFreshness:
    if not _has_any_input(
        studio_courses,
        course_entry_views,
        course_entry_summaries,
        lesson_views,
        lesson_release_projections,
    ):
        return "absent"
    if _has_conflicting_studio_course_identity(studio_courses):
        return "conflicting"
    if (
        any(_entry_view_is_degraded(entry) for entry in course_entry_views)
        or any(_lesson_view_is_degraded(lesson) for lesson in lesson_views)
        or any(
            _release_projection_is_degraded(release)
            for release in lesson_release_projections
        )
    ):
        return "degraded"
    return "fresh"


def _availability_for(freshness: CoursesOperationalSummaryFreshness) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(freshness: CoursesOperationalSummaryFreshness) -> str:
    if freshness in {
        "absent",
        "unavailable",
        "stale",
        "degraded",
        "conflicting",
        "recovering",
    }:
        return freshness
    return "accepted"


def _has_available_progress(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> bool:
    if any(course.drip_authoring.schedule_locked for course in studio_courses):
        return True
    if any(entry.cta.enabled for entry in course_entry_views):
        return True
    if any(lesson.cta is not None and lesson.cta.enabled for lesson in lesson_views):
        return True
    return any(release.state == "locked_by_drip" for release in lesson_release_projections)


def _relevance_for(
    freshness: CoursesOperationalSummaryFreshness,
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> str:
    if freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting"}:
        return "blocked"
    if freshness == "degraded":
        return "blocked"
    if _has_available_progress(
        studio_courses,
        course_entry_views,
        lesson_views,
        lesson_release_projections,
    ):
        return "high"
    return "normal"


def _summary_meaning(
    freshness: CoursesOperationalSummaryFreshness,
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> str:
    if freshness == "absent":
        return (
            "Courses has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "conflicting":
        return (
            "Courses projection meaning is conflicting and must remain with "
            "Course Authority for resolution."
        )
    if freshness == "degraded":
        return (
            "Courses has accepted learning-design meaning with degraded access, "
            "lesson, release, or public-surface readiness."
        )
    if any(release.state == "locked_by_drip" for release in lesson_release_projections):
        return "Courses has accepted learning-rhythm meaning available."
    if course_entry_views or lesson_views:
        return "Courses has accepted learner-facing course readiness meaning available."
    return "Courses has accepted learning-design meaning for TOS composition."


def _orientation(
    freshness: CoursesOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "No accepted Courses envelope is currently available.",
            "Absence is not proof that Courses has no meaningful work.",
        )
    orientation = [
        "Courses meaning is available through accepted course projections.",
        "Source truth remains with Course Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _projection_references(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
    accepted_at: datetime,
) -> tuple[CoursesOperationalSummaryProjectionReference, ...]:
    refs: dict[str, CoursesOperationalSummaryProjectionReference] = {}

    def add(
        *,
        projection_ref: str,
        source_authority: str,
        projection_type: str,
        projection_version: str,
    ) -> None:
        refs[projection_ref] = CoursesOperationalSummaryProjectionReference(
            projection_ref=projection_ref,
            source_authority=source_authority,
            projection_type=projection_type,
            projection_version=projection_version,
            accepted_at=accepted_at,
        )

    for course in studio_courses:
        projection_type = (
            "studio_course_detail"
            if isinstance(course, schemas.StudioCourseDetail)
            else "studio_course_summary"
        )
        add(
            projection_ref=f"{COURSE_AND_LESSON_EDITOR_AUTHORITY}:{projection_type}:{course.id}",
            source_authority=COURSE_AND_LESSON_EDITOR_AUTHORITY,
            projection_type=projection_type,
            projection_version=f"{projection_type}_v1",
        )
    for entry_view in course_entry_views:
        add(
            projection_ref=(
                f"{COURSE_PUBLIC_SURFACE_AUTHORITY}:"
                f"course_entry_view:{entry_view.course.id}"
            ),
            source_authority=COURSE_PUBLIC_SURFACE_AUTHORITY,
            projection_type="course_entry_view_response",
            projection_version="course_entry_view_response_v1",
        )
    for entry_summary in course_entry_summaries:
        course_id = entry_summary.cta.action.course_id
        add(
            projection_ref=(
                f"{COURSE_PUBLIC_SURFACE_AUTHORITY}:"
                f"course_entry_summary:{course_id}"
            ),
            source_authority=COURSE_PUBLIC_SURFACE_AUTHORITY,
            projection_type="course_entry_summary",
            projection_version="course_entry_summary_v1",
        )
    for lesson_view in lesson_views:
        add(
            projection_ref=(
                f"{COURSE_PUBLIC_SURFACE_AUTHORITY}:"
                f"lesson_view:{lesson_view.lesson.id}"
            ),
            source_authority=COURSE_PUBLIC_SURFACE_AUTHORITY,
            projection_type="lesson_view_response",
            projection_version="lesson_view_response_v1",
        )
    for release in lesson_release_projections:
        add(
            projection_ref=release.source_id,
            source_authority=COURSE_ACCESS_AUTHORITY,
            projection_type="course_access_lesson_release",
            projection_version=release.projection_version,
        )
    return tuple(refs[key] for key in sorted(refs))


def _source_references(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> tuple[CoursesOperationalSummarySourceReference, ...]:
    refs: dict[tuple[str, str, str], CoursesOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: object | None) -> None:
        if reference_id is None:
            return
        reference_id_value = str(reference_id)
        key = (authority, reference_type, reference_id_value)
        refs[key] = CoursesOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id_value,
        )

    for course in studio_courses:
        if course.drip_authoring.mode not in _KNOWN_DRIP_MODES:
            observe_unknown_value(
                surface="courses_operational_summary.drip_mode",
                field="drip_authoring.mode",
                value=course.drip_authoring.mode,
                known_values=_KNOWN_DRIP_MODES,
                context={"course_id": str(course.id)},
            )
        add(COURSE_DOMAIN_AUTHORITY, "course", course.id)
        add(COURSE_DOMAIN_AUTHORITY, "course_family", course.course_group_id)
        add(COURSE_AND_LESSON_EDITOR_AUTHORITY, "studio_course", course.id)
        if course.drip_authoring.mode in _DRIP_MODES:
            add(COURSE_DRIP_SCHEDULE_AUTHORITY, "drip_schedule", course.id)
        if (
            course.required_enrollment_source == "purchase"
            or course.purchasable
            or course.price_amount_cents is not None
        ):
            add(COURSE_MONETIZATION_AUTHORITY, "course_monetization", course.id)
        if course.cover_media_id is not None or course.cover is not None:
            add(COURSE_COVER_READ_AUTHORITY, "course_cover", course.id)

    for entry_view in course_entry_views:
        add(COURSE_PUBLIC_SURFACE_AUTHORITY, "course_entry_view", entry_view.course.id)
        add(COURSE_DOMAIN_AUTHORITY, "course", entry_view.course.id)
        add(COURSE_ACCESS_AUTHORITY, "course_access", entry_view.course.id)
        if (
            entry_view.course.required_enrollment_source == "purchase"
            or entry_view.course.sellable
            or entry_view.pricing is not None
        ):
            add(COURSE_MONETIZATION_AUTHORITY, "course_monetization", entry_view.course.id)
        if entry_view.course.cover is not None:
            add(COURSE_COVER_READ_AUTHORITY, "course_cover", entry_view.course.id)
        for lesson in entry_view.lessons:
            add(LESSON_IDENTITY_AUTHORITY, "lesson", lesson.id)
            if lesson.availability.lesson_release is not None:
                add(
                    COURSE_ACCESS_AUTHORITY,
                    "lesson_release",
                    lesson.availability.lesson_release.source_id,
                )

    for entry_summary in course_entry_summaries:
        course_id = entry_summary.cta.action.course_id
        add(COURSE_PUBLIC_SURFACE_AUTHORITY, "course_entry_summary", course_id)
        if entry_summary.cover is not None:
            add(COURSE_COVER_READ_AUTHORITY, "course_cover", course_id)

    for lesson_view in lesson_views:
        add(COURSE_PUBLIC_SURFACE_AUTHORITY, "lesson_view", lesson_view.lesson.id)
        add(COURSE_DOMAIN_AUTHORITY, "course", lesson_view.lesson.course_id)
        add(LESSON_IDENTITY_AUTHORITY, "lesson", lesson_view.lesson.id)
        add(COURSE_ACCESS_AUTHORITY, "course_access", lesson_view.lesson.course_id)
        if lesson_view.pricing is not None:
            add(
                COURSE_MONETIZATION_AUTHORITY,
                "course_monetization",
                lesson_view.lesson.course_id,
            )
        for media_item in lesson_view.media:
            add(LESSON_MEDIA_EDGE_AUTHORITY, "lesson_media", media_item.lesson_media_id)
            if media_item.media.state != "ready":
                add(MEDIA_PIPELINE_AUTHORITY, "media_pipeline", media_item.lesson_media_id)
        if lesson_view.lesson_release is not None:
            add(COURSE_ACCESS_AUTHORITY, "lesson_release", lesson_view.lesson_release.source_id)

    for release in lesson_release_projections:
        add(COURSE_ACCESS_AUTHORITY, "lesson_release", release.source_id)
        add(COURSE_DOMAIN_AUTHORITY, "course", release.course_id)
        add(LESSON_IDENTITY_AUTHORITY, "lesson", release.lesson_id)

    return tuple(refs[key] for key in sorted(refs))


def _course_ids(
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> tuple[str, ...]:
    return _dedupe_strings(
        (
            *(str(course.id) for course in studio_courses),
            *(str(entry.course.id) for entry in course_entry_views),
            *(str(summary.cta.action.course_id) for summary in course_entry_summaries),
            *(str(lesson.lesson.course_id) for lesson in lesson_views),
            *(str(release.course_id) for release in lesson_release_projections),
        )
    )


def _lesson_ids(
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> tuple[str, ...]:
    return _dedupe_strings(
        (
            *(str(lesson.id) for entry in course_entry_views for lesson in entry.lessons),
            *(str(lesson.lesson.id) for lesson in lesson_views),
            *(str(release.lesson_id) for release in lesson_release_projections),
        )
    )


def _meaning(
    freshness: CoursesOperationalSummaryFreshness,
    studio_courses: tuple[schemas.StudioCourseSummary | schemas.StudioCourseDetail, ...],
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> tuple[CoursesOperationalSummaryMeaning, ...]:
    course_ids = _course_ids(
        studio_courses,
        course_entry_views,
        course_entry_summaries,
        lesson_views,
        lesson_release_projections,
    )
    if not course_ids:
        return ()
    lesson_ids = _lesson_ids(
        course_entry_views,
        lesson_views,
        lesson_release_projections,
    )
    items: list[CoursesOperationalSummaryMeaning] = [
        CoursesOperationalSummaryMeaning(
            meaning_id="learning_design",
            kind="learning_design",
            source_authority=COURSE_DOMAIN_AUTHORITY,
            teacher_meaning="Courses has accepted learning-design orientation.",
            reason="Accepted Courses source projections are available for envelope production.",
            source_reference_ids=course_ids,
        ),
    ]

    if studio_courses:
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="course_readiness",
                kind="course_readiness",
                source_authority=COURSE_AND_LESSON_EDITOR_AUTHORITY,
                teacher_meaning="Courses has accepted course-readiness meaning.",
                reason="Studio course summaries or details are accepted as Courses input.",
                source_reference_ids=course_ids,
            )
        )

    if any(
        course.visibility != "public"
        or course.required_enrollment_source is None
        or not course.enrollable
        for course in studio_courses
    ):
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="publication_readiness",
                kind="publication_readiness",
                source_authority=COURSE_AND_LESSON_EDITOR_AUTHORITY,
                teacher_meaning="Courses has accepted publication-readiness meaning.",
                reason="At least one accepted course is not fully public and enrollable.",
                source_reference_ids=course_ids,
            )
        )

    if course_entry_views or course_entry_summaries:
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="course_entry_readiness",
                kind="course_entry_readiness",
                source_authority=COURSE_PUBLIC_SURFACE_AUTHORITY,
                teacher_meaning="Courses has accepted Course Entry readiness meaning.",
                reason="Course Entry projections are available as accepted learner-facing meaning.",
                source_reference_ids=course_ids,
            )
        )

    if lesson_views or lesson_ids:
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="lesson_view_readiness",
                kind="lesson_view_readiness",
                source_authority=COURSE_PUBLIC_SURFACE_AUTHORITY,
                teacher_meaning="Courses has accepted Lesson View readiness meaning.",
                reason="Lesson View or lesson release projections are available.",
                source_reference_ids=lesson_ids or course_ids,
            )
        )

    if any(course.drip_authoring.mode in _DRIP_MODES for course in studio_courses) or any(
        release.state == "locked_by_drip" for release in lesson_release_projections
    ):
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="drip_schedule",
                kind="drip_schedule",
                source_authority=COURSE_DRIP_SCHEDULE_AUTHORITY,
                teacher_meaning="Courses has accepted learning-rhythm meaning.",
                reason="Course drip schedule or lesson release projections affect availability.",
                source_reference_ids=course_ids,
            )
        )

    if (
        any(
            course.required_enrollment_source == "purchase"
            or course.purchasable
            or course.price_amount_cents is not None
            for course in studio_courses
        )
        or any(entry.pricing is not None or entry.course.sellable for entry in course_entry_views)
        or any(lesson.pricing is not None for lesson in lesson_views)
    ):
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="monetization_readiness",
                kind="monetization_readiness",
                source_authority=COURSE_MONETIZATION_AUTHORITY,
                teacher_meaning="Courses has accepted monetization-readiness meaning.",
                reason="Accepted course projections include sellability or pricing context.",
                source_reference_ids=course_ids,
            )
        )

    if (
        any(course.cover_media_id is not None or course.cover is not None for course in studio_courses)
        or any(entry.course.cover is not None for entry in course_entry_views)
        or any(summary.cover is not None for summary in course_entry_summaries)
        or any(lesson.media for lesson in lesson_views)
    ):
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="media_readiness",
                kind="media_readiness",
                source_authority=COURSE_COVER_READ_AUTHORITY,
                teacher_meaning="Courses has accepted media-readiness meaning.",
                reason="Accepted course projections reference governed cover or lesson media readiness.",
                source_reference_ids=course_ids,
            )
        )

    if (
        any(_entry_view_is_degraded(entry) for entry in course_entry_views)
        or any(_lesson_view_is_degraded(lesson) for lesson in lesson_views)
        or any(_release_projection_is_degraded(release) for release in lesson_release_projections)
    ):
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="access_readiness",
                kind="access_readiness",
                source_authority=COURSE_ACCESS_AUTHORITY,
                teacher_meaning="Courses has accepted access-readiness meaning.",
                reason="Accepted course projections expose blocked or unavailable access meaning.",
                source_reference_ids=course_ids,
            )
        )

    if freshness in {"degraded", "recovering", "conflicting"}:
        items.append(
            CoursesOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=COURSE_DOMAIN_AUTHORITY,
                teacher_meaning=(
                    "Some Courses meaning may need to stay quiet until source "
                    "freshness, recovery, or conflict is trustworthy."
                ),
                reason="Courses envelope freshness is not fully fresh.",
                source_reference_ids=course_ids,
            )
        )

    return tuple(items)


def _action_target_authority(action_type: str) -> str | None:
    if action_type == "continue":
        return COURSE_PUBLIC_SURFACE_AUTHORITY
    if action_type == "enroll":
        return COURSE_ACCESS_AUTHORITY
    if action_type == "buy":
        return COURSE_MONETIZATION_AUTHORITY
    if action_type in _DEGRADED_CTA_TYPES:
        return COURSE_ACCESS_AUTHORITY
    if action_type == "open_course_entry":
        return COURSE_PUBLIC_SURFACE_AUTHORITY
    if action_type == "open_lesson":
        return COURSE_PUBLIC_SURFACE_AUTHORITY
    return None


def _teacher_intent_for(action_type: str) -> str:
    if action_type == "buy":
        return "preserve_course_purchase_intent"
    if action_type == "enroll":
        return "preserve_course_enrollment_intent"
    if action_type in _DEGRADED_CTA_TYPES:
        return "preserve_course_access_recovery_intent"
    return "review_learning_experience_context"


def _availability_for_action(enabled: bool) -> CoursesDelegatedActionAvailability:
    return "available" if enabled else "blocked"


def _delegated_action_references(
    course_entry_views: tuple[schemas.CourseEntryViewResponse, ...],
    course_entry_summaries: tuple[schemas.CourseEntrySummary, ...],
    lesson_views: tuple[schemas.LessonViewResponse, ...],
    lesson_release_projections: tuple[schemas.CourseAccessLessonReleaseProjection, ...],
) -> tuple[CoursesOperationalSummaryDelegatedActionReference, ...]:
    refs: dict[str, CoursesOperationalSummaryDelegatedActionReference] = {}

    def add(
        *,
        action_ref: str,
        action_type: str,
        enabled: bool,
        source_reference_id: str,
    ) -> None:
        target = _action_target_authority(action_type)
        if target is None:
            return
        refs[action_ref] = CoursesOperationalSummaryDelegatedActionReference(
            action_ref=action_ref,
            target_source_authority=target,
            teacher_intent=_teacher_intent_for(action_type),
            availability=_availability_for_action(enabled),
            reason=(
                "Courses exposes this as source-owned teacher intent only; "
                "execution remains delegated to the owning source authority."
            ),
            source_reference_ids=(source_reference_id,),
        )

    for entry_view in course_entry_views:
        course_id = str(entry_view.course.id)
        add(
            action_ref=f"courses:{entry_view.cta.type}:{course_id}",
            action_type=entry_view.cta.type,
            enabled=entry_view.cta.enabled,
            source_reference_id=course_id,
        )

    for entry_summary in course_entry_summaries:
        course_id = str(entry_summary.cta.action.course_id)
        add(
            action_ref=f"courses:open_course_entry:{course_id}",
            action_type="open_course_entry",
            enabled=True,
            source_reference_id=course_id,
        )

    for lesson_view in lesson_views:
        if lesson_view.cta is None:
            continue
        lesson_id = str(lesson_view.lesson.id)
        add(
            action_ref=f"courses:lesson_{lesson_view.cta.type}:{lesson_id}",
            action_type=lesson_view.cta.type,
            enabled=lesson_view.cta.enabled,
            source_reference_id=lesson_id,
        )

    for release in lesson_release_projections:
        if release.action.type != "open_lesson":
            continue
        lesson_id = str(release.lesson_id)
        add(
            action_ref=f"courses:open_lesson:{lesson_id}",
            action_type="open_lesson",
            enabled=release.action.enabled,
            source_reference_id=lesson_id,
        )

    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: CoursesOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "Courses Summary absence is not proof that course source work is absent.",
            "TOS must not replace the absent envelope by reading raw Courses projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted course projection meaning.",
        (
            "The envelope does not expose raw course rows, lesson structures, content documents, media URLs, route"
            " state, or provider state."
        ),
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_courses_operational_summary_envelope(
    *,
    studio_courses: Sequence[schemas.StudioCourseSummary | schemas.StudioCourseDetail]
    | None = None,
    course_entry_views: Sequence[schemas.CourseEntryViewResponse] | None = None,
    course_entry_summaries: Sequence[schemas.CourseEntrySummary] | None = None,
    lesson_views: Sequence[schemas.LessonViewResponse] | None = None,
    lesson_release_projections: Sequence[schemas.CourseAccessLessonReleaseProjection]
    | None = None,
    produced_at: datetime | None = None,
) -> CoursesOperationalSummaryEnvelope:
    accepted_studio_courses = _studio_courses(studio_courses)
    accepted_course_entry_views = _course_entry_views(course_entry_views)
    accepted_course_entry_summaries = _course_entry_summaries(course_entry_summaries)
    accepted_lesson_views = _lesson_views(lesson_views)
    accepted_release_projections = _lesson_release_projections(
        lesson_release_projections
    )
    accepted_at = _produced_at(produced_at)
    freshness = _freshness_for(
        accepted_studio_courses,
        accepted_course_entry_views,
        accepted_course_entry_summaries,
        accepted_lesson_views,
        accepted_release_projections,
    )
    has_input = _has_any_input(
        accepted_studio_courses,
        accepted_course_entry_views,
        accepted_course_entry_summaries,
        accepted_lesson_views,
        accepted_release_projections,
    )
    source_references = _source_references(
        accepted_studio_courses,
        accepted_course_entry_views,
        accepted_course_entry_summaries,
        accepted_lesson_views,
        accepted_release_projections,
    )
    delegated_actions = _delegated_action_references(
        accepted_course_entry_views,
        accepted_course_entry_summaries,
        accepted_lesson_views,
        accepted_release_projections,
    )
    source_authorities = _dedupe_strings(
        (
            *(reference.source_authority for reference in source_references),
            *(action.target_source_authority for action in delegated_actions),
        )
    )
    return CoursesOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(
            freshness,
            accepted_studio_courses,
            accepted_course_entry_views,
            accepted_lesson_views,
            accepted_release_projections,
        ),
        summary_meaning=_summary_meaning(
            freshness,
            accepted_course_entry_views,
            accepted_lesson_views,
            accepted_release_projections,
        ),
        accepted_teacher_orientation=_orientation(freshness, has_input),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=_projection_references(
            accepted_studio_courses,
            accepted_course_entry_views,
            accepted_course_entry_summaries,
            accepted_lesson_views,
            accepted_release_projections,
            accepted_at,
        ),
        meaning=_meaning(
            freshness,
            accepted_studio_courses,
            accepted_course_entry_views,
            accepted_course_entry_summaries,
            accepted_lesson_views,
            accepted_release_projections,
        ),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, has_input),
        produced_at=accepted_at,
    )


def read_courses_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "courses",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "course_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_course_projections": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "raw_course_inventories": False,
        "raw_lesson_structures": False,
        "raw_lesson_content": False,
        "media_url_exposure": False,
        "route_state": False,
        "frontend_inference": False,
        "dashboard_behavior": False,
        "provider_state": False,
        "primary_teacher_outcome": False,
        "teacher_capability": False,
        "summary_composition": False,
        "command_execution": False,
    }


__all__ = [
    "AUTHORITY_OWNER",
    "AUTHORITY_PHASE",
    "produce_courses_operational_summary_envelope",
    "read_courses_operational_summary_capabilities",
]
