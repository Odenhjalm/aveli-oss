from __future__ import annotations

import asyncio
import logging
from time import perf_counter
from typing import Any, Sequence
from uuid import UUID, uuid4

from psycopg import Error as PsycopgError
from psycopg.errors import SerializationFailure
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from . import course_achievements
from ..logging_context import get_request_context
from .invitations import business_active_invitation_sql
from ..schemas import StudioCourseSetDraftResult
from ..utils import media_paths


CourseRow = dict[str, Any]
LessonRow = dict[str, Any]
logger = logging.getLogger(__name__)
_LESSON_CONTENT_SURFACE_DB_STAGE = "protected_lesson_content_db_read"
_LESSON_CONTENT_SURFACE_SELECT_EXECUTE_TIMEOUT_SECONDS = 10.0
_EMPTY_LESSON_DOCUMENT_SQL = (
    """'{"schema_version":"lesson_document_v1","blocks":[]}'::jsonb"""
)
_MISSING_COURSE_PUBLIC_CONTENT_ERROR = (
    "Invariant violation: missing course_public_content"
)
_COURSE_PUBLIC_CONTENT_SHORT_DESCRIPTION_COMPAT = "Pending public summary"


class SharedVideoAssetOrientationConflictError(RuntimeError):
    """Raised when one asset is linked to multiple orientation-owning placements."""


class LessonVideoOrientationReprocessError(RuntimeError):
    """Raised when an orientation change cannot safely re-enter processing."""


_COURSE_COLUMNS_BEFORE_VISIBILITY = """
    c.id,
    c.slug,
    c.title,
    c.teacher_id,
    c.course_group_id,
    c.group_position,
"""

_COURSE_COLUMNS_AFTER_VISIBILITY = """
    c.content_ready,
    c.price_amount_cents,
    c.price_currency,
    c.stripe_product_id,
    c.active_stripe_price_id,
    c.sellable,
    c.required_enrollment_source::text as required_enrollment_source,
    c.drip_enabled,
    c.drip_interval_days,
    c.cover_media_id
"""

_COURSE_COLUMNS = f"""
    {_COURSE_COLUMNS_BEFORE_VISIBILITY}
    c.visibility,
    {_COURSE_COLUMNS_AFTER_VISIBILITY}
"""

_STUDIO_COURSE_COLUMNS = f"""
    {_COURSE_COLUMNS_BEFORE_VISIBILITY}
    case
        when c.required_enrollment_source = 'intro'::app.course_enrollment_source
          then c.visibility::text
        else null
    end as visibility,
    {_COURSE_COLUMNS_AFTER_VISIBILITY},
    case
        when exists (
            select 1
            from app.course_custom_drip_configs as config
            where config.course_id = c.id
        ) then 'custom_lesson_offsets'
        when c.drip_enabled is true
             and c.drip_interval_days is not null
             and c.drip_interval_days > 0
          then 'legacy_uniform_drip'
        else 'no_drip_immediate_access'
    end as drip_mode,
    exists (
        select 1
        from app.course_enrollments as ce
        where ce.course_id = c.id
    ) as schedule_locked
"""

_PUBLIC_DISCOVERY_COLUMNS = """
    cds.id,
    cds.slug,
    cds.title,
    c.teacher_id,
    nullif(btrim(p.display_name), '') as teacher_display_name,
    jsonb_build_object(
        'id', cf.id::text,
        'name', cf.name
    ) as family,
    cds.course_group_id,
    cds.group_position,
    cds.price_amount_cents,
    cds.drip_enabled,
    cds.drip_interval_days,
    cds.cover_media_id,
    cds.required_enrollment_source::text as required_enrollment_source,
    cpc.description,
    c.sellable
"""

_MEDIA_ORIGINAL_NAME_SQL = """
    coalesce(
        nullif(btrim(ma.original_filename), ''),
        nullif(regexp_replace(ma.original_object_path, '^.*/', ''), '')
    ) as original_name
"""

_COURSE_ACCESS_ENROLLMENT_SOURCE_PREDICATE = """
(
    ce.source = c.required_enrollment_source
    OR (
        c.required_enrollment_source = 'purchase'::app.course_enrollment_source
        AND ce.source IN (
            'invitation'::app.course_enrollment_source,
            'teacher_manual_grant'::app.course_enrollment_source
        )
    )
)
"""


class CourseCreateDatabaseError(RuntimeError):
    def __init__(
        self,
        *,
        title: str | None,
        slug: str | None,
        cause: PsycopgError,
    ) -> None:
        super().__init__("course create database error")
        self.title = title
        self.slug = slug
        self.cause = cause


class CourseScheduleLockedError(RuntimeError):
    def __init__(self, course_id: str) -> None:
        super().__init__(
            "custom drip schedule-affecting edits are locked after first enrollment"
        )
        self.course_id = course_id


class DestructiveDeleteBlockedError(RuntimeError):
    def __init__(
        self,
        *,
        target: str,
        target_id: str,
        course_id: str,
        reason_code: str,
    ) -> None:
        super().__init__("studio_destructive_delete_blocked")
        self.target = target
        self.target_id = target_id
        self.course_id = course_id
        self.reason_code = reason_code


class SafeRemovalBlockedError(RuntimeError):
    def __init__(
        self,
        *,
        target: str,
        target_id: str,
        course_id: str,
        reason_code: str,
    ) -> None:
        super().__init__("studio_correction_remove_blocked")
        self.target = target
        self.target_id = target_id
        self.course_id = course_id
        self.reason_code = reason_code


_LESSON_EXERCISE_SCHEDULE_LOCK_PREFIX = (
    "exercise schedule-affecting edits are locked after first enrollment for course "
)
_LESSON_EXERCISE_APPEND_AUTHORITY = (
    "phase_1c_safe_optional_additive_exercise_append"
)
_LESSON_EXERCISE_APPEND_CONTEXT_KEYS = (
    "app.lesson_exercise_append_authority",
    "app.lesson_exercise_append_course_id",
    "app.lesson_exercise_append_lesson_id",
    "app.lesson_exercise_append_exercise_id",
)
_SAFE_REMOVAL_DEFERRED_DELETE_AUTHORITY = "phase_2a_deferred_hard_delete"
_SAFE_REMOVAL_CONTEXT_KEYS = (
    "app.safe_removal_authority",
    "app.safe_removal_course_id",
    "app.safe_removal_lesson_id",
    "app.safe_removal_exercise_id",
)


def _db_message_primary(exc: BaseException) -> str:
    diag = getattr(exc, "diag", None)
    message_primary = getattr(diag, "message_primary", None)
    if isinstance(message_primary, str) and message_primary:
        return message_primary
    return str(exc)


def _current_request_id() -> str | None:
    request_id = get_request_context().get("request_id")
    normalized = str(request_id or "").strip()
    return normalized or None


def _log_lesson_content_surface_rows_read(
    event: str,
    *,
    lesson_id: str,
    request_id: str | None,
    phase: str,
    duration_ms: float | None = None,
    row_count: int | None = None,
    exception_type: str | None = None,
) -> None:
    logger.info(
        "%s lesson_id=%s phase=%s duration_ms=%s row_count=%s",
        event,
        lesson_id,
        phase,
        duration_ms,
        row_count,
        extra={
            "event": event,
            "stage": _LESSON_CONTENT_SURFACE_DB_STAGE,
            "lesson_id": lesson_id,
            "request_id": request_id,
            "phase": phase,
            "duration_ms": duration_ms,
            "row_count": row_count,
            "exception_type": exception_type,
        },
    )


async def _rollback_lesson_content_surface_read(
    active_conn: Any,
    *,
    lesson_id: str,
    request_id: str | None,
    reason: str,
) -> None:
    try:
        await active_conn.rollback()
    except Exception as exc:
        logger.warning(
            "LESSON_CONTENT_SURFACE_ROWS_READ_ROLLBACK_FAILED "
            "lesson_id=%s reason=%s exception_type=%s",
            lesson_id,
            reason,
            type(exc).__name__,
            extra={
                "event": "LESSON_CONTENT_SURFACE_ROWS_READ_ROLLBACK_FAILED",
                "stage": _LESSON_CONTENT_SURFACE_DB_STAGE,
                "lesson_id": lesson_id,
                "request_id": request_id,
                "phase": "rollback_failed",
                "reason": reason,
                "exception_type": type(exc).__name__,
            },
        )


def _map_lesson_exercise_schedule_lock_error(
    exc: BaseException,
) -> CourseScheduleLockedError | None:
    message = _db_message_primary(exc)
    if not message.startswith(_LESSON_EXERCISE_SCHEDULE_LOCK_PREFIX):
        return None
    course_id = message.removeprefix(_LESSON_EXERCISE_SCHEDULE_LOCK_PREFIX).strip()
    if not course_id:
        return None
    return CourseScheduleLockedError(course_id)


class CoursePublicContentInvariantError(RuntimeError):
    def __init__(self, course_id: str | None) -> None:
        super().__init__(_MISSING_COURSE_PUBLIC_CONTENT_ERROR)
        self.course_id = course_id


def _require_course_public_content_description(row: dict[str, Any]) -> None:
    if isinstance(row.get("description"), str):
        return
    course_id = row.get("course_id") or row.get("id")
    raise CoursePublicContentInvariantError(str(course_id) if course_id else None)


def _safe_course_create_log_value(value: Any, *, limit: int = 160) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _course_create_db_log_context(
    payload: dict[str, Any],
    exc: PsycopgError,
) -> dict[str, Any]:
    diag = getattr(exc, "diag", None)
    return {
        "course_create_title": _safe_course_create_log_value(payload.get("title")),
        "course_create_slug": _safe_course_create_log_value(payload.get("slug")),
        "db_error_type": exc.__class__.__name__,
        "db_sqlstate": getattr(exc, "sqlstate", None),
        "db_constraint_name": getattr(diag, "constraint_name", None),
        "db_message": _safe_course_create_log_value(exc, limit=500),
    }


async def _acquire_course_transition_lock(
    active_conn: Any,
    *,
    scope: str,
    key: str,
) -> None:
    if scope == "course":
        active = await course_achievements.lock_protocol(conn=active_conn)
        await active_conn.execute("select set_config('app.assessment_protocol','1',true)")
        if active:
            # Canonical enrollment reserves the course before its family guard.
            # Other course writers must not hold an advisory while waiting for it.
            await active_conn.execute("select id from app.courses where id=%s::uuid for update", (key,))
    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"app.courses.{scope}:{key}",),
        )


async def _finish_review_source_change(conn: Any, family_ids: Sequence[str], source_ref: str) -> None:
    from . import assessment_reviews

    await assessment_reviews.invalidate_changed(conn=conn, family_ids=family_ids, source_ref=source_ref)


async def _retire_lesson_before_removal(conn: Any, lesson_id: str, family_ids: Sequence[str]) -> None:
    """Keep retirement, attempt closure and teacher labels before physical loss."""
    from . import assessments

    affected = await assessments.retirement_family_ids(lesson_id=lesson_id, conn=conn)
    if not set(affected).issubset(family_ids):
        raise SerializationFailure("lesson retirement scope changed; retry transaction")
    await assessments.retire_versions_for_lesson(lesson_id=lesson_id, conn=conn, locked_family_ids=affected)


async def _reserve_active_lesson_write(
    conn: Any, *, lesson_id: str | None = None, exercise_id: str | None = None,
    actor_user_id: str | None = None,
) -> list[str]:
    """Reserve course before lesson/exercise rows, matching publication.

    Source writers retain their own guards and audit. This prevents an active
    course→lesson writer from meeting a lesson/content→course/family lock cycle.
    """
    from . import assessment_reviews, assessments

    family_ids = await assessments.retirement_family_ids(lesson_id=lesson_id, conn=conn) if lesson_id else []
    await assessment_reviews.reserve_source_change(
        conn=conn, family_ids=family_ids, subject_ids=[actor_user_id] if actor_user_id else [],
    )
    active = await course_achievements.lock_protocol(conn=conn)
    # ASMT and CRED have separate controls. The compatible ASMT source writer
    # remains compatible when CRED has not been activated yet.
    await conn.execute("select set_config('app.assessment_protocol','1',true)")
    if not active and not family_ids:
        return []
    if actor_user_id is not None:
        await conn.execute("select user_id from app.auth_subjects where user_id=%s::uuid "
                           + ("for update" if active else "for share"), (actor_user_id,))
    query = (
        "select l.id,l.course_id from app.lessons l where l.id=%s::uuid"
        if exercise_id is None else
        "select l.id,l.course_id from app.lesson_exercises e join app.lessons l on l.id=e.lesson_id where e.id=%s::uuid"
    )
    identity = lesson_id if exercise_id is None else exercise_id
    discovered = await (await conn.execute(query, (identity,))).fetchone()
    if discovered is None:
        return family_ids
    await _reserve_course_family_references(conn, family_ids)
    if active:
        # Physical removal may now pension a version and close its placement.
        # Reserve the complete CRED mutation scope before any lesson/domain row.
        await _prepare_course_family_mutation(
            conn, family_ids, course_ids=[str(discovered[1])],
            subject_ids=[actor_user_id] if actor_user_id else [],
        )
        await conn.execute("select id from app.courses where id=%s::uuid for update", (discovered[1],))
    # Exercise/drip writers hold this mutex before inserting a lesson FK.
    # Take it before the lesson too, including while CRED is passive.
    await _acquire_course_transition_lock(conn, scope="course", key=str(discovered[1]))
    await conn.execute("select id from app.lessons where id=%s::uuid for update", (discovered[0],))
    if exercise_id is not None:
        await conn.execute("select id from app.lesson_exercises where id=%s::uuid for update", (exercise_id,))
    current = await (await conn.execute(query, (identity,))).fetchone()
    if current != discovered:
        raise SerializationFailure("lesson scope changed during lock discovery; retry transaction")
    await _acquire_course_family_locks(conn, family_ids)
    await _lock_assessment_family_protocols(conn, family_ids)
    if lesson_id and await assessments.retirement_family_ids(lesson_id=lesson_id, conn=conn) != family_ids:
        raise SerializationFailure("lesson review family changed during lock discovery; retry transaction")
    return family_ids


async def acquire_course_mutation_lock(
    course_id: str,
    *,
    conn: Any,
) -> None:
    await _lock_course_family_transition(conn, course_id)


async def _acquire_course_family_locks(
    active_conn: Any,
    course_group_ids: Sequence[str],
) -> None:
    normalized_ids = sorted(
        {
            str(course_group_id).strip()
            for course_group_id in course_group_ids
            if str(course_group_id).strip()
        }
    )
    # CRED preparation and SQL writers reserve the guards before any runtime
    # family advisory. Reserve the entire sorted set first in passive paths too,
    # so no caller can hold an advisory while waiting for another's guard.
    await _lock_assessment_family_protocols(active_conn, normalized_ids)
    for course_group_id in normalized_ids:
        await _acquire_course_transition_lock(
            active_conn,
            scope="family",
            key=course_group_id,
        )


async def _reserve_course_family_references(
    active_conn: Any, course_group_ids: Sequence[str], *, for_update: bool = False,
    for_share: bool = False,
) -> None:
    async with active_conn.cursor() as cur:
        await cur.execute(
            "select id from app.course_families where id=any(%s::uuid[]) "
            "order by id " + ("for update" if for_update else "for share" if for_share else "for key share"),
            (list(course_group_ids),),
        )
        await cur.fetchall()


async def _lock_assessment_family_protocols(
    active_conn: Any, course_group_ids: Sequence[str],
) -> None:
    """Join existing ASMT guards without adopting or activating any family.

    These rows precede every family advisory. The advisory also coordinates a
    passive, newly created family that has no ASMT guard row yet.
    """
    async with active_conn.cursor() as cur:
        for family_id in sorted({str(UUID(value)) for value in course_group_ids}):
            await cur.execute("select app.assessment_lock_family(%s::uuid)", (family_id,))


class _CourseFamilyDiscoveryChanged(Exception):
    """Internal signal: release the discovery lock set before retrying."""


async def _prepare_course_family_mutation(
    conn: Any, family_ids: Sequence[str], *, course_ids: Sequence[str] = (),
    subject_ids: Sequence[str] = (),
) -> None:
    """Reserve all course rows before a family mutation can touch siblings.

    A concurrent move into the family after discovery requires a transaction
    retry; callers verify their discovery after taking the family guards.
    No learner cohort is read or evaluated here.
    """
    if not await course_achievements.lock_protocol(conn=conn):
        return
    rows = await (await conn.execute(
        "select id from app.courses where course_group_id=any(%s::uuid[]) order by id",
        (list(family_ids),),
    )).fetchall()
    discovered_ids = {str(value) for value in course_ids} | {str(row[0]) for row in rows}
    await course_achievements.prepare_mutation(
        conn=conn, subject_ids=subject_ids,
        course_ids=sorted(discovered_ids), family_ids=family_ids,
    )
    current = await (await conn.execute(
        "select id from app.courses where course_group_id=any(%s::uuid[])", (list(family_ids),),
    )).fetchall()
    if not {str(row[0]) for row in current}.issubset(discovered_ids):
        raise SerializationFailure("course family membership changed during preparation; retry transaction")


async def _lock_course_family_transition(
    active_conn: Any, course_id: str, *, target_family_id: str | None = None,
    lock_sibling_rows: bool = False, lock_lesson_rows: bool = False,
    subject_ids: Sequence[str] = (),
) -> dict[str, Any] | None:
    """Reserve a course mutation using the existing course/family lock order.

    Source discovery is read again after the course row is locked. If another
    SQL writer moved it, the savepoint releases the entire discovered lock set
    before retrying. We never add a newly discovered family as a late lock.
    No writes occur before this helper returns. Three unsuccessful discoveries
    raise the standard retryable serialization error for the whole transaction.
    """
    async with active_conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
    for _ in range(3):
        try:
            async with active_conn.transaction():
                discovered = await _get_course_transition_row(active_conn, course_id)
                if discovered is None:
                    return None
                families = {str(discovered["course_group_id"])}
                if target_family_id is not None:
                    families.add(target_family_id)
                if lock_lesson_rows:
                    from . import assessments

                    lessons = await (await active_conn.execute(
                        "select id from app.lessons where course_id=%s::uuid order by id", (course_id,),
                    )).fetchall()
                    for lesson in lessons:
                        families.update(
                            await assessments.retirement_family_ids(lesson_id=str(lesson[0]), conn=active_conn)
                        )
                family_ids = sorted(families)
                from . import assessment_reviews

                await assessment_reviews.reserve_source_change(
                    conn=active_conn, family_ids=family_ids, subject_ids=subject_ids,
                )
                await _reserve_course_family_references(
                    active_conn, family_ids, for_share=target_family_id is not None,
                )
                await _prepare_course_family_mutation(
                    active_conn, family_ids, course_ids=[course_id], subject_ids=subject_ids,
                )
                await _acquire_course_transition_lock(active_conn, scope="course", key=course_id)
                # Course rows precede lessons and the family mutex, as in
                # the teacher-notice producer. Taking the family mutex first
                # would deadlock with a producer holding a course SHARE lock.
                locked_course_ids: set[str] = set()
                if lock_sibling_rows:
                    async with active_conn.cursor() as cur:
                        await cur.execute(
                            "select id from app.courses where id=%s::uuid "
                            "or course_group_id=any(%s::uuid[]) order by id for update",
                            (course_id, family_ids),
                        )
                        locked_course_ids = {str(row[0]) for row in await cur.fetchall()}
                locked = await _get_course_transition_row(active_conn, course_id, for_update=True)
                if locked is None:
                    return None
                if str(locked["course_group_id"]) != str(discovered["course_group_id"]):
                    raise _CourseFamilyDiscoveryChanged()
                locked_lesson_ids: set[str] = set()
                if lock_lesson_rows:
                    # The course mutex also precedes lesson FKs in
                    # exercise/drip writers.
                    async with active_conn.cursor() as cur:
                        await cur.execute(
                            "select id from app.lessons where course_id=%s::uuid order by id for update",
                            (course_id,),
                        )
                        locked_lesson_ids = {str(row[0]) for row in await cur.fetchall()}
                        await cur.execute(
                            "select lesson_id from app.lesson_contents where lesson_id=any(%s::uuid[]) "
                            "order by lesson_id for update",
                            (sorted(locked_lesson_ids),),
                        )
                        await cur.fetchall()
                await _acquire_course_family_locks(active_conn, family_ids)
                if lock_lesson_rows:
                    async with active_conn.cursor() as cur:
                        await cur.execute("select id from app.lessons where course_id=%s::uuid", (course_id,))
                        current_lesson_ids = {str(row[0]) for row in await cur.fetchall()}
                    if not current_lesson_ids.issubset(locked_lesson_ids):
                        raise _CourseFamilyDiscoveryChanged()
                await _lock_assessment_family_protocols(active_conn, family_ids)
                if lock_sibling_rows:
                    async with active_conn.cursor() as cur:
                        await cur.execute(
                            "select id from app.courses where course_group_id=any(%s::uuid[])",
                            (family_ids,),
                        )
                        current_ids = {str(row[0]) for row in await cur.fetchall()}
                    if not current_ids.issubset(locked_course_ids):
                        raise _CourseFamilyDiscoveryChanged()
                return {**locked, "_source_family_ids": family_ids}
        except _CourseFamilyDiscoveryChanged:
            continue
    raise SerializationFailure("course family changed during lock discovery; retry transaction")


async def _get_course_transition_row(
    active_conn: Any,
    course_id: str,
    *,
    for_update: bool = False,
) -> dict[str, Any] | None:
    query = """
        select
            c.id::text as id,
            c.teacher_id::text as teacher_id,
            c.course_group_id::text as course_group_id,
            c.group_position
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """
    if for_update:
        query = """
            select
                c.id::text as id,
                c.teacher_id::text as teacher_id,
                c.course_group_id::text as course_group_id,
                c.group_position
            from app.courses as c
            where c.id = %s::uuid
            for update
        """

    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (course_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def _get_course_family_size(
    active_conn: Any,
    course_group_id: str,
) -> int:
    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select count(*)::integer
            from app.courses
            where course_group_id = %s::uuid
            """,
            (course_group_id,),
        )
        row = await cur.fetchone()
    return int(row[0] if row else 0)


async def _get_course_family_append_position(
    active_conn: Any,
    course_group_id: str,
) -> int:
    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select coalesce(max(group_position), -1)::integer + 1
            from app.courses
            where course_group_id = %s::uuid
            """,
            (course_group_id,),
        )
        row = await cur.fetchone()
    return int(row[0] if row else 0)


async def list_course_families(teacher_id: str) -> list[dict[str, Any]]:
    query = """
        select f.id::text as id,
               f.name,
               f.teacher_id::text as teacher_id,
               f.created_at,
               count(c.id)::integer as course_count
          from app.course_families as f
          left join app.courses as c
            on c.course_group_id = f.id
         where f.teacher_id = %s::uuid
         group by f.id, f.name, f.teacher_id, f.created_at
         order by lower(f.name) asc, f.created_at asc, f.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_course_family(course_group_id: str) -> dict[str, Any] | None:
    query = """
        select f.id::text as id,
               f.name,
               f.teacher_id::text as teacher_id,
               f.created_at,
               (
                 select count(*)::integer
                   from app.courses as c
                  where c.course_group_id = f.id
               ) as course_count
          from app.course_families as f
         where f.id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_course_family_courses(course_group_id: str) -> list[dict[str, Any]]:
    query = """
        select
            c.id::text as id,
            c.slug,
            c.title,
            c.course_group_id::text as course_group_id,
            c.group_position,
            c.visibility::text as visibility,
            c.required_enrollment_source::text as required_enrollment_source
        from app.courses as c
        where c.course_group_id = %s::uuid
        order by c.group_position asc, c.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_course_families_by_ids(
    course_group_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """The same ownership and existence facts as get_course_family, in a batch."""
    keys = list(dict.fromkeys(str(value).strip() for value in course_group_ids if str(value).strip()))
    if not keys:
        return {}
    query = """
        select f.id::text as id,
               f.name,
               f.teacher_id::text as teacher_id,
               f.created_at,
               (
                 select count(*)::integer
                   from app.courses as c
                  where c.course_group_id = f.id
               ) as course_count
          from app.course_families as f
         where f.id = any(%s::uuid[])
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (keys,))
            rows = await cur.fetchall()
    return {str(row["id"]): dict(row) for row in rows}


