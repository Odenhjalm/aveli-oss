from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool

_MILESTONE_SELECT_COLUMNS = """
    id::text,
    user_id::text,
    intro_enrollment_id::text,
    intro_course_id::text,
    final_lesson_id::text,
    final_lesson_position,
    final_lesson_identity_snapshot,
    enrollment_time_required_lesson_snapshot,
    source_authority_version,
    grant_source,
    source_quality::text,
    observed_at,
    transition_window_started_at,
    transition_window_ends_at,
    idempotency_key_hash,
    source_evidence_snapshot,
    created_at,
    updated_at
"""


async def get_learner_basis_reference(
    *,
    user_id: str,
    course_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            b.intro_enrollment_id::text as intro_enrollment_id,
            b.final_lesson_id::text as final_lesson_id
        from app.intro_enrollment_lesson_basis as b
        where b.user_id = %s::uuid
          and b.intro_course_id = %s::uuid
        order by b.created_at desc
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_id))
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def get_milestone_by_intro_enrollment_id(
    *,
    intro_enrollment_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            """ + _MILESTONE_SELECT_COLUMNS + """
        from app.intro_transition_milestones
        where intro_enrollment_id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (intro_enrollment_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


def _validate_reconciliation_query_inputs(
    *,
    accepted_basis_qualities: tuple[str, ...],
    accepted_grant_sources: tuple[str, ...],
    batch_limit: int | None = None,
) -> tuple[list[str], list[str], int | None]:
    normalized_basis_qualities = sorted(
        {
            str(quality).strip()
            for quality in accepted_basis_qualities
            if str(quality).strip()
        }
    )
    normalized_grant_sources = sorted(
        {
            str(source).strip()
            for source in accepted_grant_sources
            if str(source).strip()
        }
    )
    if not normalized_basis_qualities:
        raise ValueError("accepted reconciliation basis qualities are required")
    if not normalized_grant_sources:
        raise ValueError("accepted reconciliation grant sources are required")
    if batch_limit is not None and not 1 <= int(batch_limit) <= 100:
        raise ValueError("reconciliation batch limit must be between 1 and 100")
    return (
        normalized_basis_qualities,
        normalized_grant_sources,
        int(batch_limit) if batch_limit is not None else None,
    )


async def list_future_flow_reconciliation_candidates(
    *,
    accepted_basis_qualities: tuple[str, ...],
    accepted_grant_sources: tuple[str, ...],
    batch_limit: int,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    """Return a bounded identity-only batch from immutable runtime evidence."""

    normalized_qualities, normalized_sources, normalized_limit = (
        _validate_reconciliation_query_inputs(
            accepted_basis_qualities=accepted_basis_qualities,
            accepted_grant_sources=accepted_grant_sources,
            batch_limit=batch_limit,
        )
    )
    assert normalized_limit is not None
    query = """
        select
            b.intro_enrollment_id::text as intro_enrollment_id,
            lc.completed_at as final_lesson_completed_at
        from app.intro_enrollment_lesson_basis as b
        join app.lesson_completions as lc
          on lc.user_id = b.user_id
         and lc.course_id = b.intro_course_id
         and lc.lesson_id = b.final_lesson_id
        join app.enrollment_lesson_access as ela
          on ela.user_id = b.user_id
         and ela.course_id = b.intro_course_id
         and ela.lesson_id = b.final_lesson_id
        left join app.intro_transition_milestones as itm
          on itm.intro_enrollment_id = b.intro_enrollment_id
        where b.basis_quality::text = any(%s::text[])
          and lc.completed_at + interval '7 days' > statement_timestamp()
          and itm.id is null
        order by
            lc.completed_at asc,
            b.intro_enrollment_id asc
        limit %s
    """
    params = (normalized_qualities, normalized_limit)

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_future_flow_reconciliation_candidate(
    *,
    intro_enrollment_id: str,
    accepted_basis_qualities: tuple[str, ...],
    accepted_grant_sources: tuple[str, ...],
    conn: Any | None = None,
) -> dict[str, Any]:
    """Strictly reload one candidate without consulting mutable course shape."""

    normalized_qualities, normalized_sources, _ = _validate_reconciliation_query_inputs(
        accepted_basis_qualities=accepted_basis_qualities,
        accepted_grant_sources=accepted_grant_sources,
    )
    query = """
        with requested as (
            select %s::uuid as intro_enrollment_id
        ),
        evaluated as (
            select statement_timestamp() as evaluated_at
        )
        select
            requested.intro_enrollment_id::text as intro_enrollment_id,
            b.id::text as basis_id,
            b.user_id::text as user_id,
            b.intro_course_id::text as intro_course_id,
            b.basis_quality::text as basis_quality,
            b.course_shape_hash as basis_course_shape_hash,
            b.source_authority_version as basis_source_authority_version,
            b.idempotency_key_hash as basis_idempotency_key_hash,
            b.source_evidence_snapshot as basis_source_evidence_snapshot,
            b.required_lesson_snapshot as required_lessons,
            b.final_lesson_id::text as final_lesson_id,
            b.final_lesson_position,
            b.final_lesson_identity_snapshot,
            ela.lesson_id is not null as final_lesson_unlocked,
            ela.lesson_id::text as trigger_lesson_id,
            ela.granted_at as trigger_granted_at,
            ela.grant_source as trigger_grant_source,
            lc.completed_at as final_lesson_completed_at,
            itm.id::text as existing_milestone_id,
            itm.idempotency_key_hash as existing_idempotency_key_hash,
            evaluated.evaluated_at as reconciliation_evaluated_at,
            coalesce(b.basis_quality::text = any(%s::text[]), false)
                as basis_quality_accepted,
            coalesce(ela.grant_source = any(%s::text[]), false)
                as grant_source_accepted,

            -- Use the durable learner signal for the timing anchor.
            coalesce(
                lc.completed_at + interval '7 days' > evaluated.evaluated_at,
                false
            ) as transition_window_active
        from requested
        cross join evaluated
        left join app.intro_enrollment_lesson_basis as b
          on b.intro_enrollment_id = requested.intro_enrollment_id
        left join app.enrollment_lesson_access as ela
          on ela.user_id = b.user_id
         and ela.course_id = b.intro_course_id
         and ela.lesson_id = b.final_lesson_id
        left join app.lesson_completions as lc
          on lc.user_id = b.user_id
         and lc.course_id = b.intro_course_id
         and lc.lesson_id = b.final_lesson_id
        left join app.intro_transition_milestones as itm
          on itm.intro_enrollment_id = requested.intro_enrollment_id
    """
    params = (intro_enrollment_id, normalized_qualities, normalized_sources)

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - requested always returns one row
            raise RuntimeError("reconciliation candidate reload returned no row")
        return dict(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_initial_enrollment_candidate(
    *,
    intro_enrollment_id: str,
    trigger_lesson_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.source::text as enrollment_source,
                ce.granted_at,
                ce.drip_started_at,
                ce.current_unlock_position,
                c.required_enrollment_source::text as required_enrollment_source,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.id = %s::uuid
            limit 1
        ),
        required_lessons as (
            select
                l.id as lesson_id,
                l.position,
                l.lesson_title,
                l.created_at
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.created_at <= e.granted_at
             and l.retired = false
            order by l.position asc, l.id asc
        ),
        final_lesson as (
            select
                rl.lesson_id,
                rl.position,
                rl.lesson_title,
                rl.created_at
            from required_lessons as rl
            where rl.position = (
                select max(position)
                from required_lessons
            )
            order by rl.lesson_id asc
            limit 1
        ),
        trigger_target as (
            select coalesce(%s::uuid, fl.lesson_id) as lesson_id
            from final_lesson as fl
        ),
        final_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from final_lesson as fl
            left join enrollment as e
              on true
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = fl.lesson_id
            limit 1
        ),
        trigger_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from trigger_target as tt
            left join enrollment as e
              on true
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = tt.lesson_id
            limit 1
        ),
        existing_milestone as (
            select id
            from app.intro_transition_milestones
            where intro_enrollment_id = %s::uuid
            limit 1
        )
        select
            e.id::text as intro_enrollment_id,
            e.user_id::text as user_id,
            e.course_id::text as intro_course_id,
            e.enrollment_source,
            e.required_enrollment_source,
            e.granted_at,
            e.drip_started_at,
            e.current_unlock_position,
            e.drip_mode,
            coalesce(
                (
                    select jsonb_agg(
                        jsonb_build_object(
                            'lesson_id',
                            rl.lesson_id::text,
                            'position',
                            rl.position,
                            'lesson_title',
                            rl.lesson_title,
                            'created_at',
                            rl.created_at
                        )
                        order by rl.position asc, rl.lesson_id asc
                    )
                    from required_lessons as rl
                ),
                '[]'::jsonb
            ) as required_lessons,
            (
                select count(*)::integer
                from required_lessons
            ) as required_lesson_count,
            fl.lesson_id::text as final_lesson_id,
            fl.position as final_lesson_position,
            fl.lesson_title as final_lesson_title,
            fl.created_at as final_lesson_created_at,
            fa.lesson_id is not null as final_lesson_unlocked,
            fa.granted_at as final_unlock_granted_at,
            fa.grant_source as final_unlock_grant_source,
            ta.lesson_id::text as trigger_lesson_id,
            ta.granted_at as trigger_granted_at,
            ta.grant_source as trigger_grant_source,
            (
                select em.id::text
                from existing_milestone as em
            ) as existing_milestone_id
        from enrollment as e
        left join final_lesson as fl
          on true
        left join final_access as fa
          on true
        left join trigger_access as ta
          on true
    """
    params = (intro_enrollment_id, trigger_lesson_id, intro_enrollment_id)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_lesson_access_grant_candidate(
    *,
    intro_enrollment_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.source::text as enrollment_source,
                ce.granted_at,
                ce.drip_started_at,
                ce.current_unlock_position,
                c.required_enrollment_source::text as required_enrollment_source,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.id = %s::uuid
            limit 1
        ),
        trigger_lesson as (
            select
                l.id,
                l.position,
                l.lesson_title,
                l.created_at
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.id = %s::uuid
            limit 1
        ),
        trigger_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from enrollment as e
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = %s::uuid
            limit 1
        ),
        existing_milestone as (
            select id
            from app.intro_transition_milestones
            where intro_enrollment_id = %s::uuid
            limit 1
        )
        select
            e.id::text as intro_enrollment_id,
            e.user_id::text as user_id,
            e.course_id::text as intro_course_id,
            e.enrollment_source,
            e.required_enrollment_source,
            e.granted_at,
            e.drip_started_at,
            e.current_unlock_position,
            e.drip_mode,
            tl.id::text as trigger_lesson_id,
            tl.position as trigger_lesson_position,
            tl.lesson_title as trigger_lesson_title,
            tl.created_at as trigger_lesson_created_at,
            ta.lesson_id is not null as trigger_lesson_unlocked,
            ta.granted_at as trigger_granted_at,
            ta.grant_source as trigger_grant_source,
            (
                select em.id::text
                from existing_milestone as em
            ) as existing_milestone_id
        from enrollment as e
        left join trigger_lesson as tl
          on true
        left join trigger_access as ta
          on true
    """
    params = (intro_enrollment_id, lesson_id, lesson_id, intro_enrollment_id)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_basis_backed_milestone_candidate(
    *,
    intro_enrollment_id: str,
    lesson_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.source::text as enrollment_source,
                ce.granted_at,
                ce.drip_started_at,
                ce.current_unlock_position,
                c.required_enrollment_source::text as required_enrollment_source,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.id = %s::uuid
            limit 1
        ),
        basis as (
            select
                b.id,
                b.user_id,
                b.intro_enrollment_id,
                b.intro_course_id,
                b.final_lesson_id,
                b.final_lesson_position,
                b.final_lesson_identity_snapshot,
                b.required_lesson_snapshot,
                b.course_shape_hash,
                b.source_authority_version,
                b.basis_quality::text as basis_quality,
                b.idempotency_key_hash,
                b.source_evidence_snapshot
            from app.intro_enrollment_lesson_basis as b
            where b.intro_enrollment_id = %s::uuid
            limit 1
        ),
        trigger_target as (
            select coalesce(%s::uuid, b.final_lesson_id) as lesson_id
            from basis as b
        ),
        trigger_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from trigger_target as tt
            left join enrollment as e
              on true
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = tt.lesson_id
            limit 1
        ),
        final_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from basis as b
            left join enrollment as e
              on true
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = b.final_lesson_id
            limit 1
        ),
        existing_milestone as (
            select id, idempotency_key_hash
            from app.intro_transition_milestones
            where intro_enrollment_id = %s::uuid
            limit 1
        )
        select
            e.id::text as intro_enrollment_id,
            e.user_id::text as user_id,
            e.course_id::text as intro_course_id,
            e.enrollment_source,
            e.required_enrollment_source,
            e.granted_at,
            e.drip_started_at,
            e.current_unlock_position,
            e.drip_mode,
            b.id::text as basis_id,
            b.basis_quality,
            b.course_shape_hash as basis_course_shape_hash,
            b.source_authority_version as basis_source_authority_version,
            b.idempotency_key_hash as basis_idempotency_key_hash,
            b.source_evidence_snapshot as basis_source_evidence_snapshot,
            b.required_lesson_snapshot as required_lessons,
            jsonb_array_length(b.required_lesson_snapshot) as required_lesson_count,
            b.final_lesson_id::text as final_lesson_id,
            b.final_lesson_position,
            b.final_lesson_identity_snapshot,
            b.final_lesson_identity_snapshot ->> 'lesson_title'
              as final_lesson_title,
            b.final_lesson_identity_snapshot ->> 'created_at'
              as final_lesson_created_at,
            fa.lesson_id is not null as final_lesson_unlocked,
            fa.granted_at as final_unlock_granted_at,
            fa.grant_source as final_unlock_grant_source,
            ta.lesson_id::text as trigger_lesson_id,
            ta.granted_at as trigger_granted_at,
            ta.grant_source as trigger_grant_source,
            (
                select em.id::text
                from existing_milestone as em
            ) as existing_milestone_id,
            (
                select em.idempotency_key_hash
                from existing_milestone as em
            ) as existing_idempotency_key_hash
        from enrollment as e
        left join basis as b
          on b.user_id = e.user_id
         and b.intro_course_id = e.course_id
        left join trigger_access as ta
          on true
        left join final_access as fa
          on true
    """
    params = (intro_enrollment_id, intro_enrollment_id, lesson_id, intro_enrollment_id)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def insert_milestone_if_absent(
    *,
    user_id: str,
    intro_enrollment_id: str,
    intro_course_id: str,
    final_lesson_id: str,
    final_lesson_position: int,
    final_lesson_identity_snapshot: dict[str, Any],
    enrollment_time_required_lesson_snapshot: list[dict[str, Any]],
    source_authority_version: str,
    grant_source: str,
    source_quality: str,
    observed_at: Any,
    transition_window_started_at: Any,
    transition_window_ends_at: Any,
    idempotency_key_hash: str,
    source_evidence_snapshot: dict[str, Any],
    event_metadata: dict[str, Any],
    conn: Any | None = None,
) -> tuple[str, dict[str, Any]]:
    insert_query = (
        """
        insert into app.intro_transition_milestones (
            user_id,
            intro_enrollment_id,
            intro_course_id,
            final_lesson_id,
            final_lesson_position,
            final_lesson_identity_snapshot,
            enrollment_time_required_lesson_snapshot,
            source_authority_version,
            grant_source,
            source_quality,
            observed_at,
            transition_window_started_at,
            transition_window_ends_at,
            idempotency_key_hash,
            source_evidence_snapshot
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::app.intro_transition_milestone_source_quality,
            %s,
            %s,
            %s,
            %s,
            %s
        )
        on conflict do nothing
        returning
            """
        + _MILESTONE_SELECT_COLUMNS
    )

    async def _execute(active_conn: Any) -> tuple[str, dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    user_id,
                    intro_enrollment_id,
                    intro_course_id,
                    final_lesson_id,
                    final_lesson_position,
                    Jsonb(final_lesson_identity_snapshot),
                    Jsonb(enrollment_time_required_lesson_snapshot),
                    source_authority_version,
                    grant_source,
                    source_quality,
                    observed_at,
                    transition_window_started_at,
                    transition_window_ends_at,
                    idempotency_key_hash,
                    Jsonb(source_evidence_snapshot),
                ),
            )
            inserted = await cur.fetchone()
            if inserted is not None:
                row = dict(inserted)
                await append_milestone_event(
                    milestone_id=row["id"],
                    event_type="created",
                    idempotency_key_hash=idempotency_key_hash,
                    event_metadata=event_metadata,
                    conn=active_conn,
                )
                return "created", row

            await cur.execute(
                """
                select
                    """
                + _MILESTONE_SELECT_COLUMNS
                + """
                from app.intro_transition_milestones
                where intro_enrollment_id = %s::uuid
                limit 1
                """,
                (intro_enrollment_id,),
            )
            existing = await cur.fetchone()
            if existing is None:
                raise RuntimeError("intro transition milestone conflict returned no row")
            return "conflict_existing", dict(existing)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _execute(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


async def append_milestone_event(
    *,
    milestone_id: str,
    event_type: str,
    idempotency_key_hash: str | None,
    event_metadata: dict[str, Any],
    conn: Any | None = None,
) -> None:
    query = """
        insert into app.intro_transition_milestone_events (
            milestone_id,
            event_type,
            idempotency_key_hash,
            event_metadata
        )
        values (
            %s::uuid,
            %s::app.intro_transition_milestone_event_type,
            %s,
            %s
        )
    """

    async def _execute(active_conn: Any) -> None:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    milestone_id,
                    event_type,
                    idempotency_key_hash,
                    Jsonb(event_metadata),
                ),
            )

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            await _execute(active_conn)
            await active_conn.commit()
        except Exception:
            await active_conn.rollback()
            raise


__all__ = [
    "append_milestone_event",
    "get_milestone_by_intro_enrollment_id",
    "insert_milestone_if_absent",
    "list_future_flow_reconciliation_candidates",
    "load_basis_backed_milestone_candidate",
    "load_future_flow_reconciliation_candidate",
    "load_initial_enrollment_candidate",
    "load_lesson_access_grant_candidate",
]
