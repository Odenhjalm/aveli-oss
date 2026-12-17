from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

# The pofb alias denotes an active premium offer family binding.
DISPLAYED_FAMILY_OFFER_LATERAL_SQL = """
    select
        coalesce(teacher_offer.id::text, pofb.special_offer_id::text)
            as special_offer_id,
        coalesce(
            teacher_offer.id::text,
            coalesce(pofb.package_id, pofb.special_offer_id)::text
        ) as package_id,
        case
            when teacher_offer.id is not null then 'teacher_active'
            else 'family_binding'
        end as source
    from (select 1) as displayed_one
    left join lateral (
        select so.id
          from app.special_offers as so
          join app.course_families as cf
            on cf.id = pofb.course_group_id
          join app.special_offer_prepare_readiness_surface as r
            on r.special_offer_id = so.id
         where so.offer_class = 'teacher_authored'
           and so.lifecycle_status = 'active'

           -- Fall back to the static offer if the teacher's offer cannot be purchased.
           and r.checkout_ready is true
           and so.teacher_id = cf.teacher_id
           and exists (
             select 1
               from app.special_offer_courses as soc
               join app.courses as c on c.id = soc.course_id
              where soc.special_offer_id = so.id
                and c.course_group_id = pofb.course_group_id
           )
         order by so.updated_at desc, so.id desc
         limit 1
    ) as teacher_offer on true
"""

_RESOLVE_QUERY = f"""
    select
        pofb.id::text as binding_id,
        pofb.course_group_id::text as course_group_id,
        pofb.special_offer_id::text as binding_special_offer_id,
        pofb.rollout_state::text as rollout_state,
        displayed.special_offer_id,
        displayed.package_id,
        displayed.source
    from app.premium_offer_family_bindings as pofb
    cross join lateral ({DISPLAYED_FAMILY_OFFER_LATERAL_SQL}) as displayed
    where pofb.course_group_id = %s::uuid
      and pofb.binding_state = 'active'::app.premium_offer_family_binding_state
    order by pofb.updated_at desc, pofb.id asc
    limit 1
"""


async def resolve_displayed_family_offer(
    conn: Any | None,
    *,
    course_group_id: str,
) -> dict[str, Any] | None:
    """Return the family's displayed offer and binding ID, or None without an active binding."""
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(_RESOLVE_QUERY, (course_group_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    from ..db import pool

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result