async def list_course_family_courses_by_group_ids(
    course_group_ids: Sequence[str],
) -> dict[str, list[dict[str, Any]]]:
    """Family course rows, preserving each family's original position/id order."""
    keys = list(dict.fromkeys(str(value).strip() for value in course_group_ids if str(value).strip()))
    if not keys:
        return {}
    query = """
        select
            c.id::text as id,
            c.slug,
            c.title,
            c.course_group_id::text as course_group_id,
            c.group_position,
            c.visibility::text as visibility,
            c.required_enrollment_source::text as required_enrollment_source
        from app.courses as c
        where c.course_group_id = any(%s::uuid[])
        order by c.course_group_id asc, c.group_position asc, c.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (keys,))
            rows = await cur.fetchall()
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        result.setdefault(str(row["course_group_id"]), []).append(dict(row))
    return result


async def create_course_family(
    *,
    teacher_id: str,
    name: str,
    family_id: str | None = None,
) -> dict[str, Any]:
    family_id = family_id or str(uuid4())
    query = """
        insert into app.course_families (
            id,
            teacher_id,
            name
        )
        values (
            coalesce(%s::uuid, gen_random_uuid()),
            %s::uuid,
            %s
        )
        returning id::text as id,
                  name,
                  teacher_id::text as teacher_id,
                  created_at,
                  0::integer as course_count
    """
    async with pool.connection() as conn:  # type: ignore
        await course_achievements.prepare_mutation(
            conn=conn, subject_ids=[teacher_id], family_ids=[family_id],
        )
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            # Reserve the activation barrier and known FK actor before creating
            # the family. Active ASMT requires its guard in this same commit.
            await cur.execute("select app.assessment_lock_protocol() as enforced")
            protocol = await cur.fetchone()
            await cur.execute(
                "select user_id from app.auth_subjects where user_id=%s::uuid for key share",
                (teacher_id,),
            )
            await cur.fetchone()
            await cur.execute("select set_config('app.assessment_protocol','1',true)")
            await cur.execute(query, (family_id, teacher_id, name))
            row = await cur.fetchone()
            if row is not None and protocol["enforced"]:
                await cur.execute(
                    "insert into app.assessment_family_protocols(family_id) values(%s::uuid)",
                    (row["id"],),
                )
        await conn.commit()
    if row is None:
        raise RuntimeError("created course family was not returned")
    return dict(row)


async def update_course_family_name(
    course_family_id: str,
    *,
    teacher_id: str,
    name: str,
) -> dict[str, Any] | None:
    query = """
        update app.course_families as f
           set name = %s
         where f.id = %s::uuid
           and f.teacher_id = %s::uuid
        returning f.id::text as id,
                  f.name,
                  f.teacher_id::text as teacher_id,
                  f.created_at,
                  (
                    select count(*)::integer
                    from app.courses as c
                    where c.course_group_id = f.id
                  ) as course_count
    """
    async with pool.connection() as conn:  # type: ignore
        await course_achievements.lock_protocol(conn=conn)
        await conn.execute("select user_id from app.auth_subjects where user_id=%s::uuid for update", (teacher_id,))
        await _reserve_course_family_references(conn, [course_family_id], for_update=True)
        await _prepare_course_family_mutation(conn, [course_family_id], subject_ids=[teacher_id])
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (name, course_family_id, teacher_id))
            row = await cur.fetchone()
        await conn.commit()
    return dict(row) if row else None


async def count_courses_in_family(course_family_id: str) -> int:
    async with pool.connection() as conn:  # type: ignore
        return await _get_course_family_size(conn, course_family_id)


async def delete_course_family(course_family_id: str, *, teacher_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        await course_achievements.lock_protocol(conn=conn)
        await conn.execute("select user_id from app.auth_subjects where user_id=%s::uuid for update", (teacher_id,))
        async with conn.cursor() as cur:
            await cur.execute("select app.assessment_lock_protocol()")
        await _reserve_course_family_references(conn, (course_family_id,), for_update=True)
        await _prepare_course_family_mutation(conn, [course_family_id], subject_ids=[teacher_id])
        await _acquire_course_family_locks(conn, (course_family_id,))
        await _lock_assessment_family_protocols(conn, (course_family_id,))
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                with deleted as (
                    delete from app.course_families as f
                    where f.id = %s::uuid
                      and f.teacher_id = %s::uuid
                      and not exists (
                          select 1
                          from app.courses as c
                          where c.course_group_id = f.id
                      )
                    returning f.id
                )
                select exists(select 1 from deleted)
                """,
                (course_family_id, teacher_id),
            )
            row = await cur.fetchone()
        await conn.commit()
    return bool(row[0]) if row else False


async def _reorder_course_within_family(
    active_conn: Any,
    *,
    course_id: str,
    course_group_id: str,
    current_position: int,
    new_position: int,
) -> None:
    family_size = await _get_course_family_size(active_conn, course_group_id)
    if new_position < 0 or new_position >= family_size:
        raise ValueError("group_position must stay within the current course family")
    if new_position == current_position:
        return

    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            update app.courses
               set group_position = case
                 when id = %(course_id)s::uuid then %(new_position)s
                 when %(new_position)s < %(current_position)s
                      and group_position between %(new_position)s and %(current_position)s - 1
                   then group_position + 1
                 when %(new_position)s > %(current_position)s
                      and group_position between %(current_position)s + 1 and %(new_position)s
                   then group_position - 1
                 else group_position
               end
             where course_group_id = %(course_group_id)s::uuid
               and (
                 id = %(course_id)s::uuid
                 or (
                   %(new_position)s < %(current_position)s
                   and group_position between %(new_position)s and %(current_position)s - 1
                 )
                 or (
                   %(new_position)s > %(current_position)s
                   and group_position between %(current_position)s + 1 and %(new_position)s
                 )
               )
            """,
            {
                "course_id": course_id,
                "course_group_id": course_group_id,
                "current_position": current_position,
                "new_position": new_position,
            },
        )


async def _apply_course_metadata_patch(
    active_conn: Any,
    *,
    course_id: str,
    patch: dict[str, Any],
) -> None:
    assignments: list[str] = []
    params: list[Any] = []
    field_specs = (
        ("title", "title = %s", lambda value: value),
        ("slug", "slug = %s", lambda value: value),
        (
            "required_enrollment_source",
            "required_enrollment_source = %s::app.course_enrollment_source",
            lambda value: str(value) if value is not None else None,
        ),
        ("price_amount_cents", "price_amount_cents = %s", lambda value: value),
        (
            "cover_media_id",
            "cover_media_id = %s::uuid",
            lambda value: str(value) if value else None,
        ),
    )
    for key, sql, serializer in field_specs:
        if key not in patch:
            continue
        assignments.append(sql)
        params.append(serializer(patch[key]))

    if not assignments:
        return

    params.append(course_id)
    query = f"""
        update app.courses
        set {", ".join(assignments)}
        where id = %s::uuid
    """
    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)


def _lesson_columns(include_content: bool) -> str:
    columns = [
        "l.id",
        "l.course_id",
        "l.lesson_title",
        "l.position",
    ]
    if include_content:
        columns.append("lc.content_markdown")
    return ",\n        ".join(columns)


async def list_courses_by_ids(
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> list[CourseRow]:
    ids = _unique_id_list(course_ids)
    if not ids:
        return []

    query = f"""
        select {_COURSE_COLUMNS}
        from app.courses as c
        where c.id = any(%s::uuid[])
    """

    async def _execute(active_conn: Any) -> list[CourseRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (ids,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course(
    *,
    course_id: str | None = None,
    slug: str | None = None,
    conn: Any | None = None,
) -> CourseRow | None:
    if not course_id and not slug:
        raise ValueError("course_id or slug is required")

    if course_id and not slug:
        rows = await list_courses_by_ids([course_id], conn=conn)
        return rows[0] if rows else None

    clauses: list[str] = []
    params: list[Any] = []
    if course_id:
        clauses.append("c.id = %s")
        params.append(course_id)
    if slug:
        clauses.append("c.slug = %s")
        params.append(slug)

    query = f"""
        select {_COURSE_COLUMNS}
        from app.courses as c
        where {" and ".join(clauses)}
        limit 1
    """

    async def _execute(active_conn: Any) -> CourseRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_studio_course(
    course_id: str,
    *,
    conn: Any | None = None,
) -> CourseRow | None:
    query = f"""
        select {_STUDIO_COURSE_COLUMNS}
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> CourseRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course_by_slug(slug: str) -> CourseRow | None:
    if slug == "":
        return None
    return await get_course(slug=slug)


async def get_course_pricing_by_slug(slug: str) -> dict[str, Any] | None:
    if slug == "":
        return None

    query = """
        select
            c.price_amount_cents as amount_cents
        from app.courses as c
        where c.slug = %s
        limit 1
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (slug,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_lesson_view_course_pricing(
    course_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            c.id::text as course_id,
            c.price_amount_cents,
            c.price_currency,
            c.sellable,
            c.required_enrollment_source::text as required_enrollment_source,
            c.active_stripe_price_id
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


def _unique_id_list(values: Sequence[Any]) -> list[str]:
    """Normalized, de-duplicated, order-preserving id list for a batch read."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _course_entry_lookup_clause(course_id_or_slug: str) -> tuple[str, tuple[Any, ...]]:
    normalized = str(course_id_or_slug or "").strip()
    if not normalized:
        raise ValueError("course_id_or_slug is required")
    try:
        UUID(normalized)
    except ValueError:
        return "c.slug = %s", (normalized,)
    return "c.id = %s::uuid", (normalized,)


_COURSE_ENTRY_VIEW_BASE_COLUMNS = """
            c.id::text as id,
            c.slug,
            c.title,
            c.required_enrollment_source::text as required_enrollment_source,
            c.sellable,
            c.price_amount_cents,
            c.price_currency,
            c.active_stripe_price_id,
            c.content_ready,
            c.visibility::text as visibility,
            c.cover_media_id::text as cover_media_id,
            cover.id::text as cover_asset_id,
            cover.state::text as cover_state,
            cover.media_type::text as cover_media_type,
            cover.purpose::text as cover_purpose,
            cpc.description,
            exists (
                select 1
                  from app.assessments as assessment
                  join app.assessment_versions as version
                    on version.assessment_id = assessment.id
                   and version.published_at is not null
                 where (
                     assessment.course_id = c.id
                     and assessment.status <> 'retired'::app.assessment_status
                 ) or (
                     assessment.scope = 'family'::app.assessment_scope
                     and assessment.course_family_id = c.course_group_id
                     and c.required_enrollment_source = 'purchase'::app.course_enrollment_source
                 )
            ) as assessment_rows_available
"""

_COURSE_ENTRY_VIEW_BASE_FROM = """
        from app.courses as c
        left join app.course_public_content as cpc
          on cpc.course_id = c.id
        left join app.media_assets as cover
          on cover.id = c.cover_media_id
"""


async def list_course_entry_view_bases(
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    ids = _unique_id_list(course_ids)
    if not ids:
        return []

    query = f"""
        select
        {_COURSE_ENTRY_VIEW_BASE_COLUMNS}
        {_COURSE_ENTRY_VIEW_BASE_FROM}
        where c.id = any(%s::uuid[])
          and c.visibility = 'public'::app.course_visibility
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (ids,))
            rows = await cur.fetchall()
        results = []
        for row in rows:
            result = dict(row)
            _require_course_public_content_description(result)
            results.append(result)
        return results

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course_entry_view_base(
    course_id_or_slug: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    where_clause, params = _course_entry_lookup_clause(course_id_or_slug)
    if where_clause == "c.id = %s::uuid":
        rows = await list_course_entry_view_bases([params[0]], conn=conn)
        return rows[0] if rows else None
    query = f"""
        select
        {_COURSE_ENTRY_VIEW_BASE_COLUMNS}
        {_COURSE_ENTRY_VIEW_BASE_FROM}
        where {where_clause}
          and c.visibility = 'public'::app.course_visibility
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        if row is None:
            return None
        result = dict(row)
        _require_course_public_content_description(result)
        return result

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course_publish_subject(course_id: str) -> dict[str, Any] | None:
    query = """
        select
            c.id,
            c.teacher_id,
            c.slug,
            c.title,
            c.course_group_id,
            c.group_position,
            c.visibility,
            c.content_ready,
            c.price_amount_cents,
            c.price_currency,
            c.stripe_product_id,
            c.active_stripe_price_id,
            c.sellable,
            c.required_enrollment_source::text as required_enrollment_source,
            c.drip_enabled,
            c.drip_interval_days,
            c.cover_media_id
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_courses(
    *,
    teacher_id: str | None = None,
    limit: int | None = None,
    search: str | None = None,
) -> Sequence[CourseRow]:
    clauses: list[str] = []
    params: list[Any] = []
    if teacher_id:
        clauses.append("c.teacher_id = %s::uuid")
        params.append(teacher_id)
    if search:
        pattern = f"%{search}%"
        clauses.append("(c.title ilike %s or c.slug ilike %s)")
        params.extend([pattern, pattern])

    where_sql = f"where {' and '.join(clauses)}" if clauses else ""
    limit_sql = "limit %s" if limit is not None else ""
    if limit is not None:
        params.append(int(limit))

    query = f"""
        select
            {_COURSE_COLUMNS},
            cpc.description
        from app.courses as c
        join app.course_public_content as cpc
          on cpc.course_id = c.id
        {where_sql}
        order by c.slug asc
        {limit_sql}
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_studio_courses(
    *,
    teacher_id: str | None = None,
    limit: int | None = None,
    search: str | None = None,
) -> Sequence[CourseRow]:
    clauses: list[str] = []
    params: list[Any] = []
    if teacher_id:
        clauses.append("c.teacher_id = %s::uuid")
        params.append(teacher_id)
    if search:
        pattern = f"%{search}%"
        clauses.append("(c.title ilike %s or c.slug ilike %s)")
        params.extend([pattern, pattern])

    where_sql = f"where {' and '.join(clauses)}" if clauses else ""
    limit_sql = "limit %s" if limit is not None else ""
    if limit is not None:
        params.append(int(limit))

    query = f"""
        select {_STUDIO_COURSE_COLUMNS}
        from app.courses as c
        {where_sql}
        order by c.slug asc
        {limit_sql}
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


def _public_discoverable_course_sql(alias: str) -> str:
    return f"""
    {alias}.content_ready is true
    and (
      {alias}.sellable is true
      or (
        {alias}.sellable is false
        and coalesce({alias}.price_amount_cents, 0) <= 0
      )
    )
"""


_PUBLIC_DISCOVERABLE_COURSE_SQL = _public_discoverable_course_sql("c")

_PUBLIC_DISCOVERY_ORDER_BY_SLUG_SQL = "cds.slug asc"

_PUBLIC_DISCOVERY_FAMILY_HAS_PREMIUM_SQL = f"""
        exists (
          select 1
          from app.courses as premium_sibling
          where premium_sibling.course_group_id = cds.course_group_id
            and premium_sibling.required_enrollment_source =
              'purchase'::app.course_enrollment_source
            and premium_sibling.visibility = 'public'::app.course_visibility
            and {_public_discoverable_course_sql("premium_sibling")}
        )
"""

_PUBLIC_DISCOVERY_CATALOG_TIER_SQL = f"""
        case
          when cds.required_enrollment_source =
            'intro'::app.course_enrollment_source
            and {_PUBLIC_DISCOVERY_FAMILY_HAS_PREMIUM_SQL} then 0
          when cds.required_enrollment_source =
            'intro'::app.course_enrollment_source then 1
          when cds.required_enrollment_source =
            'purchase'::app.course_enrollment_source then 2
          else 3
        end
"""

_PUBLIC_DISCOVERY_CATALOG_ORDER_SQL = f"""
        {_PUBLIC_DISCOVERY_CATALOG_TIER_SQL} asc,
        row_number() over (
          partition by
            {_PUBLIC_DISCOVERY_CATALOG_TIER_SQL},
            c.teacher_id
          order by cds.slug asc, cds.id asc
        ) asc,
        cds.slug asc,
        cds.id asc
"""


async def list_public_courses(
    *,
    search: str | None = None,
    limit: int | None = None,
) -> Sequence[CourseRow]:
    clauses = [
        "c.visibility = 'public'::app.course_visibility",
        _PUBLIC_DISCOVERABLE_COURSE_SQL,
    ]
    params: list[Any] = []
    if search:
        pattern = f"%{search}%"
        clauses.append("(c.title ilike %s or c.slug ilike %s)")
        params.extend([pattern, pattern])

    where_sql = f"where {' and '.join(clauses)}"
    limit_sql = "limit %s" if limit is not None else ""
    if limit is not None:
        params.append(int(limit))

    query = f"""
        select {_COURSE_COLUMNS}
        from app.courses as c
        {where_sql}
        order by c.slug asc
        {limit_sql}
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_public_course_discovery(
    *,
    search: str | None = None,
    limit: int | None = None,
    group_position: int | None = None,
    required_enrollment_source: str | None = None,
    order_mode: str = "slug",
    teacher_id: str | None = None,
) -> Sequence[CourseRow]:
    return await _list_public_course_discovery_rows(
        search=search,
        limit=limit,
        group_position=group_position,
        required_enrollment_source=required_enrollment_source,
        order_mode=order_mode,
        teacher_id=teacher_id,
        columns=_PUBLIC_DISCOVERY_COLUMNS,
    )


async def list_home_intro_selection_candidates() -> Sequence[CourseRow]:
    """The same public discovery set, narrowed to the facts Home consumes.

    Keep the discovery joins and readiness predicate in one implementation:
    Home must not offer a course the catalog would hide. The source filter
    moves the existing Python intro filter into that same query.
    """
    return await _list_public_course_discovery_rows(
        required_enrollment_source="intro",
        columns="""
            cds.id, cds.slug, cds.title, c.teacher_id,
            cds.required_enrollment_source::text as required_enrollment_source
        """,
    )


async def _list_public_course_discovery_rows(
    *,
    columns: str,
    search: str | None = None,
    limit: int | None = None,
    group_position: int | None = None,
    required_enrollment_source: str | None = None,
    order_mode: str = "slug",
    teacher_id: str | None = None,
) -> Sequence[CourseRow]:
    clauses: list[str] = []
    params: list[Any] = []
    if teacher_id:
        clauses.append("c.teacher_id = %s::uuid")
        params.append(str(teacher_id))
    if search:
        pattern = f"%{search}%"
        clauses.append("(cds.title ilike %s or cds.slug ilike %s)")
        params.extend([pattern, pattern])
    if group_position is not None:
        clauses.append("cds.group_position = %s")
        params.append(int(group_position))
    if required_enrollment_source is not None:
        clauses.append(
            "cds.required_enrollment_source = %s::app.course_enrollment_source"
        )
        params.append(str(required_enrollment_source))

    limit_sql = "limit %s" if limit is not None else ""
    if limit is not None:
        params.append(int(limit))

    if order_mode == "catalog":
        order_sql = _PUBLIC_DISCOVERY_CATALOG_ORDER_SQL
    elif order_mode == "slug":
        order_sql = _PUBLIC_DISCOVERY_ORDER_BY_SLUG_SQL
    else:
        raise ValueError(
            f"Unsupported public course discovery order mode: {order_mode}"
        )

    query = f"""
        select {columns}
        from app.course_discovery_surface as cds
        join app.courses as c
          on c.id = cds.id
        join app.course_families as cf
          on cf.id = cds.course_group_id
        left join app.profiles as p
          on p.user_id = c.teacher_id
        join app.course_public_content as cpc
          on cpc.course_id = cds.id
        where {_PUBLIC_DISCOVERABLE_COURSE_SQL}
        {"and " + " and ".join(clauses) if clauses else ""}
        order by {order_sql}
        {limit_sql}
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_lesson_structure_surface(course_id: str) -> Sequence[LessonRow]:
    query = """
        select
            lss.id,
            lss.course_id,
            lss.lesson_title,
            lss.position
        from app.lesson_structure_surface as lss
        where lss.course_id = %s::uuid
        order by lss.position asc, lss.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_course_entry_lessons_for_courses(
    course_ids: Sequence[str],
    *,
    user_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, list[LessonRow]]:
    ids = _unique_id_list(course_ids)
    if not ids:
        return {}

    completion_join = ""
    completion_columns = "null::timestamptz as completed_at"
    identity_join = ""
    identity_columns = "false as identity_access_granted"
    lesson_release_join = ""
    lesson_release_columns = "null::timestamptz as lesson_release_unlock_at"
    params: list[Any]
    if user_id:
        completion_join = """
        left join app.lesson_completions as lc
          on lc.lesson_id = lss.id
         and lc.course_id = lss.course_id
         and lc.user_id = %s::uuid
        """
        completion_columns = "lc.completed_at"
        identity_join = """
        left join app.enrollment_lesson_access as ela
          on ela.lesson_id = lss.id
         and ela.course_id = lss.course_id
         and ela.user_id = %s::uuid
        """
        identity_columns = "ela.lesson_id is not null as identity_access_granted"
        lesson_release_join = f"""
        left join app.course_enrollments as ce
          on ce.course_id = lss.course_id
         and ce.user_id = %s::uuid
         and {_COURSE_ACCESS_ENROLLMENT_SOURCE_PREDICATE}
        left join app.course_custom_drip_lesson_offsets as lesson_release_offsets
          on lesson_release_offsets.course_id = lss.course_id
         and lesson_release_offsets.lesson_id = lss.id
        """
        lesson_release_columns = """
            case
                when ce.id is null
                  or ce.drip_started_at is null
                  or ela.lesson_id is not null
                  then null::timestamptz
                when app.resolve_course_drip_mode(lss.course_id) =
                  'legacy_uniform_drip'
                  and c.drip_interval_days is not null
                  and c.drip_interval_days > 0
                  then ce.drip_started_at
                    + make_interval(
                        days => (
                          (
                            row_number() over (
                              partition by lss.course_id
                              order by l.position asc, l.id asc
                            )
                          )::integer - 1
                        ) * c.drip_interval_days
                      )
                when app.resolve_course_drip_mode(lss.course_id) =
                  'custom_lesson_offsets'
                  and lesson_release_offsets.lesson_id is not null
                  then ce.drip_started_at
                    + make_interval(
                        days => lesson_release_offsets.unlock_offset_days
                      )
                else null::timestamptz
            end as lesson_release_unlock_at
        """
        params = [user_id, user_id, user_id, ids]
    else:
        params = [ids]

    query = """
        select
            l.id::text as id,
            l.course_id::text as course_id,
            l.lesson_title,
            l.position,
            l.created_at,
            {completion_columns},
            {identity_columns},
            {lesson_release_columns}
        from app.lesson_structure_surface as lss
        join app.lessons as l
          on l.id = lss.id
        join app.courses as c
          on c.id = lss.course_id
        {completion_join}
        {identity_join}
        {lesson_release_join}
        where lss.course_id = any(%s::uuid[])
        order by lss.course_id, l.position asc, l.id asc
    """.format(
        completion_columns=completion_columns,
        identity_columns=identity_columns,
        lesson_release_columns=lesson_release_columns,
        completion_join=completion_join,
        identity_join=identity_join,
        lesson_release_join=lesson_release_join,
    )

    async def _execute(active_conn: Any) -> dict[str, list[LessonRow]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
        grouped: dict[str, list[LessonRow]] = {course_id: [] for course_id in ids}
        for row in rows:
            lesson = dict(row)
            grouped.setdefault(str(lesson["course_id"]), []).append(lesson)
        return grouped

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_course_entry_lessons(
    course_id: str,
    *,
    user_id: str | None = None,
    conn: Any | None = None,
) -> Sequence[LessonRow]:
    grouped = await list_course_entry_lessons_for_courses(
        [course_id],
        user_id=user_id,
        conn=conn,
    )
    return grouped.get(str(course_id).strip(), [])


async def get_course_access_lesson_release(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> LessonRow | None:
    query = f"""
        with ordered_lessons as (
            select
                l.id,
                l.course_id,
                l.lesson_title,
                l.position,
                row_number() over (
                    order by l.position asc, l.id asc
                )::integer as order_index
            from app.lessons as l
            where l.course_id = %s::uuid
              and l.retired = false
        ),
        target_lesson as (
            select *
            from ordered_lessons
            where id = %s::uuid
            limit 1
        ),
        course_enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.drip_started_at,
                c.drip_interval_days,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and ce.course_id = %s::uuid
              and {_COURSE_ACCESS_ENROLLMENT_SOURCE_PREDICATE}
            order by ce.granted_at desc, ce.id desc
            limit 1
        )
        select
            tl.course_id::text as course_id,
            ce.id::text as enrollment_id,
            tl.id::text as lesson_id,
            tl.lesson_title,
            tl.position as lesson_position,
            ela.lesson_id is not null as identity_access_granted,
            case
                when ce.id is null
                  or ce.drip_started_at is null
                  or ela.lesson_id is not null
                  then null::timestamptz
                when ce.drip_mode = 'legacy_uniform_drip'
                  and ce.drip_interval_days is not null
                  and ce.drip_interval_days > 0
                  then ce.drip_started_at
                    + make_interval(
                        days => (
                          (tl.order_index - 1) * ce.drip_interval_days
                        )::integer
                      )
                when ce.drip_mode = 'custom_lesson_offsets'
                  and offsets.lesson_id is not null
                  then ce.drip_started_at
                    + make_interval(days => offsets.unlock_offset_days)
                else null::timestamptz
            end as lesson_release_unlock_at
        from target_lesson as tl
        left join course_enrollment as ce
          on true
        left join app.course_custom_drip_lesson_offsets as offsets
          on offsets.course_id = tl.course_id
         and offsets.lesson_id = tl.id
        left join app.enrollment_lesson_access as ela
          on ela.user_id = ce.user_id
         and ela.course_id = tl.course_id
         and ela.lesson_id = tl.id
        limit 1
    """

    async def _execute(active_conn: Any) -> LessonRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id, lesson_id, user_id, course_id))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_public_course_detail_rows(
    *,
    course_id: str | None = None,
    slug: str | None = None,
) -> Sequence[dict[str, Any]]:
    if not course_id and not slug:
        raise ValueError("course_id or slug is required")

    clauses: list[str] = []
    params: list[Any] = []
    if course_id:
        clauses.append("cd.id = %s::uuid")
        params.append(course_id)
    if slug:
        clauses.append("cd.slug = %s")
        params.append(slug)

    query = f"""
        select
            cd.id,
            cd.slug,
            cd.title,
            c.teacher_id,
            nullif(btrim(p.display_name), '') as teacher_display_name,
            jsonb_build_object(
                'id', cf.id::text,
                'name', cf.name
            ) as family,
            cd.course_group_id,
            cd.group_position,
            cd.cover_media_id,
            cd.price_amount_cents,
            cd.drip_enabled,
            cd.drip_interval_days,
            cd.required_enrollment_source::text as required_enrollment_source,
            c.sellable,
            cpc.description,
            cd.lesson_id,
            cd.lesson_title,
            cd.lesson_position
        from app.course_detail_surface as cd
        join app.courses as c
          on c.id = cd.id
        join app.course_families as cf
          on cf.id = cd.course_group_id
        left join app.profiles as p
          on p.user_id = c.teacher_id
        left join app.course_public_content as cpc
          on cpc.course_id = cd.id
        where {_PUBLIC_DISCOVERABLE_COURSE_SQL}
          and {" and ".join(clauses)}
        order by cd.lesson_position asc nulls last, cd.lesson_id asc nulls last
    """

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    result = [dict(row) for row in rows]
    for row in result:
        _require_course_public_content_description(row)
    return result


async def create_course(payload: dict[str, Any]) -> CourseRow:
    course_id = str(payload.get("id") or uuid4())
    course_group_id = str(payload["course_group_id"])
    query = """
        insert into app.courses (
            id,
            teacher_id,
            title,
            slug,
            course_group_id,
            group_position,
            required_enrollment_source,
            price_amount_cents,
            drip_enabled,
            drip_interval_days,
            cover_media_id
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s::uuid,
            %s,
            %s::app.course_enrollment_source,
            %s,
            %s,
            %s,
            %s::uuid
        )
            returning id
    """
    public_content_query = """
        insert into app.course_public_content (
            course_id,
            short_description,
            description
        )
        values (
            %s::uuid,
            %s,
            ''
        )
        on conflict (course_id) do nothing
    """
    try:
        async with pool.connection() as conn:  # type: ignore
            from . import assessment_reviews

            await assessment_reviews.reserve_source_change(
                conn=conn, family_ids=[course_group_id], subject_ids=[str(payload["teacher_id"])]
            )
            active = await course_achievements.lock_protocol(conn=conn)
            async with conn.cursor() as cur:
                await cur.execute("select app.assessment_lock_protocol()")
                await cur.execute(
                    "select user_id from app.auth_subjects where user_id=%s::uuid "
                    + ("for update" if active else "for share"),
                    (str(payload["teacher_id"]),),
                )
            await _reserve_course_family_references(conn, (course_group_id,))
            await _prepare_course_family_mutation(
                conn, [course_group_id], course_ids=[course_id], subject_ids=[str(payload["teacher_id"])],
            )
            await _acquire_course_family_locks(conn, (course_group_id,))
            await _lock_assessment_family_protocols(conn, (course_group_id,))
            append_group_position = await _get_course_family_append_position(
                conn,
                course_group_id,
            )
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    query,
                    (
                        course_id,
                        str(payload["teacher_id"]),
                        payload["title"],
                        payload["slug"],
                        course_group_id,
                        append_group_position,
                        payload.get("required_enrollment_source"),
                        payload.get("price_amount_cents"),
                        payload["drip_enabled"],
                        payload["drip_interval_days"],
                        str(payload["cover_media_id"])
                        if payload.get("cover_media_id")
                        else None,
                    ),
                )
                await cur.fetchone()
                await cur.execute(
                    public_content_query,
                    (course_id, _COURSE_PUBLIC_CONTENT_SHORT_DESCRIPTION_COMPAT),
                )
                await _finish_review_source_change(conn, [course_group_id], "create_course:" + course_id)
                await conn.commit()
        row = await get_course(course_id=course_id)
    except PsycopgError as exc:
        context = _course_create_db_log_context(payload, exc)
        logger.exception("Course create database error", extra=context)
        raise CourseCreateDatabaseError(
            title=context["course_create_title"],
            slug=context["course_create_slug"],
            cause=exc,
        ) from exc
    if row is None:
        raise RuntimeError("created course was not returned")
    return row


