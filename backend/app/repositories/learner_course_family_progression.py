from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


async def get_source_lesson_basis(
    lesson_id: str,
    *,
    conn: Any,
) -> dict[str, Any] | None:
    query = """
        select
            l.id::text as source_lesson_id,
            l.course_id::text as source_course_id,
            l.position as source_lesson_position,
            c.course_group_id::text as source_course_group_id,
            c.group_position as source_group_position,
            c.required_enrollment_source::text as source_required_enrollment_source,
            not exists (
                select 1
                from app.lessons as later
                where later.course_id = l.course_id
                  and later.retired = false
                  and (
                    later.position > l.position
                    or (
                        later.position = l.position
                        and later.id::text > l.id::text
                    )
                  )
            ) as source_lesson_is_final
        from app.lessons as l
        join app.courses as c
          on c.id = l.course_id
        where l.id = %s::uuid
          and l.retired = false
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (lesson_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_immediate_successor_course(
    *,
    source_course_id: str,
    course_group_id: str,
    source_group_position: int,
    conn: Any,
) -> dict[str, Any] | None:
    query = """
        select
            c.id::text as id,
            c.slug,
            c.title,
            c.course_group_id::text as course_group_id,
            c.group_position,
            c.visibility::text as visibility,
            c.content_ready,
            c.required_enrollment_source::text as required_enrollment_source,
            c.sellable,
            c.price_amount_cents,
            c.price_currency,
            c.active_stripe_price_id,
            cpc.description
        from app.courses as c
        left join app.course_public_content as cpc
          on cpc.course_id = c.id
        where c.course_group_id = %s::uuid
          and c.group_position = %s
          and c.id <> %s::uuid
        order by c.id asc
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                course_group_id,
                int(source_group_position) + 1,
                source_course_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_first_successor_lesson_candidate(
    course_id: str,
    *,
    conn: Any,
) -> dict[str, Any] | None:
    query = """
        select
            l.id::text as id,
            l.course_id::text as course_id,
            l.position
        from app.lessons as l
        where l.course_id = %s::uuid
          and l.retired = false
        order by l.position asc, l.id asc
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (course_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_target_lesson_renderability(
    *,
    course_id: str,
    lesson_id: str,
    conn: Any,
) -> bool:
    query = """
        select exists (
            select 1
            from app.lessons as l
            join app.courses as c
              on c.id = l.course_id
            join app.lesson_contents as lc
              on lc.lesson_id = l.id
            where l.id = %s::uuid
              and l.course_id = %s::uuid
              and l.retired = false
              and c.visibility = 'public'::app.course_visibility
              and c.content_ready is true
              and lc.content_document is not null
        ) as lesson_renderable
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (lesson_id, course_id))
        row = await cur.fetchone()
    if row is None:
        return False
    if isinstance(row, dict):
        return bool(row.get("lesson_renderable"))
    return bool(row[0])


async def get_enrollment_lesson_access_evidence(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    conn: Any,
) -> dict[str, Any] | None:
    query = """
        select
            ela.grant_source,
            ela.granted_at
        from app.enrollment_lesson_access as ela
        where ela.user_id = %s::uuid
          and ela.course_id = %s::uuid
          and ela.lesson_id = %s::uuid
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (user_id, course_id, lesson_id))
        row = await cur.fetchone()
    return dict(row) if row else None


__all__ = [
    "get_enrollment_lesson_access_evidence",
    "get_first_successor_lesson_candidate",
    "get_immediate_successor_course",
    "get_source_lesson_basis",
    "get_target_lesson_renderability",
]
