"""Private correction persistence over slot 176's immutable proof and guards.

The service owns authentication, exact command comparison and the transaction.
This module neither activates a protocol nor mutates source learning facts.
"""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row


async def _one(conn: Any, query: str, args=()) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, args)
        row = await cur.fetchone()
        return dict(row) if row is not None else None


async def target(*, conn: Any, achievement_id: str) -> dict | None:
    return await _one(conn, """
        select a.*,s.course_id,s.course_family_id
          from app.course_achievements a
          join app.course_achievement_requirement_snapshots s on s.id=a.requirement_snapshot_id
         where a.id=%s::uuid
    """, (achievement_id,))


async def reserve_subjects(*, conn: Any, subject_ids: list[str]) -> dict[str, dict]:
    # The effective barrier reserves ASMT, CRED and notification in that order.
    await conn.execute("select app.assessment_lock_protocol()")
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""
            select user_id,role::text as role,deletion_state::text as deletion_state
              from app.auth_subjects where user_id=any(%s::uuid[])
             order by user_id for share
        """, (sorted(set(subject_ids)),))
        return {str(row["user_id"]): dict(row) for row in await cur.fetchall()}


async def reserve_command(*, conn: Any, key: str) -> None:
    # Serializes replay even if a caller reuses the same key for another target.
    await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))


async def reserve_chain(*, conn: Any, achievement: dict) -> dict | None:
    await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (
        f"course-achievement:{achievement['subject_user_id']}:{achievement['course_id']}",
    ))
    await conn.execute("select id from app.course_achievements where id=%s::uuid for update",
                       (achievement["root_achievement_id"],))
    await conn.execute("select id from app.course_achievements where id=%s::uuid for update",
                       (achievement["id"],))
    return await _one(conn, """
        select c.* from app.course_achievement_correction_events c
         where c.root_achievement_id=%s::uuid
           and not exists(select 1 from app.course_achievement_correction_events next
                           where next.previous_correction_event_id=c.id)
    """, (achievement["root_achievement_id"],))


async def approval(*, conn: Any, approval_id: str, lock: bool = False) -> dict | None:
    return await _one(conn, "select * from app.course_achievement_review_approvals where id=%s::uuid"
                      + (" for update" if lock else ""), (approval_id,))


async def correction(*, conn: Any, actor_id: str | None = None,
                     command_id: str | None = None, approval_id: str | None = None) -> dict | None:
    predicate, values = ("c.approval_id=%s::uuid", (approval_id,)) if approval_id else (
        "c.executed_by=%s::uuid and c.command_id=%s::uuid", (actor_id, command_id))
    return await _one(conn, """
        select c.*,replacement.qualifying_input_event_id as replacement_input_event_id
          from app.course_achievement_correction_events c
          left join app.course_achievements replacement on replacement.id=c.replacement_achievement_id
         where """ + predicate, values)


async def replacement_proof(*, conn: Any, achievement: dict, input_event_id: int) -> dict | None:
    """Use the target's retained course/subject, never caller-supplied evidence.