async def update_course(
    course_id: str, patch: dict[str, Any],
) -> CourseRow | None:
    async with pool.connection() as conn:  # type: ignore
        requested_group_position = (
            int(patch["group_position"])
            if "group_position" in patch and patch["group_position"] is not None
            else None
        )
        locked_row = await _lock_course_family_transition(
            conn, course_id,
            lock_sibling_rows="group_position" in patch,
        )
        if locked_row is None:
            return None

        current_course_group_id = str(locked_row["course_group_id"])
        if "course_group_id" in patch:
            try:
                requested_course_group_id = str(UUID(str(patch["course_group_id"])))
            except (ValueError, TypeError, AttributeError):
                requested_course_group_id = None
            if requested_course_group_id != current_course_group_id:
                raise ValueError("course_group_id is immutable after course creation")

        current_group_position = int(locked_row["group_position"])
        transition_applied = False

        if (
            requested_group_position is not None
            and requested_group_position != current_group_position
        ):
            await _reorder_course_within_family(
                conn,
                course_id=course_id,
                course_group_id=current_course_group_id,
                current_position=current_group_position,
                new_position=requested_group_position,
            )
            transition_applied = True

        metadata_patch = {
            key: value
            for key, value in patch.items()
            if key not in {"course_group_id", "group_position"}
        }
        await _apply_course_metadata_patch(
            conn,
            course_id=course_id,
            patch=metadata_patch,
        )

        if transition_applied or metadata_patch:
            await _finish_review_source_change(conn, [current_course_group_id], "update_course:" + course_id)
            await conn.commit()
        else:
            await conn.rollback()

    row = await get_course(course_id=course_id)
    if row is None:
        return None
    return row


async def update_course_stripe_mapping(
    course_id: str,
    *,
    stripe_product_id: str,
    active_stripe_price_id: str,
) -> CourseRow | None:
    query = """
        update app.courses
        set stripe_product_id = %s,
            active_stripe_price_id = %s
        where id = %s::uuid
        returning id
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    stripe_product_id,
                    active_stripe_price_id,
                    course_id,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        return None
    return await get_course(course_id=course_id)


async def publish_course_state(
    course_id: str,
    *,
    stripe_product_id: str | None,
    active_stripe_price_id: str | None,
    requires_monetization: bool,
) -> CourseRow | None:
    query = """
        update app.courses
        set content_ready = true,
            visibility = 'public'::app.course_visibility,
            stripe_product_id = %s,
            active_stripe_price_id = %s,
            required_enrollment_source = case
                when %s then 'purchase'::app.course_enrollment_source
                else 'intro'::app.course_enrollment_source
            end,
            sellable = %s
        where id = %s::uuid
        returning id
    """
    async with pool.connection() as conn:  # type: ignore
        source_course = await _lock_course_family_transition(conn, course_id)
        if source_course is None:
            return None
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    stripe_product_id,
                    active_stripe_price_id,
                    requires_monetization,
                    requires_monetization,
                    course_id,
                ),
            )
            row = await cur.fetchone()
            await _finish_review_source_change(
                conn, [str(source_course["course_group_id"])], "publish_course:" + course_id
            )
            await conn.commit()
    if row is None:
        return None
    return await get_course(course_id=course_id)


async def set_intro_course_to_draft_state(
    course_id: str,
    *,
    teacher_id: str,
    request_id: str,
    operation_id: str | None = None,
    conn: Any | None = None,
) -> StudioCourseSetDraftResult | None:
    normalized_course_id = str(course_id or "").strip()
    normalized_teacher_id = str(teacher_id or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_operation_id = str(operation_id or "").strip()
    if not normalized_operation_id:
        normalized_operation_id = (
            f"course_set_draft:{normalized_course_id}:{normalized_request_id}"
        )

    query = """
        with target as (
            select
                c.id::text as course_id,
                c.visibility::text as previous_visibility
            from app.courses as c
            where c.id = %s::uuid
              and c.teacher_id = %s::uuid
              and c.required_enrollment_source = 'intro'::app.course_enrollment_source
              and c.sellable = false
            for update
        ),
        updated as (
            update app.courses as c
            set visibility = 'draft'::app.course_visibility
            from target
            where c.id = target.course_id::uuid
              and target.previous_visibility <> 'draft'
            returning
                c.id::text as course_id,
                c.visibility::text as visibility
        )
        select
            target.course_id,
            coalesce(updated.visibility, target.previous_visibility) as visibility,
            case
                when target.previous_visibility = 'draft' then 'already_draft'
                else 'drafted'
            end as phase,
            true as idempotent_success
        from target
        left join updated
          on updated.course_id = target.course_id
    """

    async def _execute(active_conn: Any) -> StudioCourseSetDraftResult | None:
        source_course = await _lock_course_family_transition(active_conn, normalized_course_id)
        if source_course is None:
            return None
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_course_id, normalized_teacher_id))
            row = await cur.fetchone()
        if row is None:
            return None
        await _finish_review_source_change(
            active_conn, [str(source_course["course_group_id"])], "draft_course:" + normalized_course_id
        )
        return StudioCourseSetDraftResult(
            operation="course_set_draft",
            request_id=normalized_request_id,
            operation_id=normalized_operation_id,
            course_id=row["course_id"],
            phase=row["phase"],
            visibility=row["visibility"],
            notification_count=0,
            idempotent_success=bool(row["idempotent_success"]),
        )

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def get_course_sellability_subject(course_id: str) -> dict[str, Any] | None:
    query = """
        select
            c.id,
            c.teacher_id,
            c.group_position,
            c.visibility,
            c.content_ready,
            c.price_amount_cents,
            c.stripe_product_id,
            c.active_stripe_price_id,
            c.sellable,
            c.required_enrollment_source::text as required_enrollment_source
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def update_course_sellability(
    course_id: str,
    *,
    sellable: bool,
) -> CourseRow | None:
    query = """
        update app.courses
        set sellable = %s
        where id = %s::uuid
        returning id
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (sellable, course_id))
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        return None
    return await get_course(course_id=course_id)


async def _course_destructive_delete_blocker(
    course_id: str,
    *,
    conn: Any,
) -> str | None:
    query = """
        select
            exists (
                select 1
                from app.course_enrollments as ce
                where ce.course_id = c.id
            ) as has_course_enrollments,
            exists (
                select 1
                from app.lesson_completions as lc
                where lc.course_id = c.id
            ) as has_lesson_completions,
            exists (
                select 1
                from app.lessons as l
                join app.lesson_media as lm
                  on lm.lesson_id = l.id
                where l.course_id = c.id
            ) as has_lesson_media,
            exists (
                select 1
                from app.lessons as l
                join app.lesson_exercises as e
                  on e.lesson_id = l.id
                where l.course_id = c.id
            ) as has_lesson_exercises,
            exists (
                select 1
                from app.lessons as l
                join app.lesson_exercises as e
                  on e.lesson_id = l.id
                join app.lesson_exercise_media as em
                  on em.exercise_id = e.id
                where l.course_id = c.id
            ) as has_lesson_exercise_media,
            (
                c.visibility = 'public'::app.course_visibility
                or c.content_ready is true
            ) as has_public_learner_facing_state
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (course_id,))
        row = await cur.fetchone()
    if row is None:
        return None
    for column, reason_code in (
        ("has_course_enrollments", "course_enrollment_exists"),
        ("has_lesson_completions", "lesson_completion_exists"),
        ("has_lesson_media", "lesson_media_exists"),
        ("has_lesson_exercises", "lesson_exercise_exists"),
        ("has_lesson_exercise_media", "lesson_exercise_media_exists"),
        ("has_public_learner_facing_state", "public_learner_facing_state_exists"),
    ):
        if bool(row.get(column)):
            return reason_code
    return None


async def delete_course(course_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        current_row = await _lock_course_family_transition(
            conn, course_id, lock_sibling_rows=True, lock_lesson_rows=True,
        )
        if current_row is None:
            return False
        blocker = await _course_destructive_delete_blocker(course_id, conn=conn)
        if blocker is not None:
            await conn.rollback()
            raise DestructiveDeleteBlockedError(
                target="course",
                target_id=course_id,
                course_id=course_id,
                reason_code=blocker,
            )
        review_family_ids = current_row["_source_family_ids"]
        lesson_ids = await (
            await conn.execute("select id from app.lessons where course_id=%s::uuid order by id", (course_id,))
        ).fetchall()
        for lesson in lesson_ids:
            await _retire_lesson_before_removal(conn, str(lesson[0]), review_family_ids)
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                with deleted as (
                    delete from app.courses
                    where id = %s::uuid
                    returning course_group_id, group_position
                ),
                shifted as (
                    update app.courses as c
                       set group_position = c.group_position - 1
                      from deleted
                     where c.course_group_id = deleted.course_group_id
                       and c.group_position > deleted.group_position
                    returning c.id
                )
                select exists(select 1 from deleted)
                """,
                (course_id,),
            )
            row = await cur.fetchone()
        await _finish_review_source_change(conn, review_family_ids, "delete_course:" + course_id)
        await conn.commit()
    return bool(row[0]) if row else False


async def is_course_owner(course_id: str, teacher_id: str) -> bool:
    query = """
        select 1
        from app.courses as c
        where c.id = %s::uuid
          and c.teacher_id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id, teacher_id))
            return await cur.fetchone() is not None


async def list_course_ownership_rows(
    course_ids: Sequence[str],
) -> Sequence[dict[str, Any]]:
    normalized_ids = [str(course_id or "").strip() for course_id in course_ids]
    exact_ids = [course_id for course_id in normalized_ids if course_id]
    if not exact_ids:
        return []

    query = """
        select
            c.id,
            c.teacher_id
        from app.courses as c
        where c.id = any(%s::uuid[])
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exact_ids,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_course_public_content(course_id: str) -> dict[str, Any]:
    query = """
        select
            c.id as course_id,
            cpc.description
        from app.courses as c
        left join app.course_public_content as cpc
          on cpc.course_id = c.id
        where c.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
    if row is None:
        raise LookupError("course not found")
    result = dict(row)
    _require_course_public_content_description(result)
    return result


async def upsert_course_public_content(
    course_id: str,
    *,
    description: str,
) -> dict[str, Any]:
    normalized_description = str(description)
    query = """
        insert into app.course_public_content (
            course_id,
            short_description,
            description
        )
        values (
            %s::uuid,
            %s,
            %s
        )
        on conflict (course_id) do update
        set description = excluded.description
        returning
            course_id,
            description
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    course_id,
                    _COURSE_PUBLIC_CONTENT_SHORT_DESCRIPTION_COMPAT,
                    normalized_description,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise CoursePublicContentInvariantError(course_id)
    return dict(row)


async def list_my_courses(user_id: str) -> Sequence[CourseRow]:
    query = f"""
        select distinct on (c.id)
            {_COURSE_COLUMNS},
            jsonb_build_object(
                'id', cf.id::text,
                'name', cf.name
            ) as family,
            cpc.description
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        join app.course_families as cf
          on cf.id = c.course_group_id
        join app.course_public_content as cpc
          on cpc.course_id = c.id
        where ce.user_id = %s
          and c.visibility = 'public'::app.course_visibility
        order by c.id, ce.granted_at desc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_home_entry_ongoing_course_rows(
    *,
    user_id: str,
    limit: int | None = 2,
    conn: Any | None = None,
) -> Sequence[CourseRow]:
    normalized_limit = max(0, int(limit)) if limit is not None else None
    if normalized_limit == 0:
        return []
    limit_sql = "limit %s" if normalized_limit is not None else ""

    query = f"""
        with candidate_enrollments as (
            select
                ce.id as enrollment_id,
                ce.user_id,
                ce.course_id,
                ce.granted_at,
                ce.current_unlock_position,

                -- next-step orb is derived from THIS read and the navigation
                -- state the home service already computes per row, so the
                -- three facts it needs to tell her own explicit intro course
                -- apart from an auto (reach_only) row or a purchase ride along
                -- here instead of costing a second read.
                ce.enrollment_origin,
                ce.source,
                c.required_enrollment_source,
                c.slug,
                c.title,
                c.group_position,
                c.cover_media_id
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and {_COURSE_ACCESS_ENROLLMENT_SOURCE_PREDICATE}
              and c.visibility = 'public'::app.course_visibility
              and c.content_ready is true
              -- steg 7a (spec §2.3): an ENDED intro course leaves the home
              -- screen's ongoing list the moment THE derivation (V2_0146)
              -- says so — the surface must stop inviting her back into a
              -- course that has taken slut. Non-intro rows are untouched.
              and (
                c.required_enrollment_source
                    <> 'intro'::app.course_enrollment_source
                or (select s.ended_at
                      from app.intro_enrollment_end_state(
                          ce.user_id, ce.course_id
                      ) s
                   ) is null
              )
        ),
        lesson_counts as (
            select
                ce.course_id,
                count(l.id)::integer as total_lesson_count,
                count(ela.lesson_id)::integer as available_lesson_count,
                -- Count lessons in course order for the learner's progress label.
                array_agg(l.id::text order by l.position asc, l.id asc)
                    as lesson_ids_in_order
            from candidate_enrollments as ce
            join app.lessons as l
              on l.course_id = ce.course_id
             and l.created_at <= ce.granted_at
             and l.retired = false
            left join app.enrollment_lesson_access as ela
              on ela.user_id = ce.user_id
             and ela.course_id = ce.course_id
             and ela.lesson_id = l.id
            group by ce.course_id
        ),
        completion_counts as (
            select
                ce.course_id,
                count(lc.id)::integer as completed_lesson_count,
                max(lc.completed_at) as last_activity_at
            from candidate_enrollments as ce
            join app.lessons as l
              on l.course_id = ce.course_id
             and l.created_at <= ce.granted_at
             and l.retired = false
            left join app.lesson_completions as lc
              on lc.user_id = ce.user_id
             and lc.course_id = ce.course_id
             and lc.lesson_id = l.id
            group by ce.course_id
        )
        select
            ce.course_id::text as course_id,
            ce.enrollment_id::text as enrollment_id,
            ce.granted_at,
            ce.enrollment_origin::text as enrollment_origin,
            ce.source::text as source,
            ce.required_enrollment_source::text as required_enrollment_source,
            ce.slug,
            ce.title,
            ce.cover_media_id::text as cover_media_id,
            ce.group_position,
            lc.total_lesson_count,
            lc.available_lesson_count,
            lc.lesson_ids_in_order,
            cc.completed_lesson_count,
            cc.last_activity_at,
            coalesce(cc.last_activity_at, ce.granted_at) as activity_sort_at
        from candidate_enrollments as ce
        join lesson_counts as lc
          on lc.course_id = ce.course_id
        join completion_counts as cc
          on cc.course_id = ce.course_id
        where lc.total_lesson_count > 0
          and lc.available_lesson_count > 0
          and cc.completed_lesson_count < lc.total_lesson_count
        order by
            coalesce(cc.last_activity_at, ce.granted_at) desc,
            cc.completed_lesson_count desc,
            ce.group_position asc,
            ce.course_id asc
        {limit_sql}
    """

    async def _execute(active_conn: Any) -> list[CourseRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            params: list[Any] = [user_id]
            if normalized_limit is not None:
                params.append(normalized_limit)
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_home_entry_next_lesson_release_rows(
    *,
    user_id: str,
    window_start_at: Any,
    limit: int = 1,
    conn: Any | None = None,
) -> Sequence[CourseRow]:
    normalized_limit = min(1, max(0, int(limit)))
    if normalized_limit == 0:
        return []
    del window_start_at

    query = """
        with intro_enrollments as (
            select
                ce.id::text as enrollment_id,
                ce.user_id,
                ce.course_id,
                ce.granted_at,
                c.slug,
                c.title as course_title
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and c.required_enrollment_source = 'intro'::app.course_enrollment_source
              and ce.source = c.required_enrollment_source
              and c.visibility = 'public'::app.course_visibility
              and c.content_ready is true

              -- Use explicit enrollment for the next lesson prompt.
              and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
              -- An ENDED intro enrollment (THE derivation, V2_0146/V2_0149) has
              -- no next lesson: its lessons stay openable, but the course is
              -- over, so a lesson appended after the end must not reopen the
              -- orb.
              and (select s.ended_at
                     from app.intro_enrollment_end_state(ce.user_id, ce.course_id) s
                  ) is null
        ),
        active_intro_drip as (
            select
                enrollment_id,
                user_id,
                course_id,
                granted_at,
                slug,
                course_title
            from intro_enrollments
            where exists (
                select 1
                from app.lessons as l
                left join app.enrollment_lesson_access as ela
                  on ela.user_id = intro_enrollments.user_id
                 and ela.course_id = intro_enrollments.course_id
                 and ela.lesson_id = l.id
                where l.course_id = intro_enrollments.course_id
                  and l.retired = false
                  and ela.lesson_id is null
              )
            order by granted_at asc, enrollment_id asc
            limit 1
        ),
        ordered_lessons as (
            select
                aid.course_id,
                aid.slug,
                aid.course_title,
                aid.enrollment_id,
                aid.user_id,
                l.id as lesson_id,
                l.lesson_title,
                l.position as lesson_position
            from active_intro_drip as aid
            join app.lessons as l
              on l.course_id = aid.course_id
             and l.retired = false
            left join app.enrollment_lesson_access as ela
              on ela.user_id = aid.user_id
             and ela.course_id = aid.course_id
             and ela.lesson_id = l.id
            where ela.lesson_id is null
        )
        select
            course_id::text as course_id,
            enrollment_id,
            slug,
            course_title,
            lesson_id::text as lesson_id,
            lesson_title,
            lesson_position
        from ordered_lessons
        order by
            course_title asc,
            lesson_position asc,
            lesson_id asc
    """

    async def _execute(active_conn: Any) -> list[CourseRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (user_id,),
            )
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


_HOME_ENTRY_START_ENROLLMENT_ROWS_LIMIT = 5


async def list_home_entry_start_enrollment_rows(
    *,
    user_id: str,
    limit: int = _HOME_ENTRY_START_ENROLLMENT_ROWS_LIMIT,
    conn: Any | None = None,
) -> Sequence[CourseRow]:
    normalized_limit = max(1, int(limit))
    query = """
        with explicit_enrollments as (
            select
                ce.id::text as enrollment_id,
                ce.user_id::text as user_id,
                ce.course_id::text as course_id,
                ce.source::text as source,
                ce.enrollment_origin::text as enrollment_origin,
                ce.granted_at,
                c.slug,
                c.title,
                c.required_enrollment_source::text as required_enrollment_source,
                (
                    c.required_enrollment_source
                        = 'intro'::app.course_enrollment_source
                    and ce.source = c.required_enrollment_source
                    and (select s.ended_at
                           from app.intro_enrollment_end_state(
                               ce.user_id, ce.course_id
                           ) s
                        ) is null
                ) as own_intro_igang,
                row_number() over (
                    order by ce.granted_at desc, ce.id desc
                ) as recency_rank
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
        )
        select
            enrollment_id,
            user_id,
            course_id,
            source,
            enrollment_origin,
            granted_at,
            slug,
            title,
            required_enrollment_source,
            own_intro_igang
        from explicit_enrollments
        where own_intro_igang
           or recency_rank = 1
        order by
            own_intro_igang desc,
            granted_at desc,
            enrollment_id desc
        limit %s
    """

    async def _execute(active_conn: Any) -> Sequence[CourseRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, normalized_limit))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_home_entry_latest_enrollment_row(
    *,
    user_id: str,
    conn: Any | None = None,
) -> CourseRow | None:
    """Return the first enrollment the home entry chip would try, preferring an active explicit introductory enrollment."""
    rows = await list_home_entry_start_enrollment_rows(
        user_id=user_id,
        limit=1,
        conn=conn,
    )
    return rows[0] if rows else None


# A-03, written once in Python as it is written once in SQL: a selectable
# intro course is public, content-ready, classified intro by the persisted
# required_enrollment_source, and holds at least one unretired lesson. The
# lesson condition is not decoration — the gate refuses a lessonless intro
# course, and app.intro_enrollment_end_state ends an enrollment in a course
# with no unretired lesson AT GRANT, so an auto-enrollment into one would be
# over the moment it was written.
_SELECTABLE_INTRO_COURSE_PREDICATE = """
    c.visibility = 'public'::app.course_visibility
    and c.content_ready is true
    and c.required_enrollment_source = 'intro'::app.course_enrollment_source
    and exists (
        select 1 from app.lessons as l
        where l.course_id = c.id and l.retired = false
    )
"""


