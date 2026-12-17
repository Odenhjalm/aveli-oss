"""Read retained course evidence without consulting today's course requirements.

ACA04 §§4–6 and ACA05 §4: each independent achievement has its own correction
chain. A later family move or an independent achievement cannot replace that
chain. The final approved correction selects the valid revision, if any.
"""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from .. import db


async def list_user_achievements(
    *, user_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    if conn is None:
        async with db.pool.connection() as active_conn:
            return await list_user_achievements(user_id=user_id, conn=active_conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select a.id, a.root_achievement_id, a.achieved_at, a.recorded_at,
                   a.date_basis, s.course_id, s.course_family_id,
                   s.course_title, s.family_name
              from app.course_achievements root
              join app.auth_subjects subject on subject.user_id=root.subject_user_id
              left join app.course_achievement_correction_events correction
                on correction.root_achievement_id=root.id
               and not exists (
                   select 1 from app.course_achievement_correction_events successor
                    where successor.previous_correction_event_id=correction.id
               )
              join app.course_achievements a
                on a.id=case when correction.id is null then root.id
                             else correction.replacement_achievement_id end
              join app.course_achievement_requirement_snapshots s
                on s.id=a.requirement_snapshot_id
             where root.subject_user_id=%s::uuid
               and root.previous_revision_id is null
               and subject.deletion_state::text='active'
               and subject.tombstoned_at is null
             order by a.achieved_at, root.id, a.id
            """,
            (user_id,),
        )
        return [dict(row) for row in await cur.fetchall()]
