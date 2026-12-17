from __future__ import annotations

from typing import Any, Iterable
from uuid import uuid4

from psycopg.rows import dict_row


class LeaseLostError(RuntimeError):
    pass


async def lock_protocol(*, conn: Any) -> bool:
    row = await (await conn.execute("select app.course_achievement_lock_protocol()")).fetchone()
    return bool(row[0])


async def prepare_mutation(*, conn: Any, subject_ids: Iterable[str] = (),
                           course_ids: Iterable[str] = (), family_ids: Iterable[str] = ()) -> str | None:
    """Reserve the complete source transaction before domain/family locks.

Rejoining a subset is allowed by SQL; expanding after preparation requires the
caller to roll back and rediscover the entire transaction scope.
"""
    row = await (await conn.execute(
        "select app.prepare_course_achievement_mutation(%s::uuid[],%s::uuid[],%s::uuid[])",
        tuple(sorted({str(x) for x in values if x is not None})
              for values in (subject_ids, course_ids, family_ids)),
    )).fetchone()
    if row[0] is not None:
        # This compatible writer participates in the already-active ASMT/CRED
        # protocol. The local marker neither activates controls nor bypasses
        # source validation, scope completeness or the deferred sealer.
        await conn.execute("select set_config('app.assessment_protocol','1',true)")
    return str(row[0]) if row[0] is not None else None


async def claim_work(*, conn: Any, limit: int, lease_seconds: int) -> list[dict[str, Any]]:
    if not await lock_protocol(conn=conn):
        return []
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""
            with candidates as (
                select id from app.course_achievement_work
                where state='pending' or (state='leased' and lease_until<=clock_timestamp())
                order by input_event_id limit %s for update skip locked
            )
            update app.course_achievement_work w set state='leased',lease_token=gen_random_uuid(),
                lease_until=clock_timestamp()+make_interval(secs=>%s),attempts=attempts+1,
                last_error_code=null
            from candidates c where w.id=c.id returning w.*,
                (select course_ids from app.course_achievement_input_events e
                  where e.id=w.input_event_id) as sealed_course_ids
        """, (limit, lease_seconds))
        rows = [dict(row) for row in await cur.fetchall()]
        for row in rows:
            # A family-only source preparation has no explicit course_ids on
            # its work row. The sealer's exact snapshot membership is authoritative.
            row["course_ids"] = row.pop("sealed_course_ids")
        return sorted(rows, key=lambda row: row["input_event_id"])


async def subjects_page(*, conn: Any, work: dict[str, Any], after: str | None,
                        limit: int) -> list[str]:
    """Stable keyset over sealed inputs, including subsequently removed enrollments."""
    rows = await (await conn.execute("""
        select distinct (fact->>'user_id')::uuid as subject_id
        from app.course_achievement_input_events e
        cross join lateral jsonb_array_elements(e.source_changes) fact
        where e.id<=%s and (e.family_ids && %s::uuid[] or e.subject_ids && %s::uuid[])
          and fact ? 'user_id' and (%s::uuid is null or (fact->>'user_id')::uuid>%s::uuid)
        order by subject_id limit %s
    """, (work["input_event_id"], work["family_ids"], work["subject_ids"], after, after, limit))).fetchall()
    return [str(row[0]) for row in rows]


async def fence_work(*, conn: Any, work_id: str, token: str, lease_seconds: int,
                     subject_id: str | None = None) -> None:
    """Lock upstream identity before work, then renew only the current live lease."""
    if not await lock_protocol(conn=conn):
        raise LeaseLostError("course_achievement_protocol_passive")
    if subject_id is not None:
        await conn.execute("select user_id from app.auth_subjects where user_id=%s::uuid for share", (subject_id,))
    row = await (await conn.execute("""
        update app.course_achievement_work set lease_until=clock_timestamp()+make_interval(secs=>%s)
        where id=%s::uuid and state='leased' and lease_token=%s::uuid and lease_until>clock_timestamp()
        returning id
    """, (lease_seconds, work_id, token))).fetchone()
    if row is None:
        raise LeaseLostError("course_achievement_lease_lost")


async def finish_work(*, conn: Any, work_id: str, token: str,
                      error_code: str | None = None) -> None:
    await lock_protocol(conn=conn)
    row = await (await conn.execute("""
        update app.course_achievement_work set state=%s,lease_token=null,lease_until=null,
            last_error_code=%s,completed_at=case when %s then clock_timestamp() else null end
        where id=%s::uuid and state='leased' and lease_token=%s::uuid and lease_until>clock_timestamp()
        returning id
    """, ("pending" if error_code else "complete", error_code, error_code is None, work_id, token))).fetchone()
    if row is None:
        raise LeaseLostError("course_achievement_lease_lost")


async def event_page(*, conn: Any, subject_id: str, course_ids: Iterable[str],
                     through_event: int, after_event: int, limit: int) -> list[int]:
    """Only this subject's facts or shared context can change qualification."""
    rows = await (await conn.execute("""
        select id from app.course_achievement_input_events e
        where id>%s and id<=%s and (course_ids && %s::uuid[] or subject_ids@>array[%s::uuid])
          and exists(select 1 from jsonb_array_elements(e.source_changes) fact
            where fact->>'user_id'=%s or fact->>'kind' in
              ('course_context_changed','family_context_changed','requirements_changed'))
        order by id limit %s
    """, (after_event, through_event, list(course_ids), subject_id, subject_id, limit))).fetchall()
    return [int(row[0]) for row in rows]