async def list_qualified_intro_teacher_picks(
    *,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = f"""
        select distinct on (c.teacher_id)
            c.teacher_id::text as teacher_id,
            c.id::text as course_id,
            c.slug as course_slug,
            c.title as course_title
        from app.courses as c
        where {_SELECTABLE_INTRO_COURSE_PREDICATE}
        order by c.teacher_id, c.created_at asc, c.id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            return [dict(row) for row in await cur.fetchall()]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_learner_intro_teacher_ids(
    *,
    user_id: str | UUID,
    conn: Any | None = None,
) -> list[str]:
    normalized = str(UUID(str(user_id).strip()))
    query = """
        select distinct c.teacher_id::text as teacher_id
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        where ce.user_id = %s::uuid
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
    """

    async def _execute(active_conn: Any) -> list[str]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized,))
            return [str(row["teacher_id"]) for row in await cur.fetchall()]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_learner_intro_course_ids(
    *,
    user_id: str | UUID,
    conn: Any | None = None,
) -> list[str]:
    """Intro courses this learner holds in ANY origin — the three reach_only
    auto-enrollments included. Used to keep a course she already has out of
    the "choose a new intro course" list; the selection LOCK is the
    explicit-only read model and is not answered here."""
    normalized = str(UUID(str(user_id).strip()))
    query = """
        select ce.course_id::text as course_id
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        where ce.user_id = %s::uuid
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
    """

    async def _execute(active_conn: Any) -> list[str]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized,))
            return [str(row["course_id"]) for row in await cur.fetchall()]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_intro_selection_progress_rows(
    *,
    user_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = """
        with runtime_clock as (
            select clock_timestamp() as evaluated_at
        )
        select
            ce.id as enrollment_id,
            ce.course_id,
            c.slug as course_slug,
            c.title as course_title,
            -- PT-01: the axis the selection verdict now turns on. The teacher
            -- of the ENROLLED course, read from app.courses.teacher_id and
            -- nowhere else (A-01). Consumers fold per teacher; this query does
            -- not fold, exactly as it does not compute the end.
            c.teacher_id::text as teacher_id,
            ce.current_unlock_position,
            coalesce(max(l.position), 0)::integer as max_lesson_position,
            -- Use the same active enrollment rule as the selection gate in slot 0147.
            (
                (select s.ended_at
                   from app.intro_enrollment_end_state(ce.user_id, ce.course_id) s
                ) is null
            ) as has_incomplete_drip,
            -- The LATEST moment the enrollment can still block selection: the
            -- timeout arm of P-06, read from app.intro_final_unlock_timeout_at
            -- (V2_0149) — THE arm, the same function the gate's derivation
            -- calls. It carries both the seven-day cap and the rounding down to
            -- the start of the day in Europe/Stockholm, so the date this row
            -- puts on the screen and the moment the gate actually opens cannot
            -- disagree. This query supplies only the INPUT: the unlock time,
            -- which is the actual grant when the final lesson is already
            -- unlocked and otherwise projected from the same drip schedule the
            -- worker follows. Opening the final lesson ends the enrollment
            -- earlier, so surfaces must present this as "senast", never as
            -- the end. Null when the projection has no inputs (no unretired
            -- lesson, drip config missing) — consumers show the lock without
            -- a date rather than inventing one.
            (
                select app.intro_final_unlock_timeout_at(
                    coalesce(
                        (select a.granted_at
                           from app.enrollment_lesson_access as a
                          where a.user_id = ce.user_id
                            and a.course_id = ce.course_id
                            and a.lesson_id = fl.id),
                        case app.resolve_course_drip_mode(ce.course_id)
                            when 'no_drip_immediate_access'
                                then ce.granted_at
                            when 'legacy_uniform_drip'
                                then ce.drip_started_at + make_interval(
                                    days => (
                                        (select count(*)::integer - 1
                                           from app.lessons as l2
                                          where l2.course_id = ce.course_id
                                            and l2.retired = false)
                                        * (select c2.drip_interval_days
                                             from app.courses as c2
                                            where c2.id = ce.course_id)
                                    )::integer
                                )
                            when 'custom_lesson_offsets'
                                then ce.drip_started_at + make_interval(
                                    days => (
                                        select o.unlock_offset_days
                                          from app.course_custom_drip_lesson_offsets as o
                                         where o.course_id = ce.course_id
                                           and o.lesson_id = fl.id
                                    )::integer
                                )
                        end
                    )
                )
                from (
                    select l3.id
                      from app.lessons as l3
                     where l3.course_id = ce.course_id
                       and l3.retired = false
                     order by l3.position desc, l3.id desc
                     limit 1
                ) as fl
            ) as selection_blocked_until_latest,
            count(l.id)::integer as lesson_count,
            count(lc.id)::integer as completed_lesson_count,
            exists (
                select 1
                from app.intro_transition_milestones as itm
                where itm.intro_enrollment_id = ce.id
                  and itm.user_id = ce.user_id
                  and itm.intro_course_id = ce.course_id
                  and itm.transition_window_started_at <= rc.evaluated_at
                  and itm.transition_window_ends_at > rc.evaluated_at
                  and itm.source_quality in (
                      'runtime_grant'::app.intro_transition_milestone_source_quality,
                      'enrollment_initial_unlock'::app.intro_transition_milestone_source_quality,
                      'operator_accepted_historical'::app.intro_transition_milestone_source_quality
                  )
            ) as has_active_transition_window
        from app.course_enrollments as ce
        cross join runtime_clock as rc
        join app.courses as c
          on c.id = ce.course_id
        left join app.lessons as l
          on l.course_id = ce.course_id
         and l.created_at <= ce.granted_at
         and l.retired = false
        left join app.lesson_completions as lc
          on lc.user_id = ce.user_id
         and lc.course_id = ce.course_id
         and lc.lesson_id = l.id
        where ce.user_id = %s::uuid
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
          -- A reach_only row (per-teacher auto-enrollment, V2_0168) was never
          -- her choice and must never appear as an active/blocking intro
          -- enrollment on this surface.
          and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
        group by
            ce.id,
            ce.course_id,
            c.slug,
            c.title,
            c.teacher_id,
            ce.current_unlock_position,
            ce.granted_at,
            rc.evaluated_at
        order by ce.granted_at asc, ce.id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_intro_selection_lock_state_rows(
    *,
    user_ids: Sequence[str | UUID],
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_user_ids = [
        str(UUID(str(user_id).strip()))
        for user_id in user_ids
        if str(user_id).strip()
    ]
    if not normalized_user_ids:
        return []

    query = """
        with input_learners as (
            select distinct input.learner_id
            from unnest(%s::uuid[]) as input(learner_id)
        ),
        runtime_clock as (
            select clock_timestamp() as evaluated_at
        ),
        -- Include each qualified teacher when evaluating available introductions.
        qualified_teachers as (
            select distinct c.teacher_id
            from app.courses as c
            where c.visibility = 'public'::app.course_visibility
              and c.content_ready is true
              and c.required_enrollment_source =
                  'intro'::app.course_enrollment_source
              and exists (
                  select 1 from app.lessons as l
                  where l.course_id = c.id and l.retired = false
              )
        ),
        progress_rows as (
            select
                il.learner_id,
                ce.id as enrollment_id,
                ce.user_id,
                ce.course_id,
                c.teacher_id,
                ce.current_unlock_position,
                coalesce(max(l.position), 0)::integer as max_lesson_position,
                exists (
                    select 1
                    from app.intro_transition_milestones as itm
                    where itm.intro_enrollment_id = ce.id
                      and itm.user_id = ce.user_id
                      and itm.intro_course_id = ce.course_id
                      and itm.transition_window_started_at <= rc.evaluated_at
                      and itm.transition_window_ends_at > rc.evaluated_at
                      and itm.source_quality in (
                          'runtime_grant'::app.intro_transition_milestone_source_quality,
                          'enrollment_initial_unlock'::app.intro_transition_milestone_source_quality,
                          'operator_accepted_historical'::app.intro_transition_milestone_source_quality
                      )
                ) as has_active_transition_window
            from input_learners as il
            cross join runtime_clock as rc
            join app.course_enrollments as ce
              on ce.user_id = il.learner_id
            join app.courses as c
              on c.id = ce.course_id
            left join app.lessons as l
              on l.course_id = ce.course_id
             and l.created_at <= ce.granted_at
             and l.retired = false
            where c.required_enrollment_source =
                'intro'::app.course_enrollment_source
              and ce.source = c.required_enrollment_source
              -- reach_only rows (V2_0168) never block and never count as her
              -- active intro course.
              and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
            group by
                il.learner_id,
                ce.id,
                ce.user_id,
                ce.course_id,
                c.teacher_id,
                ce.current_unlock_position,
                ce.granted_at,
                rc.evaluated_at
        )
        select
            il.learner_id::text as learner_id,
            (count(pr.enrollment_id) > 0) as has_progress,
            -- Reuse the enrollment end state from the eligibility check.
            coalesce(
                bool_or(
                    (select s.ended_at
                       from app.intro_enrollment_end_state(
                           pr.user_id, pr.course_id
                       ) s
                    ) is null
                ) filter (where pr.enrollment_id is not null),
                false
            ) as has_incomplete_drip,
            coalesce(
                bool_or(pr.has_active_transition_window),
                false
            ) as has_active_transition_window,
            -- The teachers that are busy for her right now, and the number of
            -- teachers there are to be busy. The verdict is folded by the
            -- consumer from these two, so that one query answers both the
            -- per-teacher question (may she start THIS course?) and the global
            -- one (is there any intro course left for her at all?).
            coalesce(
                array_agg(distinct pr.teacher_id::text) filter (
                    where pr.enrollment_id is not null
                      and (select s.ended_at
                             from app.intro_enrollment_end_state(
                                 pr.user_id, pr.course_id
                             ) s
                          ) is null
                ),
                array[]::text[]
            ) as blocking_teacher_ids,
            (select count(*) from qualified_teachers)::integer
                as qualified_teacher_count
        from input_learners as il
        left join progress_rows as pr
          on pr.learner_id = il.learner_id
        group by il.learner_id
        order by il.learner_id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_user_ids,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_intro_enrollment_end_states(
    *,
    user_id: str,
    course_ids: Sequence[str],
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    ids = _unique_id_list(course_ids)
    normalized_user_id = str(user_id or "").strip()
    if not ids or not normalized_user_id:
        return {}

    query = """
        select
            ce.course_id::text as course_id,
            s.ended_at,
            s.end_cause::text as end_cause
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        cross join lateral app.intro_enrollment_end_state(
            ce.user_id, ce.course_id
        ) as s
        where ce.user_id = %s::uuid
          and ce.course_id = any(%s::uuid[])
          and c.required_enrollment_source
              = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
          and s.ended_at is not null
    """

    async def _execute(active_conn: Any) -> dict[str, dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_user_id, ids))
            rows = await cur.fetchall()
        by_course: dict[str, dict[str, Any]] = {}
        for row in rows:
            state = dict(row)
            by_course[str(state.pop("course_id"))] = state
        return by_course

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_intro_enrollment_end_state(
    *,
    user_id: str,
    course_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    by_course = await list_intro_enrollment_end_states(
        user_id=user_id,
        course_ids=[course_id],
        conn=conn,
    )
    return by_course.get(str(course_id).strip())


async def get_active_intro_drip_state(
    user_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any]:
    query = """
        with intro_enrollments as (
            select
                ce.id,
                ce.course_id::text as active_course_id,
                c.title as active_course_title,
                ce.current_unlock_position,
                ce.drip_started_at,
                ce.granted_at,
                coalesce(max(l.position), 0)::integer as max_lesson_position
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            left join app.lessons as l
              on l.course_id = ce.course_id
             and l.created_at <= ce.granted_at
             and l.retired = false
            where ce.user_id = %s::uuid
              and c.required_enrollment_source = 'intro'::app.course_enrollment_source
              and ce.source = c.required_enrollment_source
              -- reach_only rows (per-teacher auto-enrollment) must be
              -- invisible here: they are not her choice and must not block
              -- her explicit selection of ANY intro course, including the
              -- one she is reach_only-enrolled in.
              and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
            group by
                ce.id,
                ce.course_id,
                c.title,
                ce.current_unlock_position,
                ce.drip_started_at,
                ce.granted_at
        ),
        active_intro_drip as (
            select
                active_course_id,
                active_course_title,
                current_unlock_position,
                max_lesson_position,
                drip_started_at,
                -- Derive release from the final active lesson's actual unlock time. Leave the date unset before the unlock.
                (
                    select app.intro_final_unlock_timeout_at(a.granted_at)
                      from app.enrollment_lesson_access as a
                     where a.user_id = %s::uuid
                       and a.lesson_id = (
                           select l3.id
                             from app.lessons as l3
                            where l3.course_id = intro_enrollments.active_course_id::uuid
                              and l3.retired = false
                            order by l3.position desc, l3.id desc
                            limit 1
                       )
                ) as selection_available_at
            from intro_enrollments
            -- Use the same end state as the gate and selection queries.
            where (select s.ended_at
                     from app.intro_enrollment_end_state(
                         %s::uuid, intro_enrollments.active_course_id::uuid
                     ) s
                  ) is null
            order by granted_at asc, id asc
            limit 1
        )
        select
            exists(select 1 from active_intro_drip) as is_in_any_intro_drip,
            (
                select active_course_id
                from active_intro_drip
            ) as active_course_id,
            (
                select current_unlock_position
                from active_intro_drip
            ) as current_unlock_position,
            (
                select max_lesson_position
                from active_intro_drip
            ) as max_lesson_position,
            (
                select drip_started_at
                from active_intro_drip
            ) as drip_started_at,
            (
                select active_course_title
                from active_intro_drip
            ) as active_course_title,
            (
                select selection_available_at
                from active_intro_drip
            ) as selection_available_at
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, user_id, user_id))
            row = await cur.fetchone()
        return dict(row) if row else {"is_in_any_intro_drip": False}

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_course_enrollments_for_courses(
    user_id: str,
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    ids = _unique_id_list(course_ids)
    normalized_user_id = str(user_id or "").strip()
    if not ids or not normalized_user_id:
        return {}

    query = """
        select
            ce.id,
            ce.user_id,
            ce.course_id,
            ce.source::text as source,
            ce.granted_at,
            ce.drip_started_at,
            ce.current_unlock_position,
            app.compute_enrollment_next_lesson_unlock_at(
                ce.user_id,
                ce.course_id,
                ce.drip_started_at
            ) as next_unlock_at
        from app.course_enrollments as ce
        where ce.user_id = %s
          and ce.course_id = any(%s::uuid[])
    """

    async def _execute(active_conn: Any) -> dict[str, dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_user_id, ids))
            rows = await cur.fetchall()
        return {str(row["course_id"]): dict(row) for row in rows}

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course_enrollment(
    user_id: str,
    course_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    by_course = await list_course_enrollments_for_courses(
        user_id,
        [course_id],
        conn=conn,
    )
    return by_course.get(str(course_id).strip())


async def list_course_entry_enrollments(
    user_id: str,
    course_ids: Sequence[str],
    *,
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    ids = _unique_id_list(course_ids)
    normalized_user_id = str(user_id or "").strip()
    if not ids or not normalized_user_id:
        return {}

    query = f"""
        select
            true as enrollment_exists,
            ce.course_id::text as course_id,
            ce.id::text as enrollment_id,
            ce.source::text as source,
            ce.granted_at,
            ce.drip_started_at,
            ce.current_unlock_position,
            c.required_enrollment_source::text as required_enrollment_source
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        where ce.user_id = %s::uuid
          and ce.course_id = any(%s::uuid[])
          and c.visibility = 'public'::app.course_visibility
          and {_COURSE_ACCESS_ENROLLMENT_SOURCE_PREDICATE}
    """

    async def _execute(active_conn: Any) -> dict[str, dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_user_id, ids))
            rows = await cur.fetchall()
        by_course: dict[str, dict[str, Any]] = {}
        for row in rows:
            entry = dict(row)
            # `course_id` is the batch key and was never part of the singular
            # read's payload; it is removed so both shapes are byte-identical.
            by_course[str(entry.pop("course_id"))] = entry
        return by_course

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_course_entry_enrollment(
    user_id: str,
    course_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    by_course = await list_course_entry_enrollments(
        user_id,
        [course_id],
        conn=conn,
    )
    return by_course.get(str(course_id).strip())


async def list_intro_course_enrolled_learner_ids(
    course_id: str,
    *,
    conn: Any | None = None,
) -> list[UUID]:
    query = """
        select
            ce.user_id
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        where ce.course_id = %s::uuid
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
        order by ce.granted_at asc, ce.user_id asc
    """

    async def _execute(active_conn: Any) -> list[UUID]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
        return [UUID(str(row["user_id"])) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def is_enrolled(user_id: str, course_id: str) -> bool:
    return await get_course_enrollment(user_id, course_id) is not None


async def list_course_lessons(course_id: str) -> Sequence[LessonRow]:
    query = """
        select
            l.id,
            l.lesson_title,
            l.position
        from app.lessons as l
        where l.course_id = %s
          and l.retired = false
        order by l.position asc, l.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_lesson_view_lesson_shell(
    lesson_id: str,
    *,
    learner_visible_only: bool = True,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    visibility_sql = (
        "and c.visibility = 'public'::app.course_visibility"
        if learner_visible_only
        else ""
    )
    query = """
        select
            l.id::text as id,
            l.course_id::text as course_id,
            l.lesson_title,
            l.position
        from app.lessons as l
        join app.courses as c
          on c.id = l.course_id
        where l.id = %s::uuid
          and l.retired = false
          {visibility_sql}
        limit 1
    """.format(visibility_sql=visibility_sql)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_lesson_view_navigation(
    lesson_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with target as (
            select
                l.id,
                l.course_id
            from app.lessons as l
            where l.id = %s::uuid
              and l.retired = false
            limit 1
        ),
        ordered_lessons as (
            select
                l.id,
                l.course_id,
                lag(l.id) over (
                    partition by l.course_id
                    order by l.position asc, l.id asc
                ) as previous_lesson_id,
                lead(l.id) over (
                    partition by l.course_id
                    order by l.position asc, l.id asc
                ) as next_lesson_id
            from app.lessons as l
            join target as t
              on t.course_id = l.course_id
            where l.retired = false
        )
        select
            t.id::text as lesson_id,
            t.course_id::text as course_id,
            ol.previous_lesson_id::text as previous_lesson_id,
            ol.next_lesson_id::text as next_lesson_id
        from target as t
        join ordered_lessons as ol
          on ol.id = t.id
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_lesson_content_surface_rows(
    *,
    lesson_id: str,
    user_id: str,
) -> Sequence[dict[str, Any]]:
    request_id = _current_request_id()
    started_at = perf_counter()

    def _elapsed_ms() -> float:
        return (perf_counter() - started_at) * 1000

    def _log_boundary(
        event: str,
        *,
        boundary: str,
        boundary_started_at: float | None = None,
        exception_type: str | None = None,
    ) -> None:
        elapsed_ms = _elapsed_ms()
        stage_duration_ms = (
            (perf_counter() - boundary_started_at) * 1000
            if boundary_started_at is not None
            else None
        )
        logger.info(
            "%s lesson_id=%s boundary=%s elapsed_ms=%s stage_duration_ms=%s",
            event,
            lesson_id,
            boundary,
            elapsed_ms,
            stage_duration_ms,
            extra={
                "event": event,
                "stage": _LESSON_CONTENT_SURFACE_DB_STAGE,
                "lesson_id": lesson_id,
                "request_id": request_id,
                "boundary": boundary,
                "elapsed_ms": elapsed_ms,
                "stage_duration_ms": stage_duration_ms,
                "exception_type": exception_type,
            },
        )

    async def _await_boundary(
        *,
        boundary: str,
        event_prefix: str,
        awaitable: Any,
    ) -> Any:
        boundary_started_at = perf_counter()
        _log_boundary(f"{event_prefix}_BEGIN", boundary=boundary)
        try:
            result = await awaitable
        except asyncio.CancelledError:
            _log_boundary(
                f"{event_prefix}_CANCELLED",
                boundary=boundary,
                boundary_started_at=boundary_started_at,
                exception_type="CancelledError",
            )
            raise
        except Exception as exc:
            _log_boundary(
                f"{event_prefix}_FAILED",
                boundary=boundary,
                boundary_started_at=boundary_started_at,
                exception_type=type(exc).__name__,
            )
            raise
        _log_boundary(
            f"{event_prefix}_COMPLETE",
            boundary=boundary,
            boundary_started_at=boundary_started_at,
        )
        return result

    async def _maybe_await(value: Any) -> None:
        if hasattr(value, "__await__"):
            await value

    async def _discard_active_connection(active_conn: Any, *, reason: str) -> None:
        _log_boundary(
            "LESSON_CONTENT_SURFACE_CONNECTION_DISCARD_BEGIN",
            boundary="connection_discard",
        )
        cancel = getattr(active_conn, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception as exc:
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CONNECTION_CANCEL_FAILED",
                    boundary="connection_discard",
                    exception_type=type(exc).__name__,
                )

        close = getattr(active_conn, "close", None)
        if callable(close):
            discard_started_at = perf_counter()
            try:
                await _maybe_await(close())
            except Exception as exc:
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CONNECTION_DISCARD_FAILED",
                    boundary="connection_discard",
                    boundary_started_at=discard_started_at,
                    exception_type=type(exc).__name__,
                )
                return

            _log_boundary(
                "LESSON_CONTENT_SURFACE_CONNECTION_DISCARD_COMPLETE",
                boundary="connection_discard",
                boundary_started_at=discard_started_at,
            )
            return

        _log_boundary(
            "LESSON_CONTENT_SURFACE_CONNECTION_DISCARD_UNAVAILABLE",
            boundary="connection_discard",
            exception_type=reason,
        )

    async def _drain_select_execute_task(
        task: asyncio.Task[Any],
        *,
        boundary: str,
        event_prefix: str,
    ) -> None:
        task.cancel()
        done, pending = await asyncio.wait({task}, timeout=0.25)
        for completed in done:
            try:
                completed.result()
            except asyncio.CancelledError:
                # Cancellation is expected because we just cancelled this task.
                pass
            except BaseException:
                # Log unexpected cleanup errors without masking the original exception.
                logger.warning(
                    '%s: background task raised an exception during cancellation',
                    event_prefix,
                    exc_info=True,
                )
        if pending:
            _log_boundary(
                f"{event_prefix}_TASK_PENDING_AFTER_DISCARD",
                boundary=boundary,
            )

    async def _await_select_execute_with_guard(
        *,
        active_conn: Any,
        boundary: str,
        event_prefix: str,
        awaitable: Any,
    ) -> Any:
        boundary_started_at = perf_counter()
        _log_boundary(f"{event_prefix}_BEGIN", boundary=boundary)
        _log_boundary(
            f"{event_prefix}_GUARD_ACTIVE",
            boundary=boundary,
        )
        execute_task = asyncio.create_task(awaitable)
        try:
            result = await asyncio.wait_for(
                asyncio.shield(execute_task),
                timeout=_LESSON_CONTENT_SURFACE_SELECT_EXECUTE_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            _log_boundary(
                f"{event_prefix}_TIMEOUT",
                boundary=boundary,
                boundary_started_at=boundary_started_at,
                exception_type="TimeoutError",
            )
            await _discard_active_connection(
                active_conn,
                reason=f"{boundary}_timeout",
            )
            await _drain_select_execute_task(
                execute_task,
                boundary=boundary,
                event_prefix=event_prefix,
            )
            raise
        except asyncio.CancelledError:
            _log_boundary(
                f"{event_prefix}_CANCELLED",
                boundary=boundary,
                boundary_started_at=boundary_started_at,
                exception_type="CancelledError",
            )
            await _discard_active_connection(
                active_conn,
                reason=f"{boundary}_cancelled",
            )
            await _drain_select_execute_task(
                execute_task,
                boundary=boundary,
                event_prefix=event_prefix,
            )
            raise
        except Exception as exc:
            _log_boundary(
                f"{event_prefix}_FAILED",
                boundary=boundary,
                boundary_started_at=boundary_started_at,
                exception_type=type(exc).__name__,
            )
            raise

        _log_boundary(
            f"{event_prefix}_COMPLETE",
            boundary=boundary,
            boundary_started_at=boundary_started_at,
        )
        return result

    _log_lesson_content_surface_rows_read(
        "LESSON_CONTENT_SURFACE_ROWS_READ_START",
        lesson_id=lesson_id,
        request_id=request_id,
        phase="start",
    )
    pool_acquire_started_at = perf_counter()
    _log_boundary(
        "LESSON_CONTENT_SURFACE_POOL_ACQUIRE_BEGIN",
        boundary="pool_acquire",
    )
    try:
        pool_context = pool.connection()
        active_conn = await pool_context.__aenter__()  # type: ignore[attr-defined]
    except asyncio.CancelledError:
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_ACQUIRE_CANCELLED",
            boundary="pool_acquire",
            boundary_started_at=pool_acquire_started_at,
            exception_type="CancelledError",
        )
        raise
    except Exception as exc:
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_ACQUIRE_FAILED",
            boundary="pool_acquire",
            boundary_started_at=pool_acquire_started_at,
            exception_type=type(exc).__name__,
        )
        raise

    _log_boundary(
        "LESSON_CONTENT_SURFACE_POOL_ACQUIRE_COMPLETE",
        boundary="pool_acquire",
        boundary_started_at=pool_acquire_started_at,
    )

    try:
        try:
            cursor_enter_started_at = perf_counter()
            _log_boundary(
                "LESSON_CONTENT_SURFACE_CURSOR_ENTER_BEGIN",
                boundary="cursor_enter",
            )
            try:
                cursor_context = active_conn.cursor(row_factory=dict_row)
                cur = await cursor_context.__aenter__()  # type: ignore[attr-defined]
            except asyncio.CancelledError:
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_ENTER_CANCELLED",
                    boundary="cursor_enter",
                    boundary_started_at=cursor_enter_started_at,
                    exception_type="CancelledError",
                )
                raise
            except Exception as exc:
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_ENTER_FAILED",
                    boundary="cursor_enter",
                    boundary_started_at=cursor_enter_started_at,
                    exception_type=type(exc).__name__,
                )
                raise

            _log_boundary(
                "LESSON_CONTENT_SURFACE_CURSOR_ENTER_COMPLETE",
                boundary="cursor_enter",
                boundary_started_at=cursor_enter_started_at,
            )

            try:
                await _await_boundary(
                    boundary="set_config",
                    event_prefix="LESSON_CONTENT_SURFACE_SET_CONFIG",
                    awaitable=cur.execute(
                        "select set_config('request.jwt.claim.sub', %s, true)",
                        (user_id,),
                    ),
                )
                await _await_select_execute_with_guard(
                    active_conn=active_conn,
                    boundary="content_select_execute",
                    event_prefix="LESSON_CONTENT_SURFACE_CONTENT_SELECT_EXECUTE",
                    awaitable=cur.execute(
                        """
                        select
                            lcs.id,
                            lcs.course_id,
                            lcs.lesson_title,
                            lcs.position,
                            lcs.content_document
                        from app.lesson_content_surface as lcs
                        where lcs.id = %s::uuid
                        limit 1
                        """,
                        (lesson_id,),
                    ),
                )
                content_rows = await _await_boundary(
                    boundary="content_fetchall",
                    event_prefix="LESSON_CONTENT_SURFACE_CONTENT_FETCHALL",
                    awaitable=cur.fetchall(),
                )
                media_rows: Sequence[dict[str, Any]]
                if content_rows:
                    await _await_select_execute_with_guard(
                        active_conn=active_conn,
                        boundary="media_select_execute",
                        event_prefix="LESSON_CONTENT_SURFACE_MEDIA_SELECT_EXECUTE",
                        awaitable=cur.execute(
                            """
                            select
                                lm.id as lesson_media_id,
                                lm.media_asset_id,
                                lm.position as lesson_media_position,
                                lm.display_orientation::text
                                    as lesson_media_display_orientation
                            from app.lesson_media as lm
                            where lm.lesson_id = %s::uuid
                            order by lm.position asc nulls last,
                                     lm.id asc nulls last
                            """,
                            (lesson_id,),
                        ),
                    )
                    media_rows = await _await_boundary(
                        boundary="media_fetchall",
                        event_prefix="LESSON_CONTENT_SURFACE_MEDIA_FETCHALL",
                        awaitable=cur.fetchall(),
                    )
                else:
                    media_rows = []
            except BaseException as exc:
                cursor_exit_started_at = perf_counter()
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_EXIT_BEGIN",
                    boundary="cursor_exit",
                )
                try:
                    cursor_suppressed = await cursor_context.__aexit__(
                        type(exc),
                        exc,
                        exc.__traceback__,
                    )
                except asyncio.CancelledError:
                    _log_boundary(
                        "LESSON_CONTENT_SURFACE_CURSOR_EXIT_CANCELLED",
                        boundary="cursor_exit",
                        boundary_started_at=cursor_exit_started_at,
                        exception_type="CancelledError",
                    )
                    raise
                except Exception as exit_exc:
                    _log_boundary(
                        "LESSON_CONTENT_SURFACE_CURSOR_EXIT_FAILED",
                        boundary="cursor_exit",
                        boundary_started_at=cursor_exit_started_at,
                        exception_type=type(exit_exc).__name__,
                    )
                    raise
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_EXIT_COMPLETE",
                    boundary="cursor_exit",
                    boundary_started_at=cursor_exit_started_at,
                )
                if not cursor_suppressed:
                    raise
            else:
                cursor_exit_started_at = perf_counter()
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_EXIT_BEGIN",
                    boundary="cursor_exit",
                )
                try:
                    await cursor_context.__aexit__(None, None, None)
                except asyncio.CancelledError:
                    _log_boundary(
                        "LESSON_CONTENT_SURFACE_CURSOR_EXIT_CANCELLED",
                        boundary="cursor_exit",
                        boundary_started_at=cursor_exit_started_at,
                        exception_type="CancelledError",
                    )
                    raise
                except Exception as exc:
                    _log_boundary(
                        "LESSON_CONTENT_SURFACE_CURSOR_EXIT_FAILED",
                        boundary="cursor_exit",
                        boundary_started_at=cursor_exit_started_at,
                        exception_type=type(exc).__name__,
                    )
                    raise
                _log_boundary(
                    "LESSON_CONTENT_SURFACE_CURSOR_EXIT_COMPLETE",
                    boundary="cursor_exit",
                    boundary_started_at=cursor_exit_started_at,
                )
            await _await_boundary(
                boundary="rollback",
                event_prefix="LESSON_CONTENT_SURFACE_ROLLBACK",
                awaitable=active_conn.rollback(),
            )
        except asyncio.CancelledError:
            await _await_boundary(
                boundary="rollback",
                event_prefix="LESSON_CONTENT_SURFACE_ROLLBACK",
                awaitable=_rollback_lesson_content_surface_read(
                    active_conn,
                    lesson_id=lesson_id,
                    request_id=request_id,
                    reason="cancelled",
                ),
            )
            _log_lesson_content_surface_rows_read(
                "LESSON_CONTENT_SURFACE_ROWS_READ_CANCELLED",
                lesson_id=lesson_id,
                request_id=request_id,
                phase="cancelled",
                duration_ms=(perf_counter() - started_at) * 1000,
                exception_type="CancelledError",
            )
            raise
        except Exception as exc:
            await _await_boundary(
                boundary="rollback",
                event_prefix="LESSON_CONTENT_SURFACE_ROLLBACK",
                awaitable=_rollback_lesson_content_surface_read(
                    active_conn,
                    lesson_id=lesson_id,
                    request_id=request_id,
                    reason="failed",
                ),
            )
            _log_lesson_content_surface_rows_read(
                "LESSON_CONTENT_SURFACE_ROWS_READ_FAILED",
                lesson_id=lesson_id,
                request_id=request_id,
                phase="failed",
                duration_ms=(perf_counter() - started_at) * 1000,
                exception_type=type(exc).__name__,
            )
            raise
    except BaseException as exc:
        pool_return_started_at = perf_counter()
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_RETURN_BEGIN",
            boundary="pool_return",
        )
        try:
            pool_suppressed = await pool_context.__aexit__(
                type(exc),
                exc,
                exc.__traceback__,
            )
        except asyncio.CancelledError:
            _log_boundary(
                "LESSON_CONTENT_SURFACE_POOL_RETURN_CANCELLED",
                boundary="pool_return",
                boundary_started_at=pool_return_started_at,
                exception_type="CancelledError",
            )
            raise
        except Exception as exit_exc:
            _log_boundary(
                "LESSON_CONTENT_SURFACE_POOL_RETURN_FAILED",
                boundary="pool_return",
                boundary_started_at=pool_return_started_at,
                exception_type=type(exit_exc).__name__,
            )
            raise
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_RETURN_COMPLETE",
            boundary="pool_return",
            boundary_started_at=pool_return_started_at,
        )
        if not pool_suppressed:
            raise
    else:
        pool_return_started_at = perf_counter()
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_RETURN_BEGIN",
            boundary="pool_return",
        )
        try:
            await pool_context.__aexit__(None, None, None)
        except asyncio.CancelledError:
            _log_boundary(
                "LESSON_CONTENT_SURFACE_POOL_RETURN_CANCELLED",
                boundary="pool_return",
                boundary_started_at=pool_return_started_at,
                exception_type="CancelledError",
            )
            raise
        except Exception as exc:
            _log_boundary(
                "LESSON_CONTENT_SURFACE_POOL_RETURN_FAILED",
                boundary="pool_return",
                boundary_started_at=pool_return_started_at,
                exception_type=type(exc).__name__,
            )
            raise
        _log_boundary(
            "LESSON_CONTENT_SURFACE_POOL_RETURN_COMPLETE",
            boundary="pool_return",
            boundary_started_at=pool_return_started_at,
        )
    if not content_rows:
        materialized = []
    else:
        content_row = dict(content_rows[0])
        if media_rows:
            materialized = [{**content_row, **dict(media_row)} for media_row in media_rows]
        else:
            materialized = [
                {
                    **content_row,
                    "lesson_media_id": None,
                    "media_asset_id": None,
                    "lesson_media_position": None,
                    "lesson_media_display_orientation": None,
                }
            ]
    _log_lesson_content_surface_rows_read(
        "LESSON_CONTENT_SURFACE_ROWS_READ_COMPLETE",
        lesson_id=lesson_id,
        request_id=request_id,
        phase="complete",
        duration_ms=(perf_counter() - started_at) * 1000,
        row_count=len(materialized),
    )
    return materialized


async def get_lesson_view_parent_unlock_offset_days(
    *,
    lesson_id: str,
    course_id: str,
    conn: Any | None = None,
) -> int | None:
    query = """
        select
            case
                when config.course_id is not null
                  then offsets.unlock_offset_days
                when c.drip_enabled is true
                 and c.drip_interval_days is not null
                 and c.drip_interval_days > 0
                  then greatest(l.position - 1, 0) * c.drip_interval_days
                else 0
            end as parent_unlock_offset_days
        from app.lessons as l
        join app.courses as c
          on c.id = l.course_id
        left join app.course_custom_drip_configs as config
          on config.course_id = c.id
        left join app.course_custom_drip_lesson_offsets as offsets
          on offsets.course_id = c.id
         and offsets.lesson_id = l.id
        where l.id = %s::uuid
          and l.course_id = %s::uuid
          and l.retired = false
        limit 1
    """

    async def _execute(active_conn: Any) -> int | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id, course_id))
            row = await cur.fetchone()
        if row is None:
            return None
        value = row.get("parent_unlock_offset_days")
        return int(value) if value is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_lesson_view_exercise_content_rows(
    lesson_id: str,
    *,
    conn: Any | None = None,
) -> Sequence[dict[str, Any]]:
    query = f"""
        select
            e.id::text as exercise_id,
            e.lesson_id::text as lesson_id,
            l.course_id::text as course_id,
            e.exercise_title,
            e.position,
            e.created_at,
            offsets.unlock_offset_days,
            coalesce(
                content.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) as content_document
        from app.lesson_exercises as e
        join app.lessons as l
          on l.id = e.lesson_id
        join app.lesson_exercise_drip_offsets as offsets
          on offsets.exercise_id = e.id
        left join app.lesson_exercise_contents as content
          on content.exercise_id = e.id
        where e.lesson_id = %s::uuid
          and e.retired = false
          and l.retired = false
        order by e.position asc, e.id asc
    """

    async def _execute(active_conn: Any) -> Sequence[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_studio_course_lessons(
    course_id: str,
    *,
    conn: Any | None = None,
) -> Sequence[LessonRow]:
    query = """
        select
            l.id,
            l.course_id,
            l.lesson_title,
            l.position
        from app.lessons as l
        where l.course_id = %s::uuid
          and l.retired = false
        order by l.position asc, l.id asc
    """

    async def _execute(active_conn: Any) -> Sequence[LessonRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def list_course_custom_drip_lesson_offsets(
    course_id: str,
    *,
    conn: Any | None = None,
) -> Sequence[dict[str, Any]]:
    query = """
        select
            offsets.lesson_id,
            offsets.unlock_offset_days
        from app.course_custom_drip_lesson_offsets as offsets
        join app.lessons as l
          on l.id = offsets.lesson_id
        where offsets.course_id = %s::uuid
          and l.retired = false
        order by l.position asc, l.id asc
    """

    async def _execute(active_conn: Any) -> Sequence[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def course_schedule_is_locked(
    course_id: str,
    *,
    conn: Any | None = None,
) -> bool:
    query = """
        select exists (
            select 1
            from app.course_enrollments
            where course_id = %s::uuid
        )
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            row = await cur.fetchone()
        return bool(row[0]) if row else False

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def replace_course_drip_authoring(
    course_id: str,
    *,
    mode: str,
    legacy_drip_interval_days: int | None,
    custom_schedule_rows: Sequence[dict[str, Any]],
) -> CourseRow | None:
    async with pool.connection() as conn:  # type: ignore
        await _acquire_course_transition_lock(
            conn,
            scope="course",
            key=course_id,
        )
        locked_row = await _get_course_transition_row(
            conn,
            course_id,
            for_update=True,
        )
        if locked_row is None:
            return None
        if await course_schedule_is_locked(course_id, conn=conn):
            await conn.rollback()
            raise CourseScheduleLockedError(course_id)

        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            if mode == "custom_lesson_offsets":
                await cur.execute(
                    """
                    update app.courses
                    set drip_enabled = false,
                        drip_interval_days = null
                    where id = %s::uuid
                    """,
                    (course_id,),
                )
                await cur.execute(
                    """
                    insert into app.course_custom_drip_configs (course_id)
                    values (%s::uuid)
                    on conflict (course_id) do nothing
                    """,
                    (course_id,),
                )
                await cur.execute(
                    """
                    delete from app.course_custom_drip_lesson_offsets
                    where course_id = %s::uuid
                      and lesson_id in (
                          select id from app.lessons where retired = false
                      )
                    """,
                    (course_id,),
                )
                for row in custom_schedule_rows:
                    await cur.execute(
                        """
                        insert into app.course_custom_drip_lesson_offsets (
                            course_id,
                            lesson_id,
                            unlock_offset_days
                        )
                        values (
                            %s::uuid,
                            %s::uuid,
                            %s
                        )
                        """,
                        (
                            course_id,
                            str(row["lesson_id"]),
                            int(row["unlock_offset_days"]),
                        ),
                    )
            elif mode == "legacy_uniform_drip":
                await cur.execute(
                    """
                    delete from app.course_custom_drip_configs
                    where course_id = %s::uuid
                    """,
                    (course_id,),
                )
                await cur.execute(
                    """
                    update app.courses
                    set drip_enabled = true,
                        drip_interval_days = %s
                    where id = %s::uuid
                    """,
                    (legacy_drip_interval_days, course_id),
                )
            elif mode == "no_drip_immediate_access":
                await cur.execute(
                    """
                    delete from app.course_custom_drip_configs
                    where course_id = %s::uuid
                    """,
                    (course_id,),
                )
                await cur.execute(
                    """
                    update app.courses
                    set drip_enabled = false,
                        drip_interval_days = null
                    where id = %s::uuid
                    """,
                    (course_id,),
                )
            else:
                await conn.rollback()
                raise ValueError("Unsupported studio course drip authoring mode")
        await conn.commit()

    return await get_studio_course(course_id)


async def list_course_publish_lessons(course_id: str) -> Sequence[dict[str, Any]]:
    query = f"""
        select
            l.id,
            l.course_id,
            l.lesson_title,
            l.position,
            lc.content_document is not null as has_content,
            coalesce(
                lc.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) as content_document
        from app.lessons as l
        left join app.lesson_contents as lc
          on lc.lesson_id = l.id
        where l.course_id = %s::uuid
        order by l.position asc, l.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_lesson(
    lesson_id: str,
    *,
    conn: Any | None = None,
    include_content: bool = True,
) -> LessonRow | None:
    content_join = (
        "left join app.lesson_contents as lc on lc.lesson_id = l.id"
        if include_content
        else ""
    )
    query = f"""
        select {_lesson_columns(include_content=include_content)}
        from app.lessons as l
        {content_join}
        where l.id = %s
          and l.retired = false
        limit 1
    """

    async def _execute(active_conn: Any) -> LessonRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_studio_lesson(lesson_id: str) -> LessonRow | None:
    query = """
        select
            l.id,
            l.course_id,
            l.lesson_title,
            l.position,
            lc.content_markdown
        from app.lessons as l
        left join app.lesson_contents as lc
          on lc.lesson_id = l.id
        where l.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_lesson_structure(lesson_id: str) -> LessonRow | None:
    query = """
        select
            l.id,
            l.course_id,
            l.lesson_title,
            l.position
        from app.lessons as l
        where l.id = %s::uuid
          and l.retired = false
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_studio_lesson_content(lesson_id: str) -> dict[str, Any] | None:
    query = f"""
        select
            l.id as lesson_id,
            l.course_id,
            coalesce(
                lc.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) as content_document
        from app.lessons as l
        left join app.lesson_contents as lc
          on lc.lesson_id = l.id
        where l.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def update_lesson_document_if_current(
    lesson_id: str,
    content_document: dict[str, Any],
    *,
    expected_content_document: dict[str, Any],
) -> dict[str, Any] | None:
    query = f"""
        with target_lesson as (
            select id
            from app.lessons
            where id = %s::uuid
        ),
        current_content as (
            select content_document, content_markdown
            from app.lesson_contents
            where lesson_id = %s::uuid
        ),
        updated_content as (
            insert into app.lesson_contents (
                lesson_id,
                content_document,
                content_markdown
            )
            select
                target_lesson.id,
                %s,
                coalesce(
                    (select current_content.content_markdown from current_content),
                    ''
                )
            from target_lesson
            where coalesce(
                (select current_content.content_document from current_content),
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) = %s
            on conflict (lesson_id)
            do update set content_document = excluded.content_document
            where coalesce(
                app.lesson_contents.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) = %s
            returning lesson_id, content_document
        )
        select lesson_id, content_document
        from updated_content
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        review_family_ids = await _reserve_active_lesson_write(conn, lesson_id=lesson_id)
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    lesson_id,
                    lesson_id,
                    Jsonb(content_document),
                    Jsonb(expected_content_document),
                    Jsonb(expected_content_document),
                ),
            )
            row = await cur.fetchone()
            await _finish_review_source_change(
                conn, review_family_ids, "update_lesson_document_if_current:" + lesson_id
            )
            await conn.commit()
    return dict(row) if row else None


async def list_lesson_exercises(
    lesson_id: str,
    *,
    conn: Any | None = None,
) -> Sequence[dict[str, Any]]:
    query = """
        select
            e.id,
            e.lesson_id,
            e.exercise_title,
            e.position,
            e.created_at,
            offsets.unlock_offset_days
        from app.lesson_exercises as e
        join app.lesson_exercise_drip_offsets as offsets
          on offsets.exercise_id = e.id
        where e.lesson_id = %s::uuid
          and e.retired = false
        order by e.position asc, e.id asc
    """

    async def _execute(active_conn: Any) -> Sequence[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def get_lesson_exercise(
    exercise_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            e.id,
            e.lesson_id,
            l.course_id,
            e.exercise_title,
            e.position,
            e.retired,
            e.retired_at,
            e.retired_by,
            e.retirement_reason,
            l.position as lesson_position,
            offsets.unlock_offset_days
        from app.lesson_exercises as e
        join app.lessons as l
          on l.id = e.lesson_id
        join app.lesson_exercise_drip_offsets as offsets
          on offsets.exercise_id = e.id
        where e.id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


async def create_lesson_exercise(
    *,
    lesson_id: str,
    exercise_title: str,
    position: int | None = None,
    unlock_offset_days: int,
    allow_locked_tail_append: bool = False,
) -> dict[str, Any] | None:
    new_exercise_id = str(uuid4())

    async with pool.connection() as conn:  # type: ignore
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id
                    from app.lessons
                    where id = %s::uuid
                    limit 1
                    """,
                    (lesson_id,),
                )
                lesson_row = await cur.fetchone()
                if lesson_row is None:
                    await conn.rollback()
                    return None

                course_id = str(lesson_row["course_id"])
                await _acquire_course_transition_lock(
                    conn,
                    scope="course",
                    key=course_id,
                )
                schedule_locked = await course_schedule_is_locked(
                    course_id,
                    conn=conn,
                )
                if schedule_locked and (not allow_locked_tail_append or unlock_offset_days != 0):
                    raise CourseScheduleLockedError(course_id)

                await cur.execute(
                    """
                    select coalesce(max(position), 0) + 1 as tail_position,
                           exists (
                               select 1 from app.lesson_exercises
                               where lesson_id = %(lesson_id)s::uuid
                                 and position = %(requested_position)s
                                 and retired
                           ) as requested_position_retired
                    from app.lesson_exercises
                    where lesson_id = %(lesson_id)s::uuid
                    """,
                    {"lesson_id": lesson_id, "requested_position": position},
                )
                positions = await cur.fetchone()
                tail_position = positions["tail_position"]
                if position is None or positions["requested_position_retired"]:
                    position = tail_position
                if schedule_locked:
                    if position != tail_position:
                        raise CourseScheduleLockedError(course_id)
                    await cur.execute(
                        """
                        select pg_catalog.set_config(%s, %s, true),
                               pg_catalog.set_config(%s, %s, true),
                               pg_catalog.set_config(%s, %s, true),
                               pg_catalog.set_config(%s, %s, true)
                        """,
                        (
                            _LESSON_EXERCISE_APPEND_CONTEXT_KEYS[0],
                            _LESSON_EXERCISE_APPEND_AUTHORITY,
                            _LESSON_EXERCISE_APPEND_CONTEXT_KEYS[1],
                            course_id,
                            _LESSON_EXERCISE_APPEND_CONTEXT_KEYS[2],
                            lesson_id,
                            _LESSON_EXERCISE_APPEND_CONTEXT_KEYS[3],
                            new_exercise_id,
                        ),
                    )

                await cur.execute(
                    """
                    insert into app.lesson_exercises (
                        id,
                        lesson_id,
                        exercise_title,
                        position
                    )
                    values (%s::uuid, %s::uuid, %s, %s)
                    returning id, lesson_id, exercise_title, position
                    """,
                    (new_exercise_id, lesson_id, exercise_title, position),
                )
                exercise_row = await cur.fetchone()
                if exercise_row is None:
                    raise RuntimeError("created lesson exercise was not returned")

                await cur.execute(
                    """
                    insert into app.lesson_exercise_contents (exercise_id)
                    values (%s::uuid)
                    """,
                    (new_exercise_id,),
                )
                await cur.execute(
                    """
                    insert into app.lesson_exercise_drip_offsets (
                        exercise_id,
                        unlock_offset_days
                    )
                    values (%s::uuid, %s)
                    returning unlock_offset_days
                    """,
                    (new_exercise_id, unlock_offset_days),
                )
                offset_row = await cur.fetchone()
                if offset_row is None:
                    raise RuntimeError("created lesson exercise timing was not returned")
                if schedule_locked:
                    await cur.execute(
                        """
                        select pg_catalog.set_config(%s, '', true),
                               pg_catalog.set_config(%s, '', true),
                               pg_catalog.set_config(%s, '', true),
                               pg_catalog.set_config(%s, '', true)
                        """,
                        _LESSON_EXERCISE_APPEND_CONTEXT_KEYS,
                    )
            await conn.commit()
            row = dict(exercise_row)
            row["unlock_offset_days"] = offset_row["unlock_offset_days"]
            return row
        except PsycopgError as exc:
            await conn.rollback()
            mapped = _map_lesson_exercise_schedule_lock_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        except Exception:
            await conn.rollback()
            raise


async def update_lesson_exercise_title(
    exercise_id: str,
    exercise_title: str,
) -> dict[str, Any] | None:
    query = """
        with updated as (
            update app.lesson_exercises
               set exercise_title = %s
             where id = %s::uuid
             returning id, lesson_id, exercise_title, position
        )
        select
            updated.id,
            updated.lesson_id,
            updated.exercise_title,
            updated.position,
            offsets.unlock_offset_days
        from updated
        join app.lesson_exercise_drip_offsets as offsets
          on offsets.exercise_id = updated.id
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_title, exercise_id))
            row = await cur.fetchone()
            await conn.commit()
    return dict(row) if row else None


async def update_lesson_exercise_timing(
    exercise_id: str,
    unlock_offset_days: int,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore
        try:
            current = await get_lesson_exercise(exercise_id, conn=conn)
            if current is None:
                await conn.rollback()
                return None

            course_id = str(current["course_id"])
            await _acquire_course_transition_lock(
                conn,
                scope="course",
                key=course_id,
            )
            if await course_schedule_is_locked(course_id, conn=conn):
                raise CourseScheduleLockedError(course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.lesson_exercise_drip_offsets
                       set unlock_offset_days = %s
                     where exercise_id = %s::uuid
                     returning exercise_id, unlock_offset_days
                    """,
                    (unlock_offset_days, exercise_id),
                )
                offset_row = await cur.fetchone()
                if offset_row is None:
                    return None

                await cur.execute(
                    """
                    select
                        e.id,
                        e.lesson_id,
                        e.exercise_title,
                        e.position,
                        offsets.unlock_offset_days
                    from app.lesson_exercises as e
                    join app.lesson_exercise_drip_offsets as offsets
                      on offsets.exercise_id = e.id
                    where e.id = %s::uuid
                    limit 1
                    """,
                    (exercise_id,),
                )
                row = await cur.fetchone()
            await conn.commit()
            return dict(row) if row else None
        except PsycopgError as exc:
            await conn.rollback()
            mapped = _map_lesson_exercise_schedule_lock_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        except Exception:
            await conn.rollback()
            raise


async def reorder_lesson_exercises(
    lesson_id: str,
    ordered_exercise_ids: Sequence[str],
) -> Sequence[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id
                    from app.lessons
                    where id = %s::uuid
                    limit 1
                    """,
                    (lesson_id,),
                )
                lesson_row = await cur.fetchone()
                if lesson_row is None:
                    await conn.rollback()
                    return []

                course_id = str(lesson_row["course_id"])
                await _acquire_course_transition_lock(
                    conn,
                    scope="course",
                    key=course_id,
                )
                if await course_schedule_is_locked(course_id, conn=conn):
                    raise CourseScheduleLockedError(course_id)

                await cur.execute(
                    """
                    select id, lesson_id, exercise_title, position
                    from app.lesson_exercises
                    where lesson_id = %s::uuid
                    order by position asc, id asc
                    for update
                    """,
                    (lesson_id,),
                )
                existing_rows = [dict(row) for row in await cur.fetchall()]
                existing_ids = [
                    str(row["id"])
                    for row in existing_rows
                    if row.get("id") is not None
                ]
                requested_ids = [
                    str(exercise_id).strip()
                    for exercise_id in ordered_exercise_ids
                    if str(exercise_id).strip()
                ]
                if (
                    len(requested_ids) != len(ordered_exercise_ids)
                    or len(set(requested_ids)) != len(requested_ids)
                    or set(requested_ids) != set(existing_ids)
                ):
                    raise ValueError(
                        "Reorder payload must include every exercise in the lesson exactly once"
                    )

                max_position = max(
                    (int(row["position"]) for row in existing_rows),
                    default=0,
                )
                temp_start = max(max_position, len(existing_rows)) + 1

                for index, exercise_id in enumerate(requested_ids):
                    await cur.execute(
                        """
                        update app.lesson_exercises
                           set position = %s
                         where id = %s::uuid
                           and lesson_id = %s::uuid
                        """,
                        (temp_start + index, exercise_id, lesson_id),
                    )
                    if cur.rowcount != 1:
                        raise RuntimeError("Exercise reorder temporary update failed")

                for index, exercise_id in enumerate(requested_ids, start=1):
                    await cur.execute(
                        """
                        update app.lesson_exercises
                           set position = %s
                         where id = %s::uuid
                           and lesson_id = %s::uuid
                        """,
                        (index, exercise_id, lesson_id),
                    )
                    if cur.rowcount != 1:
                        raise RuntimeError("Exercise reorder final update failed")

                await cur.execute(
                    """
                    select
                        e.id,
                        e.lesson_id,
                        e.exercise_title,
                        e.position,
                        offsets.unlock_offset_days
                    from app.lesson_exercises as e
                    join app.lesson_exercise_drip_offsets as offsets
                      on offsets.exercise_id = e.id
                    where e.lesson_id = %s::uuid
                    order by e.position asc, e.id asc
                    """,
                    (lesson_id,),
                )
                ordered_rows = [dict(row) for row in await cur.fetchall()]
            await conn.commit()
            return ordered_rows
        except PsycopgError as exc:
            await conn.rollback()
            mapped = _map_lesson_exercise_schedule_lock_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        except Exception:
            await conn.rollback()
            raise


async def delete_lesson_exercise(exercise_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        try:
            current = await get_lesson_exercise(exercise_id, conn=conn)
            if current is None:
                await conn.rollback()
                return False

            course_id = str(current["course_id"])
            await _acquire_course_transition_lock(
                conn,
                scope="course",
                key=course_id,
            )
            if await course_schedule_is_locked(course_id, conn=conn):
                raise CourseScheduleLockedError(course_id)

            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_exercises where id = %s::uuid",
                    (exercise_id,),
                )
                deleted = cur.rowcount > 0
            await conn.commit()
            return deleted
        except PsycopgError as exc:
            await conn.rollback()
            mapped = _map_lesson_exercise_schedule_lock_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        except Exception:
            await conn.rollback()
            raise


def _safe_removal_trimmed_reason(reason: str) -> str:
    normalized = str(reason or "").strip()
    if not normalized:
        raise ValueError("safe removal reason is required")
    return normalized[:500]


def _safe_removal_bool(row: dict[str, Any], key: str) -> bool:
    return bool(row.get(key))


def _raise_safe_removal_blocked(
    *,
    target: str,
    target_id: str,
    course_id: str,
    reason_code: str,
) -> None:
    raise SafeRemovalBlockedError(
        target=target,
        target_id=target_id,
        course_id=course_id,
        reason_code=reason_code,
    )


async def _insert_course_content_removal_audit(
    conn: Any,
    *,
    course_id: str,
    target_type: str,
    target_id: str,
    lesson_id: str | None,
    exercise_id: str | None,
    action: str,
    actor_user_id: str | None,
    reason: str,
    target_snapshot: dict[str, Any],
    guard_snapshot: dict[str, Any],
) -> str:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            insert into app.course_content_removal_audit (
                course_id,
                target_type,
                target_id,
                lesson_id,
                exercise_id,
                action,
                actor_user_id,
                reason,
                target_snapshot,
                guard_snapshot
            )
            values (
                %s::uuid,
                %s,
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s,
                %s::uuid,
                %s,
                %s,
                %s
            )
            returning id::text
            """,
            (
                course_id,
                target_type,
                target_id,
                lesson_id,
                exercise_id,
                action,
                actor_user_id,
                reason,
                Jsonb(target_snapshot),
                Jsonb(guard_snapshot),
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("course content removal audit insert returned no row")
    return str(row["id"])


async def _lesson_removal_snapshot(
    conn: Any,
    lesson_id: str,
) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select jsonb_build_object(
                'lesson', to_jsonb(l),
                'content', coalesce(
                    (select to_jsonb(lc) from app.lesson_contents as lc where lc.lesson_id = l.id),
                    '{}'::jsonb
                ),
                'lesson_media', coalesce(
                    (
                        select jsonb_agg(to_jsonb(lm) order by lm.position asc, lm.id asc)
                        from app.lesson_media as lm
                        where lm.lesson_id = l.id
                    ),
                    '[]'::jsonb
                ),
                'custom_drip_offset', coalesce(
                    (
                        select to_jsonb(offsets)
                        from app.course_custom_drip_lesson_offsets as offsets
                        where offsets.lesson_id = l.id
                          and offsets.course_id = l.course_id
                    ),
                    '{}'::jsonb
                ),
                'exercises', coalesce(
                    (
                        select jsonb_agg(
                            jsonb_build_object(
                                'exercise', to_jsonb(e),
                                'content', coalesce(to_jsonb(ec), '{}'::jsonb),
                                'drip_offset', coalesce(to_jsonb(eo), '{}'::jsonb),
                                'media', coalesce(
                                    (
                                        select jsonb_agg(to_jsonb(em) order by em.position asc, em.id asc)
                                        from app.lesson_exercise_media as em
                                        where em.exercise_id = e.id
                                    ),
                                    '[]'::jsonb
                                )
                            )
                            order by e.position asc, e.id asc
                        )
                        from app.lesson_exercises as e
                        left join app.lesson_exercise_contents as ec
                          on ec.exercise_id = e.id
                        left join app.lesson_exercise_drip_offsets as eo
                          on eo.exercise_id = e.id
                        where e.lesson_id = l.id
                    ),
                    '[]'::jsonb
                )
            ) as snapshot
            from app.lessons as l
            where l.id = %s::uuid
            limit 1
            """,
            (lesson_id,),
        )
        row = await cur.fetchone()
    snapshot = row.get("snapshot") if row else None
    return dict(snapshot) if isinstance(snapshot, dict) else {}


async def _exercise_removal_snapshot(
    conn: Any,
    exercise_id: str,
) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select jsonb_build_object(
                'exercise', to_jsonb(e),
                'lesson', to_jsonb(l),
                'content', coalesce(to_jsonb(ec), '{}'::jsonb),
                'drip_offset', coalesce(to_jsonb(eo), '{}'::jsonb),
                'media', coalesce(
                    (
                        select jsonb_agg(to_jsonb(em) order by em.position asc, em.id asc)
                        from app.lesson_exercise_media as em
                        where em.exercise_id = e.id
                    ),
                    '[]'::jsonb
                )
            ) as snapshot
            from app.lesson_exercises as e
            join app.lessons as l
              on l.id = e.lesson_id
            left join app.lesson_exercise_contents as ec
              on ec.exercise_id = e.id
            left join app.lesson_exercise_drip_offsets as eo
              on eo.exercise_id = e.id
            where e.id = %s::uuid
            limit 1
            """,
            (exercise_id,),
        )
        row = await cur.fetchone()
    snapshot = row.get("snapshot") if row else None
    return dict(snapshot) if isinstance(snapshot, dict) else {}


async def _safe_removal_course_dependency_flags(
    conn: Any,
    *,
    course_id: str,
    lesson_id: str | None = None,
) -> dict[str, Any]:
    active_invitation_predicate = business_active_invitation_sql("i")
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            select
                exists (
                    select 1
                    from app.course_enrollments as ce
                    where ce.course_id = %s::uuid
                      and ce.source::text in ('purchase', 'invitation', 'teacher_manual_grant')
                ) as has_entitlement_enrollment,
                exists (
                    select 1
                    from app.orders as o
                    where o.course_id = %s::uuid
                      and o.status::text in ('requires_action', 'processing', 'paid')
                ) as has_direct_order_dependency,
                exists (
                    select 1
                    from app.bundle_order_courses as boc
                    join app.orders as o
                      on o.id = boc.order_id
                    where boc.course_id = %s::uuid
                      and o.status::text in ('requires_action', 'processing', 'paid')
                ) as has_bundle_order_dependency,
                exists (
                    select 1
                    from app.invitation_course_grants as icg
                    join app.invitations as i
                      on i.id = icg.invitation_id
                    where icg.course_id = %s::uuid
                      and (
                        i.status::text = 'redeemed'
                        or {active_invitation_predicate}
                      )
                ) as has_invitation_dependency,
                exists (
                    select 1
                    from app.classrooms as classroom
                    where classroom.lesson_id = %s::uuid
                ) as has_classroom_dependency
            """,
            (course_id, course_id, course_id, course_id, lesson_id),
        )
        row = await cur.fetchone()
    result = dict(row or {})
    result["has_certification_dependency"] = False
    result["has_entitlement_dependency"] = any(
        bool(result.get(key))
        for key in (
            "has_entitlement_enrollment",
            "has_direct_order_dependency",
            "has_bundle_order_dependency",
            "has_invitation_dependency",
        )
    )
    return result


def _first_safe_removal_blocker(flags: dict[str, Any]) -> str | None:
    for column, reason_code in (
        ("already_retired", "already_retired"),
        ("not_retired", "not_retired"),
        ("has_completion", "completion_exists"),
        ("has_parent_completion", "parent_lesson_completion_exists"),
        ("has_active_learner_on_target", "learner_on_target_exists"),
        ("has_active_learner_not_past_target", "active_learner_not_past_target"),
        ("has_certification_dependency", "certification_dependency_exists"),
        ("has_entitlement_dependency", "entitlement_dependency_exists"),
        ("has_classroom_dependency", "classroom_dependency_exists"),
    ):
        if _safe_removal_bool(flags, column):
            return reason_code
    return None


def _first_retirement_blocker(flags: dict[str, Any]) -> str | None:
    for column, reason_code in (
        ("already_retired", "already_retired"),
        ("has_certification_dependency", "certification_dependency_exists"),
        ("has_classroom_dependency", "classroom_dependency_exists"),
    ):
        if _safe_removal_bool(flags, column):
            return reason_code
    return None


async def _lock_lesson_retirement_context(
    conn: Any, *, lesson_id: str, actor_user_id: str,
) -> tuple[dict[str, Any], list[str]] | None:
    """Reserve retirement sources before family/assessment owners.

    The actor and core family precede the lesson, preserving generation's
    family-before-lesson order. Family discovery is never expanded under locks.
    """
    from . import assessments as assessments_repo

    # Start the caller-owned transaction before retry savepoints, so returning
    # from a successful savepoint retains every lock until retirement commits.
    async with conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute("select set_config('app.assessment_protocol','1',true)")
    for _ in range(3):
        try:
            async with conn.transaction():
                family_ids = await assessments_repo.reserve_retirement_references(
                    lesson_id=lesson_id, subject_ids=[actor_user_id], conn=conn,
                )
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "select l.course_id,c.course_group_id from app.lessons l "
                        "join app.courses c on c.id=l.course_id where l.id=%s::uuid",
                        (lesson_id,),
                    )
                    discovered = await cur.fetchone()
                if discovered is None:
                    return None
                course_id = str(discovered["course_id"])
                await _acquire_course_transition_lock(conn, scope="course", key=course_id)
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "select course_group_id from app.courses where id=%s::uuid for update",
                        (course_id,),
                    )
                    source_course = await cur.fetchone()
                    if source_course is None:
                        return None
                    if str(source_course["course_group_id"]) != str(discovered["course_group_id"]):
                        raise _CourseFamilyDiscoveryChanged()
                    await cur.execute(
                        "select id from app.lessons where course_id=%s::uuid order by id for update",
                        (course_id,),
                    )
                    await cur.fetchall()
                    await cur.execute(
                        "select id,course_id,lesson_title,position,retired from app.lessons "
                        "where id=%s::uuid for update", (lesson_id,),
                    )
                    lesson = await cur.fetchone()
                if lesson is None:
                    return None
                if str(lesson["course_id"]) != course_id:
                    raise _CourseFamilyDiscoveryChanged()
                await _acquire_course_family_locks(conn, family_ids)
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "select course_group_id from app.courses where id=%s::uuid for share",
                        (course_id,),
                    )
                    course = await cur.fetchone()
                if course is None or str(course["course_group_id"]) != str(discovered["course_group_id"]):
                    raise _CourseFamilyDiscoveryChanged()
                await _lock_assessment_family_protocols(conn, family_ids)
                if await assessments_repo.retirement_family_ids(lesson_id=lesson_id, conn=conn) != family_ids:
                    raise _CourseFamilyDiscoveryChanged()
                return dict(lesson), family_ids
        except _CourseFamilyDiscoveryChanged:
            continue
    raise SerializationFailure("lesson family changed during retirement discovery; retry transaction")


async def mark_lesson_retired(
    lesson_id: str,
    *,
    actor_user_id: str,
    reason: str,
) -> dict[str, Any] | None:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            retirement_context = await _lock_lesson_retirement_context(
                conn, lesson_id=lesson_id, actor_user_id=actor_user_id,
            )
            if retirement_context is None:
                await conn.rollback()
                return None

            lesson, locked_family_ids = retirement_context
            course_id = str(lesson["course_id"])

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        %s::boolean as already_retired,
                        exists (
                            select 1
                            from app.lessons as later
                            where later.course_id = %s::uuid
                              and later.retired = false
                              and later.position > %s
                        ) as has_active_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_completion,
                        exists (
                            select 1
                            from app.course_enrollments as ce
                            where ce.course_id = %s::uuid
                              and ce.current_unlock_position >= %s
                        ) as has_active_learner_on_target
                    """,
                    (
                        bool(lesson["retired"]),
                        course_id,
                        int(lesson["position"]),
                        lesson_id,
                        course_id,
                        int(lesson["position"]),
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_retirement_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="lesson",
                    target_id=lesson_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _lesson_removal_snapshot(conn, lesson_id)
            await conn.execute("select app.living_course_freeze_legacy_dates(%s::uuid)", (course_id,))
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.lesson_exercises
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where lesson_id = %s::uuid
                       and retired = false
                    """,
                    (actor_user_id, normalized_reason, lesson_id),
                )
                await cur.execute(
                    """
                    update app.lessons
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where id = %s::uuid
                    returning
                        id::text,
                        course_id::text,
                        lesson_title,
                        position,
                        retired,
                        retired_at,
                        retired_by::text,
                        retirement_reason
                    """,
                    (actor_user_id, normalized_reason, lesson_id),
                )
                updated = await cur.fetchone()
            if updated is None:
                raise RuntimeError("retired lesson update returned no row")

            audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="lesson",
                target_id=lesson_id,
                lesson_id=lesson_id,
                exercise_id=None,
                action="retired",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            from . import assessments as assessments_repo

            await assessments_repo.retire_versions_for_lesson(
                lesson_id=lesson_id, conn=conn, locked_family_ids=locked_family_ids,
            )
            await _finish_review_source_change(conn, locked_family_ids, "retire_lesson:" + lesson_id)
            await conn.commit()
            result = dict(updated)
            result["audit_id"] = audit_id
            return result
        except Exception:
            await conn.rollback()
            raise


async def mark_exercise_retired(
    exercise_id: str,
    *,
    actor_user_id: str,
    reason: str,
) -> dict[str, Any] | None:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            await _reserve_active_lesson_write(conn, exercise_id=exercise_id, actor_user_id=actor_user_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        e.id,
                        e.lesson_id,
                        e.exercise_title,
                        e.position,
                        e.retired,
                        l.course_id,
                        l.position as lesson_position
                    from app.lesson_exercises as e
                    join app.lessons as l
                      on l.id = e.lesson_id
                    where e.id = %s::uuid
                    for update of e, l
                    """,
                    (exercise_id,),
                )
                exercise = await cur.fetchone()
            if exercise is None:
                await conn.rollback()
                return None

            course_id = str(exercise["course_id"])
            lesson_id = str(exercise["lesson_id"])
            await _acquire_course_transition_lock(conn, scope="course", key=course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        %s::boolean as already_retired,
                        exists (
                            select 1
                            from app.lesson_exercises as later
                            where later.lesson_id = %s::uuid
                              and later.retired = false
                              and later.position > %s
                        ) as has_active_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_parent_completion,
                        false as has_active_learner_on_target,
                        true as exercise_activity_guard_uses_parent_completion
                    """,
                    (
                        bool(exercise["retired"]),
                        lesson_id,
                        int(exercise["position"]),
                        lesson_id,
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_retirement_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="exercise",
                    target_id=exercise_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _exercise_removal_snapshot(conn, exercise_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.lesson_exercises
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where id = %s::uuid
                    returning
                        id::text,
                        lesson_id::text,
                        exercise_title,
                        position,
                        retired,
                        retired_at,
                        retired_by::text,
                        retirement_reason
                    """,
                    (actor_user_id, normalized_reason, exercise_id),
                )
                updated = await cur.fetchone()
            if updated is None:
                raise RuntimeError("retired exercise update returned no row")

            audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="exercise",
                target_id=exercise_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
                action="retired",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            await conn.commit()
            result = dict(updated)
            result["course_id"] = course_id
            result["audit_id"] = audit_id
            return result
        except Exception:
            await conn.rollback()
            raise


async def correction_remove_lesson_immediately(
    lesson_id: str,
    *,
    actor_user_id: str,
    reason: str,
) -> dict[str, Any] | None:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            review_family_ids = await _reserve_active_lesson_write(
                conn, lesson_id=lesson_id, actor_user_id=actor_user_id
            )
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        l.id,
                        l.course_id,
                        l.lesson_title,
                        l.position,
                        l.retired
                    from app.lessons as l
                    where l.id = %s::uuid
                    for update
                    """,
                    (lesson_id,),
                )
                lesson = await cur.fetchone()
            if lesson is None:
                await conn.rollback()
                return None

            course_id = str(lesson["course_id"])
            await _acquire_course_transition_lock(conn, scope="course", key=course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        %s::boolean as already_retired,
                        exists (
                            select 1
                            from app.lessons as later
                            where later.course_id = %s::uuid
                              and later.retired = false
                              and later.position > %s
                        ) as has_active_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_completion,
                        exists (
                            select 1
                            from app.course_enrollments as ce
                            where ce.course_id = %s::uuid
                              and ce.current_unlock_position >= %s
                        ) as has_active_learner_on_target
                    """,
                    (
                        bool(lesson["retired"]),
                        course_id,
                        int(lesson["position"]),
                        lesson_id,
                        course_id,
                        int(lesson["position"]),
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_safe_removal_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="lesson",
                    target_id=lesson_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _lesson_removal_snapshot(conn, lesson_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.lesson_exercises
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where lesson_id = %s::uuid
                       and retired = false
                    """,
                    (actor_user_id, normalized_reason, lesson_id),
                )
                await cur.execute(
                    """
                    update app.lessons
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where id = %s::uuid
                    returning
                        id::text,
                        course_id::text,
                        lesson_title,
                        position,
                        retired,
                        retired_at,
                        retired_by::text,
                        retirement_reason
                    """,
                    (actor_user_id, normalized_reason, lesson_id),
                )
                updated = await cur.fetchone()
            if updated is None:
                raise RuntimeError("retired lesson update returned no row")

            retired_audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="lesson",
                target_id=lesson_id,
                lesson_id=lesson_id,
                exercise_id=None,
                action="retired",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            hard_delete_flags = dict(flags)
            hard_delete_flags["immediate_hard_delete"] = True
            hard_delete_audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="lesson",
                target_id=lesson_id,
                lesson_id=lesson_id,
                exercise_id=None,
                action="hard_deleted",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=hard_delete_flags,
            )
            await _set_safe_removal_deferred_delete_context(
                conn,
                course_id=course_id,
                lesson_id=lesson_id,
                exercise_id=None,
            )
            await _retire_lesson_before_removal(conn, lesson_id, review_family_ids)
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_media where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lesson_contents where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lessons where id = %s::uuid",
                    (lesson_id,),
                )
                hard_deleted = cur.rowcount > 0
            if not hard_deleted:
                raise RuntimeError("hard delete lesson returned no row")

            await _finish_review_source_change(
                conn, review_family_ids, "correction_remove_lesson_immediately:" + lesson_id
            )
            await conn.commit()
            result = dict(updated)
            result["audit_id"] = retired_audit_id
            result["hard_deleted"] = True
            result["hard_delete_audit_id"] = hard_delete_audit_id
            return result
        except Exception:
            await conn.rollback()
            raise


async def correction_remove_exercise_immediately(
    exercise_id: str,
    *,
    actor_user_id: str,
    reason: str,
) -> dict[str, Any] | None:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            await _reserve_active_lesson_write(conn, exercise_id=exercise_id, actor_user_id=actor_user_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        e.id,
                        e.lesson_id,
                        e.exercise_title,
                        e.position,
                        e.retired,
                        l.course_id,
                        l.position as lesson_position
                    from app.lesson_exercises as e
                    join app.lessons as l
                      on l.id = e.lesson_id
                    where e.id = %s::uuid
                    for update of e, l
                    """,
                    (exercise_id,),
                )
                exercise = await cur.fetchone()
            if exercise is None:
                await conn.rollback()
                return None

            course_id = str(exercise["course_id"])
            lesson_id = str(exercise["lesson_id"])
            await _acquire_course_transition_lock(conn, scope="course", key=course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        %s::boolean as already_retired,
                        exists (
                            select 1
                            from app.lesson_exercises as later
                            where later.lesson_id = %s::uuid
                              and later.retired = false
                              and later.position > %s
                        ) as has_active_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_parent_completion,
                        false as has_active_learner_on_target,
                        true as exercise_activity_guard_uses_parent_completion
                    """,
                    (
                        bool(exercise["retired"]),
                        lesson_id,
                        int(exercise["position"]),
                        lesson_id,
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_safe_removal_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="exercise",
                    target_id=exercise_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _exercise_removal_snapshot(conn, exercise_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.lesson_exercises
                       set retired = true,
                           retired_at = clock_timestamp(),
                           retired_by = %s::uuid,
                           retirement_reason = %s,
                           updated_at = clock_timestamp()
                     where id = %s::uuid
                    returning
                        id::text,
                        lesson_id::text,
                        exercise_title,
                        position,
                        retired,
                        retired_at,
                        retired_by::text,
                        retirement_reason
                    """,
                    (actor_user_id, normalized_reason, exercise_id),
                )
                updated = await cur.fetchone()
            if updated is None:
                raise RuntimeError("retired exercise update returned no row")

            retired_audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="exercise",
                target_id=exercise_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
                action="retired",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            hard_delete_flags = dict(flags)
            hard_delete_flags["immediate_hard_delete"] = True
            hard_delete_audit_id = await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="exercise",
                target_id=exercise_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
                action="hard_deleted",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=hard_delete_flags,
            )
            await _set_safe_removal_deferred_delete_context(
                conn,
                course_id=course_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
            )
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_exercises where id = %s::uuid",
                    (exercise_id,),
                )
                hard_deleted = cur.rowcount > 0
            if not hard_deleted:
                raise RuntimeError("hard delete exercise returned no row")

            await conn.commit()
            result = dict(updated)
            result["course_id"] = course_id
            result["audit_id"] = retired_audit_id
            result["hard_deleted"] = True
            result["hard_delete_audit_id"] = hard_delete_audit_id
            return result
        except Exception:
            await conn.rollback()
            raise


async def list_retired_course_content_removal_candidates(
    *,
    limit: int = 50,
) -> Sequence[dict[str, Any]]:
    normalized_limit = max(0, int(limit))
    if normalized_limit == 0:
        return []
    query = """
        (
            select
                'lesson'::text as target_type,
                l.id::text as target_id,
                l.course_id::text as course_id,
                l.id::text as lesson_id,
                null::text as exercise_id,
                l.retired_at
            from app.lessons as l
            where l.retired = true
        )
        union all
        (
            select
                'exercise'::text as target_type,
                e.id::text as target_id,
                l.course_id::text as course_id,
                e.lesson_id::text as lesson_id,
                e.id::text as exercise_id,
                e.retired_at
            from app.lesson_exercises as e
            join app.lessons as l
              on l.id = e.lesson_id
            where e.retired = true
        )
        order by retired_at asc nulls last, target_type asc, target_id asc
        limit %s
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (normalized_limit,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def _set_safe_removal_deferred_delete_context(
    conn: Any,
    *,
    course_id: str,
    lesson_id: str,
    exercise_id: str | None,
) -> None:
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select pg_catalog.set_config(%s, %s, true),
                   pg_catalog.set_config(%s, %s, true),
                   pg_catalog.set_config(%s, %s, true),
                   pg_catalog.set_config(%s, %s, true)
            """,
            (
                _SAFE_REMOVAL_CONTEXT_KEYS[0],
                _SAFE_REMOVAL_DEFERRED_DELETE_AUTHORITY,
                _SAFE_REMOVAL_CONTEXT_KEYS[1],
                course_id,
                _SAFE_REMOVAL_CONTEXT_KEYS[2],
                lesson_id,
                _SAFE_REMOVAL_CONTEXT_KEYS[3],
                exercise_id or "",
            ),
        )


