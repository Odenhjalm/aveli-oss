
from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row


def uuid_ref(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


async def one(conn: Any, sql: str, params: tuple = ()) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        row = await cur.fetchone()
        return dict(row) if row is not None else None


async def many(conn: Any, sql: str, params: tuple = ()) -> list[dict]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return [dict(row) for row in await cur.fetchall()]


async def execute(conn: Any, sql: str, params: tuple = ()) -> None:
    async with conn.cursor() as cur:
        await cur.execute(sql, params)


async def lock(conn: Any, subjects: list[str], families: list[str]) -> None:
    await execute(
        conn, "select app.dpp_lock_subjects(%s::uuid[])", (sorted(set(subjects)),)
    )
    await execute(
        conn, "select app.dpp_lock_families(%s::uuid[])", (sorted(set(families)),)
    )


async def lock_result_sources(conn: Any, subject_id: str, family_id: str) -> None:
    """Stabilize a result read against DPP writers, in their protocol/subject/family order."""
    await execute(conn, "select app.course_achievement_lock_protocol()")
    await execute(conn, "select user_id from app.auth_subjects where user_id=%s for share", (subject_id,))
    await execute(conn, "select id from app.course_families where id=%s for share", (family_id,))


async def family(conn: Any, family_id: str) -> dict | None:
    if uuid_ref(family_id) is None:
        return None
    return await one(
        conn, "select id,teacher_id from app.course_families where id=%s", (family_id,)
    )


async def published(conn: Any, family_id: str) -> dict | None:
    return await one(
        conn,
        """select v.* from app.dpp_family_requirement_heads h
        join app.dpp_requirement_versions v on v.id=h.version_id and v.family_id=h.family_id
        where h.family_id=%s""",
        (family_id,),
    )


async def draft(conn: Any, family_id: str) -> dict | None:
    return await one(
        conn,
        """select * from app.dpp_requirement_drafts
        where family_id=%s order by revision desc limit 1""",
        (family_id,),
    )


async def command(conn: Any, actor_id: str, command_id: str) -> dict | None:
    return await one(
        conn,
        "select * from app.dpp_commands where actor_subject_id=%s and command_id=%s",
        (actor_id, command_id),
    )


async def record_command(
    conn: Any,
    *,
    actor_id: str,
    command_id: str,
    domain: str,
    operation: str,
    family_id: str,
    revision_ref: str,
    outcome: str,
    result_ref: str,
    protected_binding: bytes | None = None,
) -> None:
    await execute(
        conn,
        """insert into app.dpp_commands
        (actor_subject_id,command_id,domain,operation,family_id,target_ref,binding_kind,
         protected_binding,bound_revision_ref,outcome_code,result_ref)
        values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            actor_id,
            command_id,
            domain,
            operation,
            family_id,
            family_id,
            "keyed_hmac_sha256" if protected_binding else "immutable_revision",
            protected_binding,
            None if protected_binding else revision_ref,
            outcome,
            result_ref,
        ),
    )


async def materials(conn: Any, row: dict, *, is_draft: bool = False) -> list[dict]:
    table = "dpp_draft_materials" if is_draft else "dpp_requirement_materials"
    column = "draft_id" if is_draft else "version_id"
    return await many(
        conn,
        f"""select r.* from app.{table} m
        join app.dpp_material_registrations r using(family_id,media_asset_id)
        where m.{column}=%s order by m.position""",
        (row["id"],),
    )


async def template(
    conn: Any, *, family_id: str, ref: str | None = None, template_id: str | None = None
) -> dict | None:
    if ref is not None:
        return await one(
            conn,
            "select * from app.dpp_reflection_templates where family_id=%s and definition_ref=%s",
            (family_id, ref),
        )
    return await one(
        conn,
        "select * from app.dpp_reflection_templates where family_id=%s and id=%s",
        (family_id, template_id),
    )


async def current_round(conn: Any, subject_id: str, family_id: str) -> dict | None:
    return await one(
        conn,
        """select r.* from app.dpp_subject_round_heads h
        join app.dpp_qualification_rounds r on r.id=h.round_id
        where h.subject_id=%s and h.family_id=%s""",
        (subject_id, family_id),
    )


async def round_for_attempt(
    conn: Any, *, subject_id: str, family_id: str, attempt_id: str
) -> dict | None:
    candidates = await many(
        conn,
        """with boundaries as (
          select r.*,first.started_at as begins_at,
            lead(first.started_at) over(order by r.ordinal) as ends_at
          from app.dpp_qualification_rounds r join app.assessment_attempts first on first.id=r.first_attempt_id
          where r.subject_id=%s and r.family_id=%s)
        select boundaries.* from boundaries join app.assessment_attempts a on a.id=%s and a.user_id=boundaries.subject_id
        join app.assessment_versions v on v.id=a.version_id join app.assessments test on test.id=v.assessment_id
        where test.course_family_id=boundaries.family_id and test.scope::text='family'
          and (a.id=boundaries.first_attempt_id or exists(select 1 from app.dpp_requirement_pins p
            where p.round_id=boundaries.id and p.passed_attempt_id=a.id) or (
            a.started_at>=boundaries.begins_at and (boundaries.ends_at is null or a.started_at<boundaries.ends_at)
            and exists(select 1 from app.assessment_attempt_commands cmd where cmd.user_id=a.user_id
              and cmd.attempt_id=a.id and cmd.action='start' and cmd.resolution='started')
            and exists(select 1 from app.assessment_conduct_acceptances conduct where conduct.attempt_id=a.id)))""",
        (subject_id, family_id, attempt_id),
    )
    if len(candidates) != 1:
        return None
    row = candidates[0]
    row.pop("begins_at", None)
    row.pop("ends_at", None)
    return row


async def owned_round(
    conn: Any, subject_id: str, family_id: str, round_ref: str
) -> dict | None:
    if uuid_ref(round_ref) is None:
        return None
    return await one(
        conn,
        "select * from app.dpp_qualification_rounds where id=%s and subject_id=%s and family_id=%s",
        (round_ref, subject_id, family_id),
    )


async def round_chain(conn: Any, round_id: str) -> dict:
    pin = await one(
        conn, "select * from app.dpp_requirement_pins where round_id=%s", (round_id,)
    )
    version = (
        await one(
            conn,
            "select * from app.dpp_requirement_versions where id=%s",
            (pin["version_id"],),
        )
        if pin
        else None
    )
    binding = (
        await one(
            conn, "select * from app.dpp_pass_bindings where pin_id=%s", (pin["id"],)
        )
        if pin
        else None
    )
    credential = await one(
        conn,
        """select c.* from app.dpp_issuance_bindings i
        join app.credentials c on c.id=i.credential_id where i.round_id=%s""",
        (round_id,),
    )
    admission = await one(
        conn, "select * from app.dpp_subtest_admissions where round_id=%s", (round_id,)
    )
    return {
        "pin": pin,
        "version": version,
        "pass_binding": binding,
        "credential": credential,
        "admission": admission,
    }


_LIVE_EVIDENCE_SQL = """select e.id, e.branch, e.recipient_subject_id, e.booking_id, e.response_event_id
            from app.dpp_qualified_practice_evidence e
            join app.dpp_response_events positive on positive.id=e.response_event_id
            where e.round_id=%s and e.pin_id=%s
              and (e.branch<>'legacy' or not exists (
                select 1 from app.dpp_response_events later_legacy
                where later_legacy.round_id=e.round_id
                  and later_legacy.recipient_subject_id=e.recipient_subject_id
                  and later_legacy.event_order>positive.event_order))
              and not exists (select 1 from app.dpp_response_events successor
                where successor.prior_event_id=positive.id and successor.round_id=e.round_id
                  and successor.recipient_subject_id=e.recipient_subject_id)
              and not exists (
              select 1 from app.dpp_response_events negative
              where negative.round_id=e.round_id and negative.recipient_subject_id=e.recipient_subject_id
                and negative.event_order>positive.event_order
                and (negative.event_kind='withdraw' or not negative.session_received
                     or not negative.session_satisfied or not negative.not_family_member))
            order by positive.event_order, e.branch, e.id"""


async def qualified_evidence_rows(conn: Any, *, round_id: str, pin_id: str) -> list[dict]:
    return await many(conn, _LIVE_EVIDENCE_SQL, (round_id, pin_id))


async def qualification_counts(
    conn: Any, *, round_id: str, pin_id: str, credential_id: str | None = None
) -> dict[str, int]:
    # Issuance is a frozen snapshot. Later corrections cannot rewrite its evidence.
    if credential_id:
        rows = await many(
            conn,
            """select branch,count(distinct recipient_subject_id) as n
            from app.dpp_issuance_branch_evidence where credential_id=%s group by branch""",
            (credential_id,),
        )
        counts = {row["branch"]: int(row["n"]) for row in rows}
    else:
        counts = {}
        seen: dict[str, set] = {}
        for row in await qualified_evidence_rows(conn, round_id=round_id, pin_id=pin_id):
            seen.setdefault(row["branch"], set()).add(str(row["recipient_subject_id"]))
        counts = {branch: len(recipients) for branch, recipients in seen.items()}
    return {**{"legacy": 0, "diploma_peers": 0, "teacher": 0}, **counts}


async def practice_teacher_approval(conn: Any, round_id: str) -> dict | None:
    return await one(conn, "select * from app.dpp_practice_teacher_approvals where round_id=%s", (round_id,))


async def practice_facts(
    conn: Any, *, round_id: str, pin_id: str, credential_id: str | None = None
) -> dict[str, int]:
    """Distinct recipients per branch, plus the teacher-set policy's own facts.

    Issuance is a frozen snapshot: later corrections cannot rewrite its evidence.
    """
    from ..services import practice_policy

    if credential_id:
        rows = await many(
            conn,
            "select branch,recipient_subject_id from app.dpp_issuance_branch_evidence where credential_id=%s",
            (credential_id,),
        )
    else:
        rows = await qualified_evidence_rows(conn, round_id=round_id, pin_id=pin_id)
    family = await one(
        conn,
        """select f.teacher_id from app.dpp_requirement_pins p join app.course_families f on f.id=p.family_id
        where p.id=%s""",
        (pin_id,),
    )
    return practice_policy.summarize(
        rows,
        family_teacher_id=family["teacher_id"] if family else None,
        approved=await practice_teacher_approval(conn, round_id) is not None,
    )


async def insert_issuance_binding(
    conn: Any, *, credential_id: str, round_id: str, pass_binding_id: str, issued_event_id: str
) -> dict:
    row = await one(
        conn,
        """insert into app.dpp_issuance_bindings(credential_id,round_id,pass_binding_id,issued_event_id)
        values(%s,%s,%s,%s) returning credential_id,round_id,pass_binding_id,issued_event_id,frozen_at""",
        (credential_id, round_id, pass_binding_id, issued_event_id),
    )
    assert row is not None
    return row


async def insert_issuance_branch_evidence(
    conn: Any, *, credential_id: str, branch: str, recipient_subject_id: str, evidence_id: str
) -> None:
    await execute(
        conn,
        """insert into app.dpp_issuance_branch_evidence(credential_id,branch,recipient_subject_id,evidence_id)
        values(%s,%s,%s,%s)""",
        (credential_id, branch, recipient_subject_id, evidence_id),
    )


async def insert_evidence_repair(
    conn: Any,
    *,
    subject_id: str,
    family_id: str,
    round_id: str | None,
    pin_id: str | None,
    pass_binding_id: str | None,
    receipt_id: str | None,
    error_code: str,
    source_evidence_ref: str,
    prior_state_ref: str,
    restored_state_ref: str | None = None,
    attempt_id: str | None = None,
) -> dict:
    row = await one(
        conn,
        """insert into app.dpp_evidence_repairs(subject_id,family_id,round_id,pin_id,attempt_id,pass_binding_id,receipt_id,error_code,
             source_evidence_ref,prior_state_ref,restored_state_ref,outcome,repaired_at)
           values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,case when %s::uuid is null then null else clock_timestamp() end)
           returning *""",
        (subject_id, family_id, round_id, pin_id, attempt_id, pass_binding_id, receipt_id, error_code, source_evidence_ref,
         prior_state_ref, restored_state_ref, "restored" if restored_state_ref else "blocked", restored_state_ref),
    )
    assert row is not None
    return row


async def evidence_repair(conn: Any, repair_id: str) -> dict | None:
    return await one(conn, "select * from app.dpp_evidence_repairs where id=%s", (repair_id,))


async def open_evidence_repairs(conn: Any, *, limit: int = 50) -> list[dict]:
    """Blocked journal rows without a later restored row for the same receipt/round."""
    return await many(
        conn,
        """select b.* from app.dpp_evidence_repairs b
            where b.outcome='blocked' and not exists (
              select 1 from app.dpp_evidence_repairs r where r.outcome='restored' and r.prior_state_ref=b.id)
            order by b.opened_at, b.id limit %s""",
        (limit,),
    )


async def required_subtests(conn: Any, subject_id: str, family_id: str) -> list[dict]:
    from . import assessments

    courses = await assessments.list_family_premium_courses(
        course_family_id=family_id, conn=conn
    )
    course_ids = [str(course["id"]) for course in courses]
    if not course_ids:
        return []
    return await many(
        conn,
        """select a.id as assessment_id,passed.id as passed_attempt_id,
        passed.version_id as passed_version_id from app.assessments a
        join app.courses c on c.id=a.course_id
        left join lateral (select p.id,p.version_id from app.assessment_attempts p
          join app.assessment_versions pv on pv.id=p.version_id
          where pv.assessment_id=a.id and p.user_id=%s and p.passed=true and pv.published_at is not null
          order by p.submitted_at desc,p.id limit 1) passed on true
        where c.id=any(%s::uuid[]) and a.course_family_id=%s and a.scope::text in ('lesson','course')
          and a.status::text<>'retired' and exists(
            select 1 from app.assessment_versions v where v.assessment_id=a.id
            and v.published_at is not null and v.version=(select max(latest.version)
              from app.assessment_versions latest where latest.assessment_id=a.id and latest.published_at is not null)
            and not exists(select 1 from app.assessment_version_retirements retired where retired.version_id=v.id))
          order by a.id""",
        (subject_id, course_ids, family_id),
    )