async def materialize_subject(*, conn: Any, subject_id: str, through_event: int,
                              course_ids: Iterable[str], after_event: int = 0) -> int:
    """Consider older relevant inputs first; preserve the first valid earned proof.

The INSERT trigger independently verifies every fact, digest and earliest event.
An existing valid chain for this course/family remains its earned completion;
an invalidated proof is never recreated. A genuinely different later proof may
establish a new independent root after invalidation, or in another family.
"""
    await lock_protocol(conn=conn)
    await conn.execute("select user_id from app.auth_subjects where user_id=%s::uuid for share", (subject_id,))
    created = 0
    for course_id in sorted({str(value) for value in course_ids}):
        await conn.execute("select pg_advisory_xact_lock(hashtextextended('course-achievement:'||%s||':'||%s,0))",
                           (subject_id, course_id))
        events = await (await conn.execute("""
            select id from app.course_achievement_input_events e where id>%s and id<=%s
              and (course_ids@>array[%s::uuid] or subject_ids@>array[%s::uuid])
              and exists(select 1 from jsonb_array_elements(e.source_changes) fact
                where fact->>'user_id'=%s or fact->>'kind' in
                  ('course_context_changed','family_context_changed','requirements_changed'))
              order by id
        """, (after_event, through_event, course_id, subject_id, subject_id))).fetchall()
        for (event_id,) in events:
            achievement_id = str(uuid4())
            row = await (
                await conn.execute(
                    """
                with proof as materialized (
                    select app.course_achievement_evidence_at(%s::uuid,%s::uuid,%s) p
                )
                insert into app.course_achievements(id,subject_user_id,requirement_snapshot_id,
                    qualifying_input_event_id,root_achievement_id,achieved_at,date_basis,date_evidence_ref,
                    completion_evidence,pass_evidence,enrollment_evidence,qualification_sha256,evidence_sha256,idempotency_key)
                select %s::uuid,%s::uuid,(p->>'requirement_snapshot_id')::uuid,
                    (p->>'qualifying_input_event_id')::bigint,%s::uuid,(p->>'achieved_at')::timestamptz,
                    p->>'date_basis',p->>'date_evidence_ref',p->'completion_evidence',p->'pass_evidence',
                    p->'enrollment_evidence',p->>'qualification_sha256',
                    encode(sha256(convert_to(p::text,'UTF8')),'hex'),
                    'course-achievement:v1:'||%s||':'||(p->>'qualification_sha256')
                from proof join app.course_achievement_requirement_snapshots s
                  on s.id=(p->>'requirement_snapshot_id')::uuid
                where p is not null
                  and not exists(select 1 from app.course_achievements old
                    where old.subject_user_id=%s::uuid and old.qualification_sha256=p->>'qualification_sha256')
                  and not exists(
                    select 1 from app.course_achievements old
                    left join lateral (
                        select outcome,replacement_achievement_id from app.course_achievement_correction_events c
                        where c.root_achievement_id=old.id
                          and not exists(select 1 from app.course_achievement_correction_events next
                            where next.previous_correction_event_id=c.id)
                    ) correction on true
                    join app.course_achievements effective
                      on effective.id=coalesce(correction.replacement_achievement_id,old.id)
                    join app.course_achievement_requirement_snapshots os on os.id=effective.requirement_snapshot_id
                    where old.subject_user_id=%s::uuid and old.previous_revision_id is null
                      and os.course_id=s.course_id and os.course_family_id=s.course_family_id
                      and correction.outcome is distinct from 'invalidate'
                  )
                on conflict do nothing returning id
            """,
                    (
                        subject_id,
                        course_id,
                        event_id,
                        achievement_id,
                        subject_id,
                        achievement_id,
                        subject_id,
                        subject_id,
                        subject_id,
                    ),
                )
            ).fetchone()
            created += row is not None
    return created