async def hard_delete_retired_lesson(
    lesson_id: str,
    *,
    actor_user_id: str | None = None,
    reason: str = "phase_2a_deferred_hard_delete",
) -> bool:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            review_family_ids = await _reserve_active_lesson_write(
                conn, lesson_id=lesson_id, actor_user_id=actor_user_id
            )
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id, position, retired
                    from app.lessons
                    where id = %s::uuid
                    for update
                    """,
                    (lesson_id,),
                )
                lesson = await cur.fetchone()
            if lesson is None:
                await conn.rollback()
                return False

            course_id = str(lesson["course_id"])
            await _acquire_course_transition_lock(conn, scope="course", key=course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        (%s::boolean = false) as not_retired,
                        exists (
                            select 1
                            from app.lessons as later
                            where later.course_id = %s::uuid
                              and later.position > %s
                        ) as has_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_completion,
                        exists (
                            select 1
                            from app.course_enrollments as ce
                            where ce.course_id = %s::uuid
                              and ce.current_unlock_position <= %s
                        ) as has_active_learner_not_past_target
                    """,
                    (
                        bool(lesson["retired"]),
                        course_id,
                        int(lesson["position"]),
                        lesson_id,
                        course_id,
                        int(lesson["position"]),
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_safe_removal_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="lesson",
                    target_id=lesson_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _lesson_removal_snapshot(conn, lesson_id)
            await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="lesson",
                target_id=lesson_id,
                lesson_id=lesson_id,
                exercise_id=None,
                action="hard_deleted",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            await _set_safe_removal_deferred_delete_context(
                conn,
                course_id=course_id,
                lesson_id=lesson_id,
                exercise_id=None,
            )
            await _retire_lesson_before_removal(conn, lesson_id, review_family_ids)
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_media where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lesson_contents where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lessons where id = %s::uuid",
                    (lesson_id,),
                )
                deleted = cur.rowcount > 0
            await _finish_review_source_change(conn, review_family_ids, "hard_delete_retired_lesson:" + lesson_id)
            await conn.commit()
            return deleted
        except Exception:
            await conn.rollback()
            raise