The first-event check is the same requirement independently enforced on INSERT.
It prevents approving a later repackaging which SQL could never materialize.
    """
    return await _one(
        conn,
        """
        with proof as materialized (
          select app.course_achievement_evidence_at(%s::uuid,%s::uuid,%s) p
        )
        select p,encode(sha256(convert_to(p::text,'UTF8')),'hex') as evidence_sha256
          from proof join app.course_achievement_requirement_snapshots s
            on s.id=(p->>'requirement_snapshot_id')::uuid where p is not null and (
            p->>'date_basis'='verified_historical' or not exists (
              select 1 from app.course_achievement_input_events earlier
               where earlier.id<%s
                 and (earlier.family_ids@>array[s.course_family_id] or earlier.subject_ids@>array[%s::uuid])
                 and app.course_achievement_evidence_at(%s::uuid,%s::uuid,earlier.id)
                     ->>'qualification_sha256'=p->>'qualification_sha256'
            )
          )
    """,
        (
            achievement["subject_user_id"],
            achievement["course_id"],
            input_event_id,
            input_event_id,
            achievement["subject_user_id"],
            achievement["subject_user_id"],
            achievement["course_id"],
        ),
    )


async def qualification_invalidated(*, conn: Any, subject_id: str, qualification_sha256: str) -> bool:
    """A new revision ID cannot restore the exact explicitly invalidated basis."""
    row = await _one(conn, """
        select exists (
          select 1 from app.course_achievement_correction_events correction
            join app.course_achievements invalidated on invalidated.id=correction.target_achievement_id
           where correction.outcome='invalidate' and invalidated.subject_user_id=%s::uuid
             and invalidated.qualification_sha256=%s
        ) as invalidated
    """, (subject_id, qualification_sha256))
    return row["invalidated"]


async def qualification_registered_in_other_chain(*, conn: Any, achievement: dict, qualification_sha256: str) -> bool:
    """An independent proof keeps its identity when a delayed correction runs.

    The caller holds the same course advisory lock as the materializer. A proof
    already registered in another chain must be corrected through that chain;
    copying it into this one would expose the same achievement twice.
    """
    row = await _one(conn, """
        select exists (
          select 1 from app.course_achievements a
           where a.subject_user_id=%s::uuid and a.qualification_sha256=%s
             and a.root_achievement_id<>%s::uuid
        ) as registered
    """, (achievement["subject_user_id"], qualification_sha256, achievement["root_achievement_id"]))
    return row["registered"]


async def insert_approval(*, conn: Any, values: dict) -> dict:
    row = await _one(conn, """
        insert into app.course_achievement_review_approvals
          (id,target_achievement_id,root_achievement_id,previous_correction_event_id,
           approved_by,bound_person_subject_id,person_binding_revision,decision_ref,reason_code,
           reviewed_evidence_sha256,outcome,replacement_evidence_sha256)
        values (%(id)s,%(target_achievement_id)s,%(root_achievement_id)s,%(previous_correction_event_id)s,
                %(approved_by)s,%(bound_person_subject_id)s,%(person_binding_revision)s,%(decision_ref)s,
                %(reason_code)s,%(reviewed_evidence_sha256)s,%(outcome)s,%(replacement_evidence_sha256)s)
        returning *
    """, values)
    assert row is not None
    return row


async def insert_replacement(*, conn: Any, achievement: dict, input_event_id: int,
                             approval_id: str) -> str:
    replacement_id = str(uuid4())
    row = await _one(
        conn,
        """
        with proof as (select app.course_achievement_evidence_at(%s::uuid,%s::uuid,%s) p)
        insert into app.course_achievements
          (id,subject_user_id,requirement_snapshot_id,qualifying_input_event_id,
           root_achievement_id,previous_revision_id,achieved_at,date_basis,date_evidence_ref,
           completion_evidence,pass_evidence,enrollment_evidence,qualification_sha256,
           evidence_sha256,idempotency_key)
        select %s::uuid,%s::uuid,(p->>'requirement_snapshot_id')::uuid,
               (p->>'qualifying_input_event_id')::bigint,%s::uuid,%s::uuid,
               (p->>'achieved_at')::timestamptz,p->>'date_basis',p->>'date_evidence_ref',
               p->'completion_evidence',p->'pass_evidence',p->'enrollment_evidence',
               p->>'qualification_sha256',encode(sha256(convert_to(p::text,'UTF8')),'hex'),%s
          from proof where p is not null returning id
    """,
        (
            achievement["subject_user_id"],
            achievement["course_id"],
            input_event_id,
            replacement_id,
            achievement["subject_user_id"],
            achievement["root_achievement_id"],
            achievement["id"],
            f"course-achievement-correction:v1:{approval_id}",
        ),
    )
    assert row is not None
    return str(row["id"])


async def insert_correction(*, conn: Any, approved: dict, actor_id: str,
                            command_id: str, replacement_id: str | None) -> dict:
    row = await _one(
        conn,
        """
        insert into app.course_achievement_correction_events
          (approval_id,target_achievement_id,root_achievement_id,previous_correction_event_id,
           replacement_achievement_id,outcome,executed_by,command_id)
        values (%s,%s,%s,%s,%s,%s,%s,%s) returning *
    """,
        (
            approved["id"],
            approved["target_achievement_id"],
            approved["root_achievement_id"],
            approved["previous_correction_event_id"],
            replacement_id,
            approved["outcome"],
            actor_id,
            command_id,
        ),
    )
    assert row is not None
    if replacement_id is None:
        row["replacement_input_event_id"] = None
    else:
        replacement = await target(conn=conn, achievement_id=replacement_id)
        row["replacement_input_event_id"] = replacement["qualifying_input_event_id"]
    return row
