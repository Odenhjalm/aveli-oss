from __future__ import annotations

from typing import Any

from psycopg import Error as PsycopgError
from psycopg.rows import dict_row

from ..db import pool
from . import course_achievements


class LessonCompletionAlreadyExistsError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("lesson completion already exists")


class LessonCompletionUnknownUserError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("lesson completion user does not exist")


class LessonCompletionInvalidLessonCourseError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("lesson completion lesson/course pair is invalid")


class LessonCompletionInvalidSourceError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("lesson completion source is invalid")


_LESSON_COMPLETION_COLUMNS = """
    id,
    user_id,
    course_id,
    lesson_id,
    completed_at,
    completion_source
"""


def _constraint_name(exc: PsycopgError) -> str | None:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None)


def _map_create_lesson_completion_error(
    exc: PsycopgError,
) -> RuntimeError | None:
    constraint_name = _constraint_name(exc)
    if constraint_name == "lesson_completions_user_id_lesson_id_key":
        return LessonCompletionAlreadyExistsError()
    if constraint_name == "lesson_completions_user_id_fkey":
        return LessonCompletionUnknownUserError()
    if constraint_name == "lesson_completions_lesson_id_course_id_fkey":
        return LessonCompletionInvalidLessonCourseError()
    if constraint_name == "lesson_completions_completion_source_check":
        return LessonCompletionInvalidSourceError()
    return None


async def create_lesson_completion(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    completion_source: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    query = f"""
        insert into app.lesson_completions (
            user_id,
            course_id,
            lesson_id,
            completion_source
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s
        )
        returning
            {_LESSON_COMPLETION_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        await course_achievements.prepare_mutation(
            conn=active_conn, subject_ids=[user_id], course_ids=[course_id],
        )
        try:
            # A duplicate may follow a concurrent caller's committed INSERT.
            # Roll back only this INSERT so the service can reread the winner
            # in its existing transaction, with its preparation and locks intact.
            async with active_conn.transaction():
                async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    await cur.execute(
                        query,
                        (user_id, course_id, lesson_id, completion_source),
                    )
                    row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_create_lesson_completion_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise

        if row is None:
            raise RuntimeError("lesson completion insert did not return a row")
        return dict(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        row = await _execute(active_conn)
        await active_conn.commit()
        return row


async def get_lesson_completion(
    *,
    user_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = f"""
        select
            {_LESSON_COMPLETION_COLUMNS}
        from app.lesson_completions
        where user_id = %s::uuid
          and lesson_id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, lesson_id))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def list_course_lesson_completions(
    *,
    user_id: str,
    course_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = f"""
        select
            {_LESSON_COMPLETION_COLUMNS}
        from app.lesson_completions
        where user_id = %s::uuid
          and course_id = %s::uuid
        order by completed_at asc, lesson_id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_id))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def get_intro_final_lesson_auto_completion_candidate(
    *,
    enrollment_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.drip_started_at,
                ce.granted_at,
                c.drip_interval_days,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.id = %s::uuid
              and c.required_enrollment_source = 'intro'::app.course_enrollment_source
              and ce.source = c.required_enrollment_source
            limit 1
        ),
        required_lessons as (
            select
                l.id,
                l.position
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.created_at <= e.granted_at
             and l.retired = false
        ),
        final_lesson as (
            select
                rl.id,
                rl.position
            from required_lessons as rl
            where rl.position = (
                select max(position)
                from required_lessons
            )
            order by rl.id asc
            limit 1
        )
        select
            e.id as enrollment_id,
            e.user_id,
            e.course_id,
            e.drip_started_at,
            fl.id as final_lesson_id,
            case e.drip_mode
                when 'no_drip_immediate_access' then e.drip_started_at
                when 'custom_lesson_offsets' then (
                    select
                        e.drip_started_at
                        + make_interval(days => offsets.unlock_offset_days)
                    from app.course_custom_drip_lesson_offsets as offsets
                    where offsets.course_id = e.course_id
                      and offsets.lesson_id = fl.id
                    limit 1
                )
                else
                    case
                        when e.drip_interval_days is null
                          or e.drip_interval_days <= 0 then null
                        else e.drip_started_at
                            + make_interval(
                                days => (fl.position - 1) * e.drip_interval_days
                              )
                    end
            end as final_unlock_at,
            (
                select count(*)::integer
                from required_lessons
            ) as required_lesson_count,
            (
                select count(*)::integer
                from required_lessons as rl
                where rl.id <> fl.id
            ) as prior_required_lesson_count,
            (
                select count(lc.id)::integer
                from required_lessons as rl
                left join app.lesson_completions as lc
                  on lc.user_id = e.user_id
                 and lc.course_id = e.course_id
                 and lc.lesson_id = rl.id
            ) as completed_required_lesson_count,
            (
                select count(lc.id)::integer
                from required_lessons as rl
                left join app.lesson_completions as lc
                  on lc.user_id = e.user_id
                 and lc.course_id = e.course_id
                 and lc.lesson_id = rl.id
                where rl.id <> fl.id
            ) as completed_prior_required_lesson_count
        from enrollment as e
        join final_lesson as fl
          on true
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (enrollment_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


__all__ = [
    "LessonCompletionAlreadyExistsError",
    "LessonCompletionInvalidLessonCourseError",
    "LessonCompletionInvalidSourceError",
    "LessonCompletionUnknownUserError",
    "create_lesson_completion",
    "get_intro_final_lesson_auto_completion_candidate",
    "get_lesson_completion",
    "list_course_lesson_completions",
]