async def hard_delete_retired_exercise(
    exercise_id: str,
    *,
    actor_user_id: str | None = None,
    reason: str = "phase_2a_deferred_hard_delete",
) -> bool:
    normalized_reason = _safe_removal_trimmed_reason(reason)
    async with pool.connection() as conn:  # type: ignore
        try:
            await _reserve_active_lesson_write(conn, exercise_id=exercise_id, actor_user_id=actor_user_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        e.id,
                        e.lesson_id,
                        e.position,
                        e.retired,
                        l.course_id,
                        l.position as lesson_position
                    from app.lesson_exercises as e
                    join app.lessons as l
                      on l.id = e.lesson_id
                    where e.id = %s::uuid
                    for update of e, l
                    """,
                    (exercise_id,),
                )
                exercise = await cur.fetchone()
            if exercise is None:
                await conn.rollback()
                return False

            course_id = str(exercise["course_id"])
            lesson_id = str(exercise["lesson_id"])
            await _acquire_course_transition_lock(conn, scope="course", key=course_id)

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select
                        (%s::boolean = false) as not_retired,
                        exists (
                            select 1
                            from app.lesson_exercises as later
                            where later.lesson_id = %s::uuid
                              and later.position > %s
                        ) as has_later_item,
                        exists (
                            select 1
                            from app.lesson_completions as lc
                            where lc.lesson_id = %s::uuid
                        ) as has_parent_completion,
                        exists (
                            select 1
                            from app.course_enrollments as ce
                            where ce.course_id = %s::uuid
                              and ce.current_unlock_position <= %s
                        ) as has_active_learner_not_past_target
                    """,
                    (
                        bool(exercise["retired"]),
                        lesson_id,
                        int(exercise["position"]),
                        lesson_id,
                        course_id,
                        int(exercise["lesson_position"]),
                    ),
                )
                flags = dict(await cur.fetchone() or {})
            flags.update(
                await _safe_removal_course_dependency_flags(
                    conn,
                    course_id=course_id,
                    lesson_id=lesson_id,
                )
            )
            blocker = _first_safe_removal_blocker(flags)
            if blocker is not None:
                await conn.rollback()
                _raise_safe_removal_blocked(
                    target="exercise",
                    target_id=exercise_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            snapshot = await _exercise_removal_snapshot(conn, exercise_id)
            await _insert_course_content_removal_audit(
                conn,
                course_id=course_id,
                target_type="exercise",
                target_id=exercise_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
                action="hard_deleted",
                actor_user_id=actor_user_id,
                reason=normalized_reason,
                target_snapshot=snapshot,
                guard_snapshot=flags,
            )
            await _set_safe_removal_deferred_delete_context(
                conn,
                course_id=course_id,
                lesson_id=lesson_id,
                exercise_id=exercise_id,
            )
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_exercises where id = %s::uuid",
                    (exercise_id,),
                )
                deleted = cur.rowcount > 0
            await conn.commit()
            return deleted
        except Exception:
            await conn.rollback()
            raise


