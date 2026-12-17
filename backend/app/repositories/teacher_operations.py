from __future__ import annotations

from typing import Any, Sequence

from psycopg.rows import dict_row

from ..db import pool


def _uuid_filter_clause(
    column: str,
    values: Sequence[str] | None,
    params: list[Any],
) -> str:
    if values is None:
        return ""
    normalized = [str(value).strip() for value in values if str(value).strip()]
    if not normalized:
        return " and false"
    params.append(normalized)
    return f" and {column} = any(%s::uuid[])"


async def list_teacher_learner_rows(
    *,
    teacher_id: str,
    course_ids: Sequence[str] | None = None,
    course_family_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    params: list[Any] = [teacher_id]
    course_filter = _uuid_filter_clause("c.id", course_ids, params)
    family_filter = _uuid_filter_clause("c.course_group_id", course_family_ids, params)
    query = f"""
        with scoped_courses as (
            select
                c.id,
                c.slug,
                c.title,
                c.teacher_id,
                c.course_group_id,
                c.group_position,
                c.visibility::text as visibility,
                c.content_ready,
                c.required_enrollment_source::text as required_enrollment_source,
                c.sellable,
                app.resolve_course_drip_mode(c.id) as drip_mode,
                exists (
                    select 1
                    from app.course_enrollments as lock_ce
                    where lock_ce.course_id = c.id
                ) as schedule_locked
            from app.courses as c
            where c.teacher_id = %s::uuid
            {course_filter}
            {family_filter}
        ),
        enrollments as (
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
            join scoped_courses as sc
              on sc.id = ce.course_id
        ),
        lesson_counts as (
            select
                e.id as enrollment_id,
                count(l.id)::integer as total_lesson_count,
                count(ela.lesson_id)::integer as available_lesson_count
            -- The denominator is the course as it stands, not as it stood when
            -- she enrolled. `l.created_at <= e.granted_at` used to sit here and
            -- hid a late-added lesson from BOTH sides of the ratio: a learner
            -- missing one showed as 16 of 16, and the coverage looked perfect.

            -- lesson hidden this way, and it is how the four-lesson gap in
            -- "Spirituell coach steg 2 av 3" stayed invisible for four weeks.
            -- `icsp_any_complete_intro_drip_amendment_contract.md` §3.2 states
            -- the rule directly — "freezing the denominator at enrollment time
            -- is a different rule, and no authority states it" — and its
            -- ratification records the filter as deliberately not adopted.
            from enrollments as e
            left join app.lessons as l
              on l.course_id = e.course_id
             and l.retired = false
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = l.id
            group by e.id
        ),
        completion_counts as (
            select
                e.id as enrollment_id,
                count(lc.id)::integer as completed_lesson_count,
                max(lc.completed_at) as latest_completed_at
            from enrollments as e
            left join app.lesson_completions as lc
              on lc.user_id = e.user_id
             and lc.course_id = e.course_id
            group by e.id
        ),
        current_lesson as (
            select distinct on (e.id)
                e.id as enrollment_id,
                l.id::text as lesson_id,
                l.lesson_title,
                l.position,
                (ela.lesson_id is not null) as identity_access_granted,
                (lc.id is not null) as completed
            -- Same filter, same removal. While it stood, a lesson added after
            -- she enrolled could never be reported as her current one, so the
            -- teacher could not see the lesson her learner was stopped in front
            -- of even when looking straight at her.
            from enrollments as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.retired = false
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = l.id
            left join app.lesson_completions as lc
              on lc.user_id = e.user_id
             and lc.course_id = e.course_id
             and lc.lesson_id = l.id
            where lc.id is null
            order by
                e.id,
                case when ela.lesson_id is not null then 0 else 1 end,
                l.position asc,
                l.id asc
        )
            select
                e.id::text as enrollment_id,
                e.user_id::text as learner_id,
                nullif(btrim(p.display_name), '') as learner_display_name,
                e.course_id::text as course_id,
            e.source,
            e.granted_at,
            e.drip_started_at,
            e.current_unlock_position,
            e.next_unlock_at,
            sc.slug,
            sc.title,
            sc.course_group_id::text as course_group_id,
            sc.group_position,
            sc.visibility,
            sc.content_ready,
            sc.required_enrollment_source,
            sc.sellable,
            sc.drip_mode,
            sc.schedule_locked,
            coalesce(lc.total_lesson_count, 0)::integer as total_lesson_count,
            coalesce(lc.available_lesson_count, 0)::integer as available_lesson_count,
            coalesce(cc.completed_lesson_count, 0)::integer
                as completed_lesson_count,
            cc.latest_completed_at,
            cls.last_opened_at,
            cls.update_source as continue_learning_update_source,
            current_lesson.lesson_id as current_lesson_id,
            current_lesson.lesson_title as current_lesson_title,
            current_lesson.position as current_lesson_position,
            coalesce(current_lesson.identity_access_granted, false)
                as current_lesson_access_granted,
            (
                e.source = sc.required_enrollment_source
                or (
                    sc.required_enrollment_source = 'purchase'
                    and e.source in ('invitation', 'teacher_manual_grant')
                )
            ) as enrollment_source_grants_access,
            (
                sc.visibility = 'public'
                and sc.content_ready is true
            ) as course_renderable
        from enrollments as e
        join scoped_courses as sc
          on sc.id = e.course_id
        join app.auth_subjects as a
          on a.user_id = e.user_id
         and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
        left join app.profiles as p
          on p.user_id = e.user_id
        left join app.learner_continue_learning_state as cls
          on cls.user_id = e.user_id
         and cls.course_id = e.course_id
        left join lesson_counts as lc
          on lc.enrollment_id = e.id
        left join completion_counts as cc
          on cc.enrollment_id = e.id
        left join current_lesson
          on current_lesson.enrollment_id = e.id
        order by
            sc.slug asc,
            sc.group_position asc,
            lower(coalesce(p.display_name, e.user_id::text)) asc,
            e.user_id asc,
            e.id asc
    """

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_teacher_learner_row(
    *,
    teacher_id: str,
    learner_id: str,
    course_id: str,
) -> dict[str, Any] | None:
    rows = await list_teacher_learner_rows(
        teacher_id=teacher_id,
        course_ids=[course_id],
    )
    for row in rows:
        if str(row.get("learner_id")) == learner_id:
            return row
    return None


async def list_teacher_lesson_timeline(
    *,
    teacher_id: str,
    learner_id: str,
    course_id: str,
) -> list[dict[str, Any]]:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.granted_at
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where c.teacher_id = %s::uuid
              and ce.user_id = %s::uuid
              and ce.course_id = %s::uuid
            limit 1
        )
        select
            l.id::text as lesson_id,
            l.lesson_title as title,
            l.position,
            lc.id::text as completion_id,
            lc.completed_at,
            lc.completion_source::text as completion_source,
            (ela.lesson_id is not null) as identity_access_granted
        -- Same filter, same removal. The per-lesson list is where a teacher
        -- would go to find out which lesson is missing; while it stood, the
        -- missing lesson was the one row the list could not contain.
        from enrollment as e
        join app.lessons as l
          on l.course_id = e.course_id
         and l.retired = false
        left join app.enrollment_lesson_access as ela
          on ela.user_id = e.user_id
         and ela.course_id = e.course_id
         and ela.lesson_id = l.id
        left join app.lesson_completions as lc
          on lc.user_id = e.user_id
         and lc.course_id = e.course_id
         and lc.lesson_id = l.id
        order by l.position asc, l.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id, learner_id, course_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def count_teacher_learners_by_course(
    *,
    teacher_id: str,
    course_ids: Sequence[str] | None = None,
    course_family_ids: Sequence[str] | None = None,
) -> dict[str, int]:
    params: list[Any] = [teacher_id]
    course_filter = _uuid_filter_clause("c.id", course_ids, params)
    family_filter = _uuid_filter_clause("c.course_group_id", course_family_ids, params)
    query = f"""
        select
            c.id::text as course_id,
            count(distinct ce.user_id)::integer as learner_count
        from app.courses as c
        left join app.course_enrollments as ce
          on ce.course_id = c.id
        where c.teacher_id = %s::uuid
        {course_filter}
        {family_filter}
        group by c.id
        order by c.id
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    return {str(row["course_id"]): int(row["learner_count"]) for row in rows}


__all__ = [
    "count_teacher_learners_by_course",
    "get_teacher_learner_row",
    "list_teacher_learner_rows",
    "list_teacher_lesson_timeline",
]
