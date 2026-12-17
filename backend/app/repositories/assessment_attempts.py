
from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import Error as PsycopgError
from psycopg.errors import CheckViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


class AttemptNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment attempt does not exist")


class AttemptAlreadySubmittedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment attempt is already submitted")


class AttemptClosedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment attempt is closed")


class AttemptInvalidError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("assessment attempt violates its constraints")


_ATTEMPT_COLUMNS = """
    id,
    user_id,
    version_id,
    started_at,
    submitted_at,
    served_question_ids,
    answers,
    correct_count,
    question_count,
    passed,
    conduct_accepted_at,
    grading_source
"""


def _constraint_name(exc: PsycopgError) -> str | None:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None)


def _map_attempt_error(exc: PsycopgError) -> RuntimeError | None:
    constraint_name = _constraint_name(exc)
    if constraint_name and constraint_name.startswith("assessment_attempts_"):
        return AttemptInvalidError()
    if "immutable" in str(exc) and "Law 10" in str(exc):
        return AttemptAlreadySubmittedError()
    return None


async def _run(conn: Any | None, execute):
    if conn is not None:
        return await execute(conn)
    async with pool.connection() as active_conn:  # type: ignore
        result = await execute(active_conn)
        await active_conn.commit()
        return result


async def _require_family_writer(
    conn: Any, *, caller_transaction: bool, version_id: str | None = None,
    attempt_id: str | None = None,
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """select a.scope::text, current_setting('app.assessment_protocol', true)
                 from app.assessment_versions v join app.assessments a on a.id=v.assessment_id
                where v.id=coalesce(%s::uuid,
                     (select version_id from app.assessment_attempts where id=%s::uuid))""",
            (version_id, attempt_id),
        )
        row = await cur.fetchone()
    family = row is not None and row[0] == "family"
    if family and (not caller_transaction or row[1] != "1"):
        raise AttemptInvalidError()
    return family