async def get_studio_exercise_content(
    exercise_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select
            e.id as exercise_id,
            l.course_id,
            coalesce(
                content.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) as content_document
        from app.lesson_exercises as e
        join app.lessons as l
          on l.id = e.lesson_id
        left join app.lesson_exercise_contents as content
          on content.exercise_id = e.id
        where e.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def update_exercise_document_if_current(
    exercise_id: str,
    content_document: dict[str, Any],
    *,
    expected_content_document: dict[str, Any],
) -> dict[str, Any] | None:
    query = f"""
        with target_exercise as (
            select id
            from app.lesson_exercises
            where id = %s::uuid
        ),
        current_content as (
            select content_document
            from app.lesson_exercise_contents
            where exercise_id = %s::uuid
        ),
        updated_content as (
            insert into app.lesson_exercise_contents (
                exercise_id,
                content_document
            )
            select
                target_exercise.id,
                %s
            from target_exercise
            where coalesce(
                (select current_content.content_document from current_content),
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) = %s
            on conflict (exercise_id)
            do update set content_document = excluded.content_document
            where coalesce(
                app.lesson_exercise_contents.content_document,
                {_EMPTY_LESSON_DOCUMENT_SQL}
            ) = %s
            returning exercise_id, content_document
        )
        select exercise_id, content_document
        from updated_content
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    exercise_id,
                    exercise_id,
                    Jsonb(content_document),
                    Jsonb(expected_content_document),
                    Jsonb(expected_content_document),
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    return dict(row) if row else None


async def get_lesson_course_ids(lesson_id: str) -> tuple[str | None, str | None]:
    query = """
        select
            l.id,
            l.course_id
        from app.lessons as l
        where l.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            row = await cur.fetchone()
    if row is None:
        return None, None
    return str(row["id"]), str(row["course_id"])


async def list_lesson_media(lesson_id: str) -> Sequence[dict[str, Any]]:
    query = f"""
        select
            lm.id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            case
              when ma.media_type = 'video'::app.media_type
                then lm.display_orientation::text
              else null
            end as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            rm.lesson_media_id is not null as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        left join app.runtime_media as rm
          on rm.lesson_media_id = lm.id
        where lm.lesson_id = %s
        order by lm.position asc, lm.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_lesson_media_for_asset(
    media_asset_id: str,
    *,
    limit: int = 25,
) -> Sequence[dict[str, Any]]:
    capped_limit = max(1, min(int(limit or 25), 100))
    query = """
        select
            lm.id,
            lm.lesson_id,
            null::text as kind,
            lm.position,
            lm.media_asset_id,
            ma.state::text as media_state,
            null::text as content_type,
            null::integer as duration_seconds,
            null::text as error_message,
            null::text as issue_reason,
            null::jsonb as issue_details,
            null::timestamptz as issue_updated_at,
            null::timestamptz as created_at,
            null::text as storage_bucket,
            null::text as storage_path
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.media_asset_id = %s::uuid
        order by lm.position asc, lm.id asc
        limit %s
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id, capped_limit))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_lesson_media_asset_ids(lesson_id: str) -> list[str]:
    query = """
        select media_asset_id
        from app.lesson_media
        where lesson_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            rows = await cur.fetchall()
    return [
        str(row["media_asset_id"])
        for row in rows
        if row.get("media_asset_id") is not None
    ]


async def list_lesson_media_for_studio(lesson_id: str) -> Sequence[dict[str, Any]]:
    query = f"""
        select
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            case
              when ma.media_type = 'video'::app.media_type
                then lm.display_orientation::text
              else null
            end as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.lesson_id = %s
        order by lm.position asc, lm.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_lesson_media_for_studio(
    lesson_id: str,
    lesson_media_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            case
              when ma.media_type = 'video'::app.media_type
                then lm.display_orientation::text
              else null
            end as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.lesson_id = %s::uuid
          and lm.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id, lesson_media_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_lesson_media_by_id_for_studio(
    lesson_media_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            case
              when ma.media_type = 'video'::app.media_type
                then lm.display_orientation::text
              else null
            end as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_media_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_lesson_media_by_ids_for_studio(
    lesson_media_ids: Sequence[str],
) -> Sequence[dict[str, Any]]:
    exact_ids = list(lesson_media_ids)
    if not exact_ids:
        return []

    query = f"""
        select
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            case
              when ma.media_type = 'video'::app.media_type
                then lm.display_orientation::text
              else null
            end as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.id = any(%s::uuid[])
        order by lm.position asc, lm.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exact_ids,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def create_lesson_media(
    *,
    lesson_id: str,
    media_asset_id: str,
    lesson_media_id: str | None = None,
    display_orientation: str | None = None,
) -> dict[str, Any]:
    new_lesson_media_id = str(lesson_media_id or uuid4())
    normalized_display_orientation = str(
        display_orientation or "landscape"
    ).strip().lower()
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select coalesce(max(position), 0) + 1 as next_position
                from app.lesson_media
                where lesson_id = %s::uuid
                """,
                (lesson_id,),
            )
            position_row = await cur.fetchone()
            position = int(position_row["next_position"]) if position_row else 1
            await cur.execute(
                """
                insert into app.lesson_media (
                    id,
                    lesson_id,
                    media_asset_id,
                    position,
                    display_orientation
                )
                values (
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s,
                    %s::app.lesson_video_display_orientation
                )
                """,
                (
                    new_lesson_media_id,
                    lesson_id,
                    media_asset_id,
                    position,
                    normalized_display_orientation,
                ),
            )
            await conn.commit()
    row = await get_lesson_media_for_studio(lesson_id, new_lesson_media_id)
    if row is None:
        raise RuntimeError("created lesson_media was not returned")
    return row


async def update_lesson_media_display_orientation(
    *,
    lesson_media_id: str,
    display_orientation: str,
) -> dict[str, Any] | None:
    normalized_display_orientation = str(display_orientation or "").strip().lower()
    query = f"""
        update app.lesson_media as lm
        set display_orientation = %s::app.lesson_video_display_orientation
        from app.media_assets as ma
        where lm.id = %s::uuid
          and ma.id = lm.media_asset_id
          and ma.media_type = 'video'::app.media_type
        returning
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            lm.display_orientation::text as display_orientation,
            ma.state::text as state,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    normalized_display_orientation,
                    lesson_media_id,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    return dict(row) if row else None


async def update_lesson_media_display_orientation_with_reprocess(
    *,
    lesson_media_id: str,
    display_orientation: str,
) -> dict[str, Any] | None:
    normalized_display_orientation = str(display_orientation or "").strip().lower()
    canonical_hls_path: str | None = None
    query = f"""
        select
            lm.id as lesson_media_id,
            lm.lesson_id,
            lm.media_asset_id,
            lm.position,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            lm.display_orientation::text as display_orientation,
            ma.state::text as state,
            ma.original_object_path,
            ma.playback_object_path,
            ma.playback_format,
            coalesce(
              (
                select count(*)::int
                from app.lesson_media as linked_lm
                where linked_lm.media_asset_id = lm.media_asset_id
              ),
              0
            ) as media_asset_placement_count,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_media as lm
        join app.media_assets as ma
          on ma.id = lm.media_asset_id
        where lm.id = %s::uuid
        limit 1
        for update of lm, ma
    """

    async with pool.connection() as conn:  # type: ignore
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (lesson_media_id,))
                current = await cur.fetchone()
                if not current:
                    await conn.commit()
                    return None

                result = dict(current)
                result["orientation_changed"] = (
                    str(result.get("display_orientation") or "").strip().lower()
                    != normalized_display_orientation
                )
                result["reprocess_triggered"] = False
                result["stale_hls_asset"] = None

                if not result["orientation_changed"]:
                    await conn.commit()
                    return result

                if str(result.get("media_type") or "").strip().lower() != "video":
                    await conn.commit()
                    return None

                if int(result.get("media_asset_placement_count") or 0) > 1:
                    raise SharedVideoAssetOrientationConflictError(
                        "shared video assets cannot change display_orientation"
                    )

                await cur.execute(
                    """
                    update app.lesson_media as lm
                       set display_orientation = %s::app.lesson_video_display_orientation
                     where lm.id = %s::uuid
                    returning lm.display_orientation::text as display_orientation
                    """,
                    (normalized_display_orientation, lesson_media_id),
                )
                updated_orientation = await cur.fetchone()
                if not updated_orientation:
                    await conn.commit()
                    return None
                result["display_orientation"] = str(
                    updated_orientation["display_orientation"]
                )

                media_asset_id = str(result.get("media_asset_id") or "").strip()
                current_state = str(result.get("state") or "").strip().lower()
                playback_format = str(
                    result.get("playback_format") or ""
                ).strip().lower()
                playback_object_path = str(
                    result.get("playback_object_path") or ""
                ).strip()

                if current_state == "ready":
                    canonical_hls_path = (
                        media_paths.build_media_asset_hls_playlist_object_path(
                            media_asset_id
                        )
                    )
                    if playback_format != "hls" or playback_object_path != canonical_hls_path:
                        raise LessonVideoOrientationReprocessError(
                            "ready lesson video orientation reprocess requires canonical HLS playback"
                        )

                    result["stale_hls_asset"] = {
                        "id": media_asset_id,
                        "purpose": result.get("purpose"),
                        "media_type": result.get("media_type"),
                        "playback_object_path": playback_object_path,
                        "playback_format": playback_format,
                    }

                    await cur.execute(
                        """
                        select pg_catalog.set_config(
                          'app.canonical_worker_function_context',
                          'on',
                          true
                        )
                        """
                    )
                    await cur.execute(
                        """
                        with transition as (
                          select clock_timestamp() as transitioned_at
                        )
                        update app.media_assets as ma
                           set state = 'processing'::app.media_state,
                               playback_object_path = null,
                               playback_format = null,
                               error_message = null,
                               failure_reason = null,
                               failure_timestamp = null,
                               processing_attempts = 0,
                               processing_locked_at = null,
                               next_retry_at = transition.transitioned_at,
                               updated_at = transition.transitioned_at
                          from transition
                         where ma.id = %s::uuid
                           and ma.state = 'ready'::app.media_state
                           and ma.purpose = 'lesson_media'::app.media_purpose
                           and ma.media_type = 'video'::app.media_type
                           and exists (
                             select 1
                             from app.lesson_media as lm
                             where lm.id = %s::uuid
                               and lm.media_asset_id = ma.id
                               and lm.display_orientation = %s::app.lesson_video_display_orientation
                           )
                        returning
                            ma.state::text as state,
                            ma.playback_object_path,
                            ma.playback_format,
                            ma.processing_attempts,
                            ma.processing_locked_at,
                            ma.next_retry_at
                        """,
                        (
                            media_asset_id,
                            lesson_media_id,
                            normalized_display_orientation,
                        ),
                    )
                    reprocess_row = await cur.fetchone()
                    await cur.execute(
                        """
                        select pg_catalog.set_config(
                          'app.canonical_worker_function_context',
                          'off',
                          true
                        )
                        """
                    )
                    if not reprocess_row:
                        raise LessonVideoOrientationReprocessError(
                            "ready lesson video orientation reprocess did not update the asset"
                        )
                    result.update(dict(reprocess_row))
                    result["reprocess_triggered"] = True
                    result["preview_ready"] = False
                elif (
                    current_state == "failed"
                    and str(result.get("media_type") or "").strip().lower() == "video"
                    and str(result.get("purpose") or "").strip().lower()
                    == "lesson_media"
                ):
                    await cur.execute(
                        """
                        select
                            requeued.state::text as state,
                            requeued.playback_object_path,
                            requeued.playback_format,
                            requeued.error_message,
                            requeued.failure_reason,
                            requeued.failure_timestamp,
                            requeued.processing_attempts,
                            requeued.processing_locked_at,
                            requeued.next_retry_at
                        from app.canonical_worker_requeue_failed_media_asset(
                            %s::uuid,
                            clock_timestamp()
                        ) as requeued
                        """,
                        (media_asset_id,),
                    )
                    reprocess_row = await cur.fetchone()
                    if not reprocess_row:
                        raise LessonVideoOrientationReprocessError(
                            "failed lesson video orientation reprocess did not requeue the asset"
                        )
                    result.update(dict(reprocess_row))
                    result["reprocess_triggered"] = True
                    result["preview_ready"] = False

                await conn.commit()
                return result
        except Exception:
            await conn.rollback()
            raise


async def reorder_lesson_media(
    lesson_id: str,
    ordered_lesson_media_ids: Sequence[str],
) -> None:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id
                from app.lesson_media
                where lesson_id = %s::uuid
                order by position asc, id asc
                """,
                (lesson_id,),
            )
            rows = await cur.fetchall()
            existing_ids = [str(row["id"]) for row in rows if row.get("id") is not None]
            if set(existing_ids) != set(ordered_lesson_media_ids):
                raise ValueError(
                    "Reorder payload must include every lesson media row exactly once"
                )

            offset = len(ordered_lesson_media_ids)
            for index, current_lesson_media_id in enumerate(
                ordered_lesson_media_ids,
                start=1,
            ):
                await cur.execute(
                    """
                    update app.lesson_media
                    set position = %s
                    where lesson_id = %s::uuid
                      and id = %s::uuid
                    """,
                    (offset + index, lesson_id, current_lesson_media_id),
                )

            for index, current_lesson_media_id in enumerate(
                ordered_lesson_media_ids,
                start=1,
            ):
                await cur.execute(
                    """
                    update app.lesson_media
                    set position = %s
                    where lesson_id = %s::uuid
                      and id = %s::uuid
                    """,
                    (index, lesson_id, current_lesson_media_id),
                )
            await conn.commit()


async def delete_lesson_media(
    lesson_id: str,
    lesson_media_id: str,
) -> dict[str, Any] | None:
    query = """
        delete from app.lesson_media
        where lesson_id = %s::uuid
          and id = %s::uuid
        returning id, lesson_id, media_asset_id, position
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (lesson_id, lesson_media_id))
            row = await cur.fetchone()
            await conn.commit()
    return dict(row) if row else None


async def lesson_media_asset_is_linked(media_asset_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select 1
                from app.lesson_media
                where media_asset_id = %s::uuid
                limit 1
                """,
                (media_asset_id,),
            )
            row = await cur.fetchone()
    return row is not None


async def list_lesson_exercise_media_for_studio(
    exercise_id: str,
) -> Sequence[dict[str, Any]]:
    query = f"""
        select
            lem.id as exercise_media_id,
            lem.exercise_id,
            e.lesson_id,
            l.course_id,
            lem.media_asset_id,
            lem.position,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.exercise_id = %s::uuid
          and e.retired = false
          and l.retired = false
        order by lem.position asc, lem.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_lesson_exercise_media_for_playback(
    exercise_id: str,
) -> Sequence[dict[str, Any]]:
    query = """
        select
            lem.id::text as exercise_media_id,
            lem.exercise_id::text as exercise_id,
            e.lesson_id::text as lesson_id,
            c.id::text as course_id,
            lem.position,
            ma.id::text as media_asset_id,
            ma.exercise_id::text as asset_exercise_id,
            ma.purpose::text as purpose,
            ma.media_type::text as media_type,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.courses as c
          on c.id = l.course_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.exercise_id = %s::uuid
          and e.retired = false
          and l.retired = false
        order by lem.position asc, lem.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_lesson_exercise_media_by_id_for_playback(
    exercise_media_id: str,
) -> dict[str, Any] | None:
    query = """
        select
            lem.id::text as exercise_media_id,
            lem.exercise_id::text as exercise_id,
            e.lesson_id::text as lesson_id,
            c.id::text as course_id,
            lem.position,
            ma.id::text as media_asset_id,
            ma.exercise_id::text as asset_exercise_id,
            ma.purpose::text as purpose,
            ma.media_type::text as media_type,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.courses as c
          on c.id = l.course_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.id = %s::uuid
          and e.retired = false
          and l.retired = false
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_media_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_lesson_exercise_media_by_ids_for_playback(
    exercise_media_ids: Sequence[str],
) -> Sequence[dict[str, Any]]:
    exact_ids = list(exercise_media_ids)
    if not exact_ids:
        return []

    query = """
        select
            lem.id::text as exercise_media_id,
            lem.exercise_id::text as exercise_id,
            e.lesson_id::text as lesson_id,
            c.id::text as course_id,
            lem.position,
            ma.id::text as media_asset_id,
            ma.exercise_id::text as asset_exercise_id,
            ma.purpose::text as purpose,
            ma.media_type::text as media_type,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.courses as c
          on c.id = l.course_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.id = any(%s::uuid[])
          and e.retired = false
          and l.retired = false
        order by lem.position asc, lem.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exact_ids,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_lesson_exercise_media_by_id_for_studio(
    exercise_media_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select
            lem.id as exercise_media_id,
            lem.exercise_id,
            e.lesson_id,
            l.course_id,
            lem.media_asset_id,
            lem.position,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_media_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_lesson_exercise_media_by_ids_for_studio(
    exercise_media_ids: Sequence[str],
) -> Sequence[dict[str, Any]]:
    exact_ids = list(exercise_media_ids)
    if not exact_ids:
        return []

    query = f"""
        select
            lem.id as exercise_media_id,
            lem.exercise_id,
            e.lesson_id,
            l.course_id,
            lem.media_asset_id,
            lem.position,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state,
            ma.playback_object_path,
            ma.playback_format,
            {_MEDIA_ORIGINAL_NAME_SQL},
            (ma.state in ('uploaded', 'ready')) as preview_ready
        from app.lesson_exercise_media as lem
        join app.lesson_exercises as e
          on e.id = lem.exercise_id
        join app.lessons as l
          on l.id = e.lesson_id
        join app.media_assets as ma
          on ma.id = lem.media_asset_id
        where lem.id = any(%s::uuid[])
        order by lem.position asc, lem.id asc
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exact_ids,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def create_lesson_exercise_media(
    *,
    exercise_id: str,
    media_asset_id: str,
    exercise_media_id: str | None = None,
) -> dict[str, Any]:
    new_exercise_media_id = str(exercise_media_id or uuid4())
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select coalesce(max(position), 0) + 1 as next_position
                from app.lesson_exercise_media
                where exercise_id = %s::uuid
                """,
                (exercise_id,),
            )
            position_row = await cur.fetchone()
            position = int(position_row["next_position"]) if position_row else 1
            await cur.execute(
                """
                insert into app.lesson_exercise_media (
                    id,
                    exercise_id,
                    media_asset_id,
                    position
                )
                values (
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s
                )
                """,
                (new_exercise_media_id, exercise_id, media_asset_id, position),
            )
            await conn.commit()
    row = await get_lesson_exercise_media_by_id_for_studio(new_exercise_media_id)
    if row is None:
        raise RuntimeError("created lesson_exercise_media was not returned")
    return row


async def reorder_lesson_exercise_media(
    exercise_id: str,
    ordered_exercise_media_ids: Sequence[str],
) -> None:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id
                from app.lesson_exercise_media
                where exercise_id = %s::uuid
                order by position asc, id asc
                """,
                (exercise_id,),
            )
            rows = await cur.fetchall()
            existing_ids = [str(row["id"]) for row in rows if row.get("id") is not None]
            if set(existing_ids) != set(ordered_exercise_media_ids):
                raise ValueError(
                    "Reorder payload must include every exercise media row exactly once"
                )

            offset = len(ordered_exercise_media_ids)
            for index, current_exercise_media_id in enumerate(
                ordered_exercise_media_ids,
                start=1,
            ):
                await cur.execute(
                    """
                    update app.lesson_exercise_media
                    set position = %s
                    where exercise_id = %s::uuid
                      and id = %s::uuid
                    """,
                    (offset + index, exercise_id, current_exercise_media_id),
                )

            for index, current_exercise_media_id in enumerate(
                ordered_exercise_media_ids,
                start=1,
            ):
                await cur.execute(
                    """
                    update app.lesson_exercise_media
                    set position = %s
                    where exercise_id = %s::uuid
                      and id = %s::uuid
                    """,
                    (index, exercise_id, current_exercise_media_id),
                )
            await conn.commit()


async def delete_lesson_exercise_media(
    exercise_id: str,
    exercise_media_id: str,
) -> dict[str, Any] | None:
    query = """
        delete from app.lesson_exercise_media
        where exercise_id = %s::uuid
          and id = %s::uuid
        returning id, exercise_id, media_asset_id, position
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id, exercise_media_id))
            row = await cur.fetchone()
            await conn.commit()
    return dict(row) if row else None


async def lesson_exercise_media_asset_is_linked(media_asset_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select 1
                from app.lesson_exercise_media
                where media_asset_id = %s::uuid
                limit 1
                """,
                (media_asset_id,),
            )
            row = await cur.fetchone()
    return row is not None


async def exercise_content_references_exercise_media(
    exercise_id: str,
    exercise_media_id: str,
) -> bool:
    query = """
        select exists (
          select 1
          from app.lesson_exercise_contents as lec
          cross join lateral jsonb_array_elements(
            case
              when jsonb_typeof(lec.content_document -> 'blocks') = 'array'
                then lec.content_document -> 'blocks'
              else '[]'::jsonb
            end
          ) as block(item)
          where lec.exercise_id = %s::uuid
            and block.item ->> 'type' = 'media'
            and nullif(trim(block.item ->> 'exercise_media_id'), '') = %s
        ) as referenced
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (exercise_id, exercise_media_id))
            row = await cur.fetchone()
    return bool(row and row.get("referenced"))


