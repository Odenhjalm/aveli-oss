from __future__ import annotations

from typing import Any

from ..db import pool
from ..repositories import course_achievements as repository


async def process_work(*, work: dict[str, Any], page_size: int, lease_seconds: int) -> int:
    """Each subject commits independently, fenced by the same renewable lease.

Pagination is over immutable inputs no newer than the claimed event. An
interruption can repeat prior subjects safely; no hidden persistent cursor is
needed and the work is complete only after the complete cohort was traversed.
"""
    created = 0
    after: str | None = None
    while True:
        async with pool.connection() as conn:
            await repository.fence_work(conn=conn, work_id=str(work["id"]),
                                        token=str(work["lease_token"]), lease_seconds=lease_seconds)
            subjects = await repository.subjects_page(conn=conn, work=work, after=after, limit=page_size)
            await conn.commit()
        if not subjects:
            break
        for subject_id in subjects:
            after_event = 0
            while True:
                async with pool.connection() as conn:
                    await repository.fence_work(conn=conn, work_id=str(work["id"]),
                                                token=str(work["lease_token"]), lease_seconds=lease_seconds,
                                                subject_id=subject_id)
                    events = await repository.event_page(
                        conn=conn,
                        subject_id=subject_id,
                        course_ids=work["course_ids"],
                        through_event=int(work["input_event_id"]),
                        after_event=after_event,
                        limit=page_size,
                    )
                    if not events:
                        await conn.commit()
                        break
                    count = await repository.materialize_subject(
                        conn=conn,
                        subject_id=subject_id,
                        through_event=events[-1],
                        after_event=after_event,
                        course_ids=work["course_ids"],
                    )
                    # A commit failure must neither count the proof nor complete work.
                    await conn.commit()
                    created += count
                    after_event = events[-1]
            after = subject_id
    async with pool.connection() as conn:
        await repository.finish_work(conn=conn, work_id=str(work["id"]), token=str(work["lease_token"]))
        await conn.commit()
    return created