async def create_attempt(
    *,
    user_id: str,
    version_id: str,
    served_question_ids: list[str],
    conduct_accepted_at: str | datetime | None = None,
    started_at: datetime | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Starts an attempt with its draw. ``question_count`` is the draw's size."""
    query = f"""
        insert into app.assessment_attempts (
            user_id, version_id, served_question_ids, question_count, conduct_accepted_at, started_at
        )
        values (
            %s::uuid, %s::uuid, %s::uuid[], %s, %s::timestamptz,
            coalesce(%s::timestamptz, clock_timestamp())
        )
        returning
            {_ATTEMPT_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        family = await _require_family_writer(
            active_conn, version_id=version_id, caller_transaction=conn is not None,
        )
        if family and (started_at is None or conduct_accepted_at is None):
            raise AttemptInvalidError()
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    query,
                    (
                        user_id,
                        version_id,
                        list(served_question_ids),
                        len(served_question_ids),
                        conduct_accepted_at,
                        started_at,
                    ),
                )
                row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_attempt_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            raise RuntimeError("assessment attempt insert did not return a row")
        return dict(row)

    return await _run(conn, _execute)


async def get_attempt(
    *, attempt_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_ATTEMPT_COLUMNS}
        from app.assessment_attempts
        where id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (attempt_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def submit_attempt(
    *,
    attempt_id: str,
    answers: dict[str, Any],
    correct_count: int,
    passed: bool,
    grading_source: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Submits once. A second submission is refused, by this query and by the database."""
    query = f"""
        update app.assessment_attempts
           set submitted_at = clock_timestamp(),
               answers = %s,
               correct_count = %s,
               passed = %s,
               grading_source = %s
         where id = %s::uuid
           and submitted_at is null
           and not exists (
                 select 1 from app.assessment_attempt_closures c
                  where c.attempt_id = app.assessment_attempts.id
           )
        returning
            {_ATTEMPT_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        family = await _require_family_writer(
            active_conn, attempt_id=attempt_id, caller_transaction=conn is not None,
        )
        if not family and passed:
            from . import course_achievements

            source = await (await active_conn.execute(
                "select t.user_id,a.course_id,a.course_family_id "
                "from app.assessment_attempts t join app.assessment_versions v on v.id=t.version_id "
                "join app.assessments a on a.id=v.assessment_id where t.id=%s::uuid",
                (attempt_id,),
            )).fetchone()
            if source is not None:
                await course_achievements.prepare_mutation(
                    conn=active_conn, subject_ids=[str(source[0])],
                    course_ids=[str(source[1])] if source[1] else [],
                    family_ids=[str(source[2])],
                )
        if family:
            try:
                async with active_conn.transaction():
                    async with active_conn.cursor() as cur:
                        await cur.execute("""select app.assessment_assert_attempt_binding(%s::uuid,
                            coalesce((select registration_kind='new' from app.assessment_diploma_attempt_states
                                      where attempt_id=%s::uuid),true))""", (attempt_id, attempt_id))
            except CheckViolation as exc:
                raise AttemptInvalidError() from exc
        try:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    query,
                    (Jsonb(answers), correct_count, passed, grading_source, attempt_id),
                )
                row = await cur.fetchone()
        except PsycopgError as exc:
            mapped = _map_attempt_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            existing = await get_attempt(attempt_id=attempt_id, conn=active_conn)
            if existing is None:
                raise AttemptNotFoundError()
            if await get_closure(attempt_id=attempt_id, conn=active_conn) is not None:
                raise AttemptClosedError()
            raise AttemptAlreadySubmittedError()
        return dict(row)

    return await _run(conn, _execute)


async def list_attempts(
    *, user_id: str, version_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """A learner's attempts on a version, newest first."""
    query = f"""
        select
            {_ATTEMPT_COLUMNS}
        from app.assessment_attempts
        where user_id = %s::uuid
          and version_id = %s::uuid
        order by started_at desc, id desc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, version_id))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def list_attempts_for_assessment(
    *, user_id: str, assessment_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    """A learner's attempts across every version of a placement, newest first."""
    query = f"""
        select
            {_ATTEMPT_COLUMNS}
        from app.assessment_attempts
        where user_id = %s::uuid
          and version_id in (
                select id from app.assessment_versions where assessment_id = %s::uuid
          )
        order by started_at desc, id desc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, assessment_id))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def latest_passed_attempt(
    *, user_id: str, version_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_ATTEMPT_COLUMNS}
        from app.assessment_attempts
        where user_id = %s::uuid
          and version_id = %s::uuid
          and passed = true
        order by submitted_at desc, id desc
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, version_id))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def latest_failed_submission_at(
    *, user_id: str, version_id: str, conn: Any | None = None
) -> Any | None:
    """When the learner last failed this version; the cooldown counts from here (ASMT01 Law 3)."""
    query = """
        select max(submitted_at)
          from app.assessment_attempts
         where user_id = %s::uuid
           and version_id = %s::uuid
           and passed = false
    """

    async def _execute(active_conn: Any) -> Any | None:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, version_id))
            row = await cur.fetchone()
        return row[0] if row is not None else None

    return await _run(conn, _execute)




async def _one(conn: Any, query: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def lock_attempt(*, attempt_id: str, conn: Any) -> dict[str, Any] | None:
    """Lock only after the caller holds subject, family and assessment locks."""
    return await _one(conn, f"select {_ATTEMPT_COLUMNS} from app.assessment_attempts "
                      "where id=%s::uuid for update", (attempt_id,))


async def get_state(*, attempt_id: str, conn: Any) -> dict[str, Any] | None:
    return await _one(conn, "select * from app.assessment_diploma_attempt_states where attempt_id=%s::uuid",
                      (attempt_id,))


async def get_closure(*, attempt_id: str, conn: Any) -> dict[str, Any] | None:
    return await _one(conn, "select * from app.assessment_attempt_closures where attempt_id=%s::uuid",
                      (attempt_id,))


async def get_acceptance(*, attempt_id: str, conn: Any) -> dict[str, Any] | None:
    return await _one(conn, "select * from app.assessment_conduct_acceptances where attempt_id=%s::uuid",
                      (attempt_id,))


async def get_command(*, user_id: str, command_id: str, conn: Any) -> dict[str, Any] | None:
    return await _one(
        conn,
        "select * from app.assessment_attempt_commands where user_id=%s::uuid and command_id=%s::uuid",
        (user_id, command_id),
    )


async def record_command(
    *, user_id: str, command_id: str, action: str, request_hash: str,
    attempt_id: str, resolution: str, original_http_status: int, conn: Any,
) -> dict[str, Any]:
    # Deliberately no ON CONFLICT: a cross-family command collision must roll
    # back the entire losing command before its accepted receipt is reread.
    row = await _one(
        conn,
        """insert into app.assessment_attempt_commands
        (user_id,command_id,action,request_hash,attempt_id,resolution,original_http_status)
        values(%s::uuid,%s::uuid,%s,%s,%s::uuid,%s,%s) returning *""",
        (user_id, command_id, action, request_hash, attempt_id, resolution, original_http_status),
    )
    assert row is not None
    return row


async def register_new(
    *, attempt_id: str, user_id: str, course_family_id: str,
    registration_ref: str, conn: Any,
) -> dict[str, Any]:
    row = await _one(
        conn,
        """insert into app.assessment_diploma_attempt_states
        (attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref)
        values(%s::uuid,%s::uuid,%s::uuid,true,'new',%s) returning *""",
        (attempt_id, user_id, course_family_id, registration_ref),
    )
    assert row is not None
    return row


async def save_acceptance(
    *, attempt_id: str, text_version: int, bundle_id: str, locale: str,
    bundle_hash: str, ratification_id: str, accepted_at: Any,
    evidence_kind: str = "direct", source_ref: str | None = None, conn: Any,
) -> dict[str, Any]:
    row = await _one(
        conn,
        """insert into app.assessment_conduct_acceptances
        (attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind,source_ref)
        values(%s::uuid,%s,%s,%s,%s,%s,%s::timestamptz,%s,%s) returning *""",
        (
            attempt_id,
            text_version,
            bundle_id,
            locale,
            bundle_hash,
            ratification_id,
            accepted_at,
            evidence_kind,
            source_ref,
        ),
    )
    assert row is not None
    return row


async def create_closure(
    *, attempt_id: str, reason: str, actor_user_id: str | None = None,
    retirement_version_id: str | None = None, transition_ref: str | None = None,
    transition_digest: str | None = None, retained_attempt_id: str | None = None, conn: Any,
) -> dict[str, Any]:
    """SQL takes clock_timestamp after the caller's terminal serialization locks."""
    row = await _one(
        conn,
        """insert into app.assessment_attempt_closures
        (attempt_id,reason,actor_user_id,retirement_version_id,transition_ref,transition_digest,retained_attempt_id)
        values(%s::uuid,%s,%s::uuid,%s::uuid,%s,%s,%s::uuid) returning *""",
        (
            attempt_id,
            reason,
            actor_user_id,
            retirement_version_id,
            transition_ref,
            transition_digest,
            retained_attempt_id,
        ),
    )
    assert row is not None
    return row


async def open_family_attempt(*, user_id: str, course_family_id: str, conn: Any) -> dict[str, Any] | None:
    return await _one(
        conn,
        """select x.* from app.assessment_diploma_attempt_states s
        join app.assessment_attempts x on x.id=s.attempt_id
        where s.user_id=%s::uuid and s.course_family_id=%s::uuid and s.is_open""",
        (user_id, course_family_id),
    )


async def list_family_attempts(*, user_id: str, course_family_id: str, conn: Any) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""select x.*,v.version as assessment_version,a.id as assessment_id,
                   a.course_family_id,s.registration_kind,s.is_open,c.reason as closure_reason,
                   c.closed_at,c.retained_attempt_id,c.retirement_version_id,c.transition_ref
              from app.assessment_attempts x
              join app.assessment_versions v on v.id=x.version_id
              join app.assessments a on a.id=v.assessment_id
              left join app.assessment_diploma_attempt_states s on s.attempt_id=x.id
              left join app.assessment_attempt_closures c on c.attempt_id=x.id
             where x.user_id=%s::uuid and a.course_family_id=%s::uuid and a.scope='family'
             order by x.started_at desc,x.id desc""", (user_id, course_family_id))
        return [dict(row) for row in await cur.fetchall()]


async def latest_family_terminal_at(*, user_id: str, course_family_id: str, conn: Any) -> datetime | None:
    """Only failed submission and voluntary cancel start the family cooldown."""
    async with conn.cursor() as cur:
        await cur.execute("""select max(event_at) from (
            select x.submitted_at as event_at from app.assessment_attempts x
              join app.assessment_versions v on v.id=x.version_id
              join app.assessments a on a.id=v.assessment_id
             where x.user_id=%s::uuid and a.course_family_id=%s::uuid
               and a.scope='family' and x.submitted_at is not null and x.passed=false
            union all
            select c.closed_at from app.assessment_attempt_closures c
              join app.assessment_diploma_attempt_states s on s.attempt_id=c.attempt_id
             where s.user_id=%s::uuid and s.course_family_id=%s::uuid
               and c.reason='voluntary_cancel'
        ) legitimate_terminals""", (user_id, course_family_id, user_id, course_family_id))
        row = await cur.fetchone()
    return row[0] if row is not None else None
