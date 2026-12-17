from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


TeacherCourseFamilyOperationalSourceRow = dict[str, Any]


async def list_teacher_course_family_operational_source_rows(
    teacher_id: str,
) -> list[TeacherCourseFamilyOperationalSourceRow]:

    query = """
        with owned_families as (
            select
                family.id,
                family.name,
                family.teacher_id,
                family.created_at,
                count(course_row.id)::integer as course_count
            from app.course_families as family
            left join app.courses as course_row
              on course_row.course_group_id = family.id
            where family.teacher_id = %s::uuid
            group by
                family.id,
                family.name,
                family.teacher_id,
                family.created_at
        ),
        canonically_ordered_families as (
            select
                family.*,
                row_number() over (
                    order by
                        lower(family.name) asc,
                        family.created_at asc,
                        family.id asc
                )::integer as canonical_order
            from owned_families as family
        )
        select
            family.id::text as course_family_id,
            family.name as course_family_name,
            family.teacher_id::text as teacher_id,
            family.created_at as course_family_created_at,
            family.canonical_order as course_family_order,
            family.course_count,
            classroom_row.id::text as classroom_id,
            classroom_row.course_group_id::text as classroom_course_family_id,
            classroom_row.lifecycle_status::text as classroom_lifecycle_status,
            participant.participant_role::text as participant_role,
            participant.participant_status::text as participant_status
        from canonically_ordered_families as family
        left join app.classrooms as classroom_row
          on classroom_row.course_group_id = family.id
        left join app.classroom_participants as participant
          on participant.classroom_id = classroom_row.id
         and participant.subject_id = %s::uuid
        order by
            family.canonical_order asc,
            classroom_row.created_at asc nulls last,
            classroom_row.id asc nulls last
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id, teacher_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
