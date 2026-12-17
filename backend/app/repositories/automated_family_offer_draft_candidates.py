from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


FamilyCourseRow = dict[str, Any]
SpecialOfferPackageRow = dict[str, Any]


async def list_family_course_progression_rows(conn: Any) -> list[FamilyCourseRow]:
    query = """
        select
            cf.id::text as course_group_id,
            cf.name as family_title,
            cf.teacher_id::text as family_teacher_id,
            c.id::text as course_id,
            c.teacher_id::text as course_teacher_id,
            c.title as course_title,
            c.slug as course_slug,
            c.group_position,
            c.visibility::text as visibility,
            c.content_ready,
            c.required_enrollment_source::text as required_enrollment_source,
            c.price_amount_cents,
            c.price_currency,
            c.sellable
        from app.course_families as cf
        left join app.courses as c
          on c.course_group_id = cf.id
        order by
            lower(cf.name) asc,
            cf.id asc,
            c.group_position asc nulls last,
            c.id asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


async def list_special_offer_package_rows(conn: Any) -> list[SpecialOfferPackageRow]:
    query = """
        select
            so.id::text as special_offer_id,
            so.teacher_id::text as special_offer_teacher_id,
            so.lifecycle_status,
            so.sellable as special_offer_sellable,
            so.prepared_at,
            so.price_amount_cents as special_offer_price_amount_cents,
            so.price_currency as special_offer_price_currency,
            soc.course_id::text as course_id,
            soc.position as package_position,
            c.course_group_id::text as course_group_id,
            c.required_enrollment_source::text as required_enrollment_source
        from app.special_offers as so
        left join app.special_offer_courses as soc
          on soc.special_offer_id = so.id
        left join app.courses as c
          on c.id = soc.course_id
        order by
            so.id asc,
            soc.position asc nulls last,
            soc.course_id asc nulls last
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query)
        rows = await cur.fetchall()
    return [dict(row) for row in (rows or [])]


__all__ = [
    "FamilyCourseRow",
    "SpecialOfferPackageRow",
    "list_family_course_progression_rows",
    "list_special_offer_package_rows",
]