async def _park_retired_lesson_positions(
    conn: Any, *, course_id: str, reserved_positions: Sequence[int],
) -> int:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select coalesce(max(position), 0) as maximum from app.lessons "
            "where course_id=%s::uuid", (course_id,),
        )
        row = await cur.fetchone()
        maximum = max(int(row["maximum"]), max(reserved_positions, default=0))
        await cur.execute(
            "select id from app.lessons where course_id=%s::uuid "
            "and retired=true and position=any(%s::integer[]) order by position,id for update",
            (course_id, list(reserved_positions)),
        )
        retired = await cur.fetchall()
        for row in retired:
            maximum += 1
            await cur.execute(
                "update app.lessons set position=%s where id=%s::uuid "
                "and course_id=%s::uuid and retired=true",
                (maximum, row["id"], course_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("Retired lesson position reservation failed")
        return maximum


async def create_lesson(
    *,
    lesson_id: str | None,
    course_id: str,
    lesson_title: str,
    content_markdown: str,
    position: int,
) -> LessonRow:
    new_lesson_id = str(lesson_id or uuid4())
    async with pool.connection() as conn:  # type: ignore
        source_course = await _lock_course_family_transition(conn, course_id, lock_lesson_rows=True)
        review_family_ids = [str(source_course["course_group_id"])] if source_course else []
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select app.living_course_insert_lesson(%s::uuid,%s::uuid,%s,%s)",
                (new_lesson_id, course_id, lesson_title, position),
            )
            await cur.execute(
                """
                insert into app.lesson_contents (lesson_id, content_markdown)
                values (%s::uuid, %s)
                """,
                (new_lesson_id, content_markdown),
            )
            await _finish_review_source_change(conn, review_family_ids, "create_lesson:" + new_lesson_id)
            await conn.commit()
    row = await get_studio_lesson(new_lesson_id)
    if row is None:
        raise RuntimeError("created lesson was not returned")
    return row


async def create_lesson_structure(
    *,
    course_id: str,
    lesson_title: str,
    position: int,
    conn: Any | None = None,
) -> LessonRow:
    new_lesson_id = str(uuid4())

    async def _execute(active_conn: Any) -> LessonRow:
        source_course = await _lock_course_family_transition(active_conn, course_id, lock_lesson_rows=True)
        review_family_ids = [str(source_course["course_group_id"])] if source_course else []
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select app.living_course_insert_lesson(%s::uuid,%s::uuid,%s,%s)",
                (new_lesson_id, course_id, lesson_title, position),
            )
            await cur.execute(
                "select id,course_id,lesson_title,position from app.lessons where id=%s::uuid",
                (new_lesson_id,),
            )
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("created lesson structure was not returned")
        await _finish_review_source_change(active_conn, review_family_ids, "create_lesson:" + new_lesson_id)
        return dict(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        row = await _execute(active_conn)
        await active_conn.commit()
        return row


async def create_custom_drip_row(
    *,
    course_id: str,
    lesson_id: str,
    unlock_offset_days: int,
    conn: Any | None = None,
) -> None:
    query = """
        insert into app.course_custom_drip_lesson_offsets (
            course_id,
            lesson_id,
            unlock_offset_days
        )
        values (
            %s::uuid,
            %s::uuid,
            %s
        )
    """

    async def _execute(active_conn: Any) -> None:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (course_id, lesson_id, unlock_offset_days),
            )

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as active_conn:  # type: ignore
        await _execute(active_conn)
        await active_conn.commit()


async def update_lesson_structure(
    lesson_id: str,
    patch: dict[str, Any],
) -> LessonRow | None:
    def _position_changes(current_position: Any) -> bool:
        if "position" not in patch:
            return False
        requested_position = patch["position"]
        if requested_position is None or current_position is None:
            return requested_position != current_position
        return int(requested_position) != int(current_position)

    assignments: list[str] = []
    params: list[Any] = []
    if "lesson_title" in patch:
        assignments.append("lesson_title = %s")
        params.append(patch["lesson_title"])
    if "position" in patch:
        assignments.append("position = %s")
        params.append(patch["position"])

    async with pool.connection() as conn:  # type: ignore
        try:
            review_family_ids = await _reserve_active_lesson_write(conn, lesson_id=lesson_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id, lesson_title, position
                    from app.lessons
                    where id = %s::uuid
                    limit 1
                    """,
                    (lesson_id,),
                )
                current_row = await cur.fetchone()
                if current_row is None:
                    await _finish_review_source_change(conn, review_family_ids, "update_lesson_structure:" + lesson_id)
                    await conn.commit()
                    return None

                course_id = str(current_row["course_id"])
                if _position_changes(current_row["position"]):
                    await _acquire_course_transition_lock(
                        conn,
                        scope="course",
                        key=course_id,
                    )
                    if await course_schedule_is_locked(course_id, conn=conn):
                        raise CourseScheduleLockedError(course_id)

                if assignments:
                    await cur.execute(
                        f"""
                        update app.lessons
                        set {", ".join(assignments)}
                        where id = %s::uuid
                        returning id, course_id, lesson_title, position
                        """,
                        (*params, lesson_id),
                    )
                    row = await cur.fetchone()
                    if _position_changes(current_row["position"]):
                        await cur.execute(
                            """
                            select
                                l.id::text as lesson_id,
                                offsets.unlock_offset_days
                            from app.lessons as l
                            join app.course_custom_drip_lesson_offsets as offsets
                              on offsets.lesson_id = l.id
                             and offsets.course_id = l.course_id
                            where l.course_id = %s::uuid and l.retired = false
                            order by l.position asc, l.id asc
                            """,
                            (course_id,),
                        )
                        offset_rows = [
                            dict(offset_row) for offset_row in await cur.fetchall()
                        ]
                        _assert_custom_drip_offsets_nondecreasing(
                            [
                                (
                                    str(offset_row["lesson_id"]),
                                    int(offset_row["unlock_offset_days"]),
                                )
                                for offset_row in offset_rows
                            ]
                        )
                else:
                    row = current_row
            await _finish_review_source_change(conn, review_family_ids, "update_lesson_structure:" + lesson_id)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return dict(row) if row else None


async def update_lesson_content(
    lesson_id: str,
    content_markdown: str,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore
        review_family_ids = await _reserve_active_lesson_write(conn, lesson_id=lesson_id)
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select id from app.lessons where id = %s::uuid limit 1",
                (lesson_id,),
            )
            lesson_row = await cur.fetchone()
            if lesson_row is None:
                return None

            await cur.execute(
                """
                insert into app.lesson_contents (lesson_id, content_markdown)
                values (%s::uuid, %s)
                on conflict (lesson_id)
                do update set content_markdown = excluded.content_markdown
                returning lesson_id, content_markdown
                """,
                (lesson_id, content_markdown),
            )
            row = await cur.fetchone()
            await _finish_review_source_change(conn, review_family_ids, "update_lesson_content:" + lesson_id)
            await conn.commit()
    return dict(row) if row else None


async def update_lesson_content_if_current(
    lesson_id: str,
    content_markdown: str,
    *,
    expected_content_markdown: str,
) -> dict[str, Any] | None:
    query = """
        with target_lesson as (
            select id
            from app.lessons
            where id = %s::uuid
        ),
        current_content as (
            select content_markdown
            from app.lesson_contents
            where lesson_id = %s::uuid
        ),
        updated_content as (
            insert into app.lesson_contents (lesson_id, content_markdown)
            select target_lesson.id, %s
            from target_lesson
            where coalesce(
                (select current_content.content_markdown from current_content),
                ''
            ) = %s
            on conflict (lesson_id)
            do update set content_markdown = excluded.content_markdown
            where app.lesson_contents.content_markdown = %s
            returning lesson_id, content_markdown
        )
        select lesson_id, content_markdown
        from updated_content
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        review_family_ids = await _reserve_active_lesson_write(conn, lesson_id=lesson_id)
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    lesson_id,
                    lesson_id,
                    content_markdown,
                    expected_content_markdown,
                    expected_content_markdown,
                ),
            )
            row = await cur.fetchone()
            await _finish_review_source_change(conn, review_family_ids, "update_lesson_content_if_current:" + lesson_id)
            await conn.commit()
    return dict(row) if row else None


async def update_lesson(lesson_id: str, patch: dict[str, Any]) -> LessonRow | None:
    del lesson_id, patch
    raise RuntimeError(
        "Legacy mixed lesson update is disabled; use separate structure and content surfaces"
    )


def _assert_custom_drip_offsets_nondecreasing(
    rows: Sequence[tuple[str, int]],
) -> None:
    if not rows:
        return
    if int(rows[0][1]) != 0:
        raise ValueError(
            "Custom drip schedule reorder must keep the first lesson at "
            "unlock offset 0"
        )
    previous_offset_days = 0
    for _lesson_id, raw_offset_days in rows:
        offset_days = int(raw_offset_days)
        if offset_days < previous_offset_days:
            raise ValueError(
                "Custom drip schedule reorder must keep unlock offsets "
                "nondecreasing by lesson order"
            )
        previous_offset_days = offset_days


async def reorder_lessons(
    course_id: str,
    ordered_lesson_ids: Sequence[str],
) -> Sequence[LessonRow]:
    def _validate_custom_drip_identity_offsets(
        *,
        rows: Sequence[dict[str, Any]],
        expected_lesson_ids: Sequence[str],
        phase: str,
    ) -> None:
        expected_ids = [str(lesson_id) for lesson_id in expected_lesson_ids]
        expected_id_set = set(expected_ids)
        offset_ids = [
            str(row["lesson_id"])
            for row in rows
            if row.get("lesson_id") is not None
        ]

        if (
            len(rows) != len(expected_ids)
            or len(offset_ids) != len(rows)
            or len(set(offset_ids)) != len(offset_ids)
            or set(offset_ids) != expected_id_set
        ):
            raise ValueError(
                f"Custom drip schedule {phase} failed: one offset row per lesson required"
            )

        for row in rows:
            raw_offset = row.get("unlock_offset_days")
            if raw_offset is None:
                raise ValueError(
                    f"Custom drip schedule {phase} failed: offsets must be complete "
                    "and attached to lesson identities"
                )
            try:
                offset_days = int(raw_offset)
            except (TypeError, ValueError):
                raise ValueError(
                    f"Custom drip schedule {phase} failed: offsets must be complete "
                    "and attached to lesson identities"
                ) from None

            if offset_days < 0:
                raise ValueError(
                    f"Custom drip schedule {phase} failed: offsets must be complete "
                    "and attached to lesson identities"
                )

    async with pool.connection() as conn:  # type: ignore
        try:
            source_course = await _lock_course_family_transition(conn, course_id, lock_lesson_rows=True)
            review_family_ids = [str(source_course["course_group_id"])] if source_course else []

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id, lesson_title, position
                    from app.lessons
                    where course_id = %s::uuid
                      and retired = false
                    order by position asc, id asc
                    for update
                    """,
                    (course_id,),
                )
                existing_rows = [dict(row) for row in await cur.fetchall()]
                existing_ids = [
                    str(row["id"])
                    for row in existing_rows
                    if row.get("id") is not None
                ]
                requested_ids = [
                    str(lesson_id).strip()
                    for lesson_id in ordered_lesson_ids
                    if str(lesson_id).strip()
                ]

                if (
                    len(requested_ids) != len(ordered_lesson_ids)
                    or len(set(requested_ids)) != len(requested_ids)
                    or set(requested_ids) != set(existing_ids)
                ):
                    raise ValueError(
                        "Reorder payload must include every lesson in the course exactly once"
                    )

                await cur.execute("select app.living_course_freeze_legacy_dates(%s::uuid)", (course_id,))
                await cur.execute(
                    """
                    select course_id
                    from app.course_custom_drip_configs
                    where course_id = %s::uuid
                    for update
                    """,
                    (course_id,),
                )
                custom_drip_config = await cur.fetchone()
                has_custom_drip = custom_drip_config is not None

                if has_custom_drip:
                    await cur.execute(
                        """
                        select
                            offsets.lesson_id::text as lesson_id,
                            offsets.unlock_offset_days
                        from app.course_custom_drip_lesson_offsets as offsets
                        join app.lessons as l
                          on l.id = offsets.lesson_id
                         and l.course_id = offsets.course_id
                        where offsets.course_id = %s::uuid
                          and l.retired = false
                        order by l.position asc nulls last, offsets.lesson_id asc
                        for update of offsets
                        """,
                        (course_id,),
                    )
                    current_offset_rows = [
                        dict(row) for row in await cur.fetchall()
                    ]
                    _validate_custom_drip_identity_offsets(
                        rows=current_offset_rows,
                        expected_lesson_ids=existing_ids,
                        phase="preflight",
                    )
                    await cur.execute(
                        """
                        select
                            set_config(
                                'app.lesson_reorder_authority',
                                'whole_course_existing_lesson_reorder',
                                true
                            ),
                            set_config(
                                'app.lesson_reorder_course_id',
                                %s,
                                true
                            )
                        """,
                        (course_id,),
                    )

                max_position = await _park_retired_lesson_positions(
                    conn, course_id=course_id,
                    reserved_positions=list(range(1, len(requested_ids) + 1)),
                )
                temp_start = max(max_position, len(existing_rows)) + 1

                # Move every lesson into a high temporary range first so the final
                # contiguous assignment cannot collide with existing positions.
                for index, lesson_id in enumerate(requested_ids):
                    await cur.execute(
                        """
                        update app.lessons
                        set position = %s
                        where id = %s::uuid
                          and course_id = %s::uuid
                        """,
                        (temp_start + index, lesson_id, course_id),
                    )
                    if cur.rowcount != 1:
                        raise RuntimeError("Lesson reorder temporary update failed")

                # Assign the requested final order as canonical contiguous positions.
                for index, lesson_id in enumerate(requested_ids, start=1):
                    await cur.execute(
                        """
                        update app.lessons
                        set position = %s
                        where id = %s::uuid
                          and course_id = %s::uuid
                        """,
                        (index, lesson_id, course_id),
                    )
                    if cur.rowcount != 1:
                        raise RuntimeError("Lesson reorder final update failed")

                if has_custom_drip:
                    await cur.execute(
                        """
                        select
                            l.id::text as lesson_id,
                            offsets.unlock_offset_days
                        from app.lessons as l
                        join app.course_custom_drip_lesson_offsets as offsets
                          on offsets.lesson_id = l.id
                         and offsets.course_id = l.course_id
                        where l.course_id = %s::uuid
                          and l.retired = false
                        order by l.position asc, l.id asc
                        """,
                        (course_id,),
                    )
                    final_offset_rows = [dict(row) for row in await cur.fetchall()]

                    # Post-reorder validation proves offsets still belong to the
                    # same lesson identities before the deferred trigger runs.
                    _validate_custom_drip_identity_offsets(
                        rows=final_offset_rows,
                        expected_lesson_ids=requested_ids,
                        phase="post-reorder",
                    )
                    _assert_custom_drip_offsets_nondecreasing(
                        [
                            (
                                str(row["lesson_id"]),
                                int(row["unlock_offset_days"]),
                            )
                            for row in final_offset_rows
                        ]
                    )
                    await cur.execute(
                        "select app.assert_course_custom_drip_schedule(%s::uuid)",
                        (course_id,),
                    )

                await cur.execute(
                    """
                    select id, course_id, lesson_title, position
                    from app.lessons
                    where course_id = %s::uuid
                      and retired = false
                    order by position asc, id asc
                    """,
                    (course_id,),
                )
                ordered_rows = [dict(row) for row in await cur.fetchall()]
            await _finish_review_source_change(conn, review_family_ids, "reorder_lessons:" + course_id)
            await conn.commit()
            return ordered_rows
        except Exception:
            await conn.rollback()
            raise


async def _lesson_destructive_delete_blocker(
    *,
    lesson_id: str,
    course_id: str,
    conn: Any,
) -> str | None:
    query = """
        select
            exists (
                select 1
                from app.lesson_completions as lc
                where lc.lesson_id = %s::uuid
            ) as has_lesson_completions,
            exists (
                select 1
                from app.course_enrollments as ce
                where ce.course_id = %s::uuid
            ) as has_course_enrollments,
            exists (
                select 1
                from app.lesson_media as lm
                where lm.lesson_id = %s::uuid
            ) as has_lesson_media,
            exists (
                select 1
                from app.lesson_exercises as e
                where e.lesson_id = %s::uuid
            ) as has_lesson_exercises,
            exists (
                select 1
                from app.lesson_exercises as e
                join app.lesson_exercise_media as em
                  on em.exercise_id = e.id
                where e.lesson_id = %s::uuid
            ) as has_lesson_exercise_media
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (lesson_id, course_id, lesson_id, lesson_id, lesson_id),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    for column, reason_code in (
        ("has_lesson_completions", "lesson_completion_exists"),
        ("has_course_enrollments", "course_enrollment_exists"),
        ("has_lesson_media", "lesson_media_exists"),
        ("has_lesson_exercises", "lesson_exercise_exists"),
        ("has_lesson_exercise_media", "lesson_exercise_media_exists"),
    ):
        if bool(row.get(column)):
            return reason_code
    return None


async def delete_lesson(lesson_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        try:
            review_family_ids = await _reserve_active_lesson_write(conn, lesson_id=lesson_id)
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select id, course_id
                    from app.lessons
                    where id = %s::uuid
                    for update
                    """,
                    (lesson_id,),
                )
                lesson_row = await cur.fetchone()
            if lesson_row is None:
                await conn.rollback()
                return False

            course_id = str(lesson_row["course_id"])
            await _acquire_course_transition_lock(
                conn,
                scope="course",
                key=course_id,
            )
            blocker = await _lesson_destructive_delete_blocker(
                lesson_id=lesson_id,
                course_id=course_id,
                conn=conn,
            )
            if blocker is not None:
                await conn.rollback()
                raise DestructiveDeleteBlockedError(
                    target="lesson",
                    target_id=lesson_id,
                    course_id=course_id,
                    reason_code=blocker,
                )

            await _retire_lesson_before_removal(conn, lesson_id, review_family_ids)
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from app.lesson_contents where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lesson_media where lesson_id = %s::uuid",
                    (lesson_id,),
                )
                await cur.execute(
                    "delete from app.lessons where id = %s::uuid",
                    (lesson_id,),
                )
                deleted = cur.rowcount > 0
            await _finish_review_source_change(conn, review_family_ids, "delete_lesson:" + lesson_id)
            await conn.commit()
            return deleted
        except Exception:
            await conn.rollback()
            raise


async def create_course_enrollment(
    *,
    user_id: str,
    course_id: str,
    source: str,
    enrollment_origin: str,
    conn: Any | None = None,
    enrollment_id: str | None = None,
) -> dict[str, Any]:
    enrollment_id = enrollment_id or str(uuid4())
    query = """
        select
            ce.id,
            ce.user_id,
            ce.course_id,
            ce.source::text as source,
            ce.granted_at,
            ce.drip_started_at,
            ce.current_unlock_position,
            app.compute_enrollment_next_lesson_unlock_at(
                ce.user_id,
                ce.course_id,
                ce.drip_started_at
            ) as next_unlock_at
        from app.canonical_create_course_enrollment(
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::app.course_enrollment_source,
            clock_timestamp(),
            %s::app.course_enrollment_origin
        ) as ce
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (enrollment_id, user_id, course_id, source, enrollment_origin),
            )
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("canonical course enrollment was not returned")
        enrollment = dict(row)
        if str(enrollment.get("source") or "").strip().lower() == "intro":
            from ..services import intro_enrollment_lesson_basis_service

            await intro_enrollment_lesson_basis_service.capture_after_intro_enrollment_safely(
                intro_enrollment_id=str(enrollment["id"]),
                trigger_source="course_repository_intro_enrollment_created",
                conn=active_conn,
            )
        return enrollment

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        try:
            row = await _execute(active_conn)
            await active_conn.commit()
            return row
        except Exception:
            await active_conn.rollback()
            raise


async def revoke_course_enrollment(
    user_id: str,
    course_id: str,
    *,
    excluding_order_id: str | None = None,
    conn: Any | None = None,
) -> bool:
    async def _execute(active_conn: Any) -> bool:
        await course_achievements.prepare_mutation(
            conn=active_conn, subject_ids=[user_id], course_ids=[course_id],
        )
        if await _has_remaining_paid_course_purchase(
            user_id,
            course_id,
            excluding_order_id=excluding_order_id,
            conn=active_conn,
        ):
            return False

        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                delete from app.course_enrollments
                where user_id = %s::uuid
                  and course_id = %s::uuid
                  and source = 'purchase'::app.course_enrollment_source
                """,
                (user_id, course_id),
            )
            deleted = cur.rowcount > 0
        return deleted

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        deleted = await _execute(active_conn)
        await active_conn.commit()
        return deleted


async def _has_remaining_paid_course_purchase(
    user_id: str,
    course_id: str,
    *,
    excluding_order_id: str | None = None,
    conn: Any | None = None,
) -> bool:
    direct_query = """
        select 1
        from app.orders as o
        where o.user_id = %s::uuid
          and o.status = 'paid'
          and o.course_id = %s::uuid
          and (%s::uuid is null or o.id <> %s::uuid)
        union all
        select 1 from app.orders o where o.user_id=%s::uuid and o.status='paid'
          and (%s::uuid is null or o.id<>%s::uuid) and (
           exists (select 1 from app.bundle_order_courses b where b.order_id=o.id and b.course_id=%s::uuid)
           or exists (select 1 from app.special_offer_order_courses s
                      where s.order_id=o.id and s.course_id=%s::uuid
                        and (not (o.metadata ? 'education_package_terms')
                             or o.metadata->'education_fulfillment'->'course_ids' ? %s)))
        limit 1
    """
    bundle_query = """
        select 1
        from app.orders as o
        join app.course_bundle_courses as cbc
          on cbc.bundle_id::text = o.metadata->>'bundle_id'
        where o.user_id = %s::uuid
          and o.status = 'paid'
          and o.order_type::text = 'bundle'
          and not exists (select 1 from app.bundle_order_courses b where b.order_id=o.id)
          and cbc.course_id = %s::uuid
          and (%s::uuid is null or o.id <> %s::uuid)
        limit 1
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                direct_query,
                (user_id, course_id, excluding_order_id, excluding_order_id,
                 user_id, excluding_order_id, excluding_order_id, course_id, course_id, str(course_id)),
            )
            if await cur.fetchone() is not None:
                return True

            await cur.execute("select to_regclass('app.course_bundle_courses')")
            bundle_table = await cur.fetchone()
            if not bundle_table or bundle_table[0] is None:
                return False

            await cur.execute(
                bundle_query,
                (user_id, course_id, excluding_order_id, excluding_order_id),
            )
            return await cur.fetchone() is not None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


# --- Read-path repair of the drip unlock invariant --------------------------
#
# The learner-visible symptom of a broken drip is a passed unlock date sitting
# next to a lock. The read path already computes that date (lesson_release_unlock_at
# above) and already knows whether access exists (identity_access_granted), so it
# is holding both halves of a detected invariant violation and rendering a lock
# anyway. This repairs it instead.
#
# The gate is deliberately narrow and lives entirely in SQL: the `target` CTE
# yields no row unless the lesson is genuinely overdue AND has no access row, and
# the lateral therefore never executes in the ordinary case. A lesson whose
# unlock is still in the future cannot reach the writer through here at all —
# that is the property that keeps paid content from opening early, and it is
# enforced twice, once by this gate and once by the writer's own due_now CTE.
#
# The write goes through app.canonical_worker_grant_due_enrollment_lesson_access,
# the single grant authority, with the read path's own grant_source so repairs
# stay countable. See V2_0141.
REPAIR_GRANT_SOURCE = "read_path_repair_grant"

_REPAIR_OVERDUE_LESSON_ACCESS = """
    with target as (
        select ce.id as enrollment_id
        from app.course_enrollments as ce
        where ce.user_id = %(user_id)s::uuid
          and ce.course_id = %(course_id)s::uuid
          and app.enrollment_lesson_due_at(ce.id, %(lesson_id)s::uuid) <= now()
          and not exists (
              select 1
              from app.enrollment_lesson_access as ela
              where ela.user_id = ce.user_id
                and ela.course_id = ce.course_id
                and ela.lesson_id = %(lesson_id)s::uuid
          )
    )
    select granted.lesson_id::text,
           granted.lesson_position,
           granted.due_at
    from target
    cross join lateral app.canonical_worker_grant_due_enrollment_lesson_access(
        target.enrollment_id,
        now(),
        %(grant_source)s::text
    ) as granted
    order by granted.lesson_position asc, granted.lesson_id asc
"""


async def repair_overdue_lesson_access(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    """Grant access the drip worker owed this learner but never wrote.

    Returns the lessons actually granted, which is empty in every ordinary case:
    the lesson is not overdue, or access already exists, or another request won
    the race. Callers must treat an exception here as "render the old way", never
    as a failed read — repairing is a bonus, serving the lesson is the job.
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor() as cur:
            await cur.execute(
                _REPAIR_OVERDUE_LESSON_ACCESS,
                {
                    "user_id": user_id,
                    "course_id": course_id,
                    "lesson_id": lesson_id,
                    "grant_source": REPAIR_GRANT_SOURCE,
                },
            )
            rows = await cur.fetchall()
        return [
            {
                "lesson_id": str(row[0]),
                "lesson_position": int(row[1]) if row[1] is not None else None,
                "due_at": row[2],
            }
            for row in rows
        ]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:
        granted = await _execute(active_conn)
        await active_conn.commit()
        return granted
