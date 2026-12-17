from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


AudienceCourseFamilyOptionRow = dict[str, Any]
AudienceGroupOptionRow = dict[str, Any]


async def list_active_course_family_options(
    *,
    teacher_id: str,
) -> list[AudienceCourseFamilyOptionRow]:
    query = """
        select
            family.id::text as course_family_id,
            family.name as label
          from app.classrooms as classroom
          join app.course_families as family
            on family.id = classroom.course_group_id
           and family.teacher_id = %s::uuid
         where classroom.owner_subject_id = %s::uuid
           and classroom.lifecycle_status = 'active'
         group by family.id, family.name
         order by lower(family.name) asc, family.name asc, family.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id, teacher_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_audience_group_options(
    *,
    teacher_id: str,
) -> list[AudienceGroupOptionRow]:
    query = """
        with active_teacher_classrooms as (
            select classroom.course_group_id
              from app.classrooms as classroom
             where classroom.owner_subject_id = %s::uuid
               and classroom.lifecycle_status = 'active'
        ),
        intro_group as (
            select
                'intro_learners'::text as audience_type,
                'Alla Introkurser'::text as label,
                null::integer as stage_position,
                0::integer as sort_order
            where exists (
                select 1
                  from active_teacher_classrooms as classroom
                  join app.courses as course
                    on course.course_group_id = classroom.course_group_id
                   and course.teacher_id = %s::uuid
                 where course.required_enrollment_source::text = 'intro'
            )
        ),
        progression_groups as (
            select
                'progression_stage'::text as audience_type,
                'Alla Steg ' || course.group_position::text as label,
                course.group_position::integer as stage_position,
                course.group_position::integer as sort_order
              from active_teacher_classrooms as classroom
              join app.courses as course
                on course.course_group_id = classroom.course_group_id
               and course.teacher_id = %s::uuid
             where course.group_position >= 1
             group by course.group_position
        )
        select audience_type, label, stage_position
          from (
              select audience_type, label, stage_position, sort_order
                from intro_group
              union all
              select audience_type, label, stage_position, sort_order
                from progression_groups
          ) as options
         order by sort_order asc, label asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id, teacher_id, teacher_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
