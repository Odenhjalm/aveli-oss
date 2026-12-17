from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


_BASIS_SELECT_COLUMNS = """
    id::text,
    user_id::text,
    intro_enrollment_id::text,
    intro_course_id::text,
    enrollment_granted_at,
    ordered_required_lesson_ids,
    final_lesson_id::text,
    final_lesson_position,
    final_lesson_identity_snapshot,
    required_lesson_snapshot,
    course_shape_hash,
    source_authority_version,
    basis_quality::text,
    idempotency_key_hash,
    source_evidence_snapshot,
    created_at,
    updated_at
"""


async def get_basis_by_intro_enrollment_id(
    *,
    intro_enrollment_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = (
        """
        select
            """
        + _BASIS_SELECT_COLUMNS
        + """
        from app.intro_enrollment_lesson_basis
        where intro_enrollment_id = %s::uuid
        limit 1
        """
    )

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


async def load_capture_candidate(
    *,
    intro_enrollment_id: str,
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
                c.required_enrollment_source::text as required_enrollment_source
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.id = %s::uuid
            limit 1
        ),
        active_required_lessons as (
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
                arl.lesson_id,
                arl.position,
                arl.lesson_title,
                arl.created_at
            from active_required_lessons as arl
            order by arl.position desc, arl.lesson_id desc
            limit 1
        ),
        all_pre_enrollment_lessons as (
            select
                count(*)::integer as lesson_count
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.created_at <= e.granted_at
        ),
        retired_pre_enrollment_lessons as (
            select
                count(*)::integer as lesson_count
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.created_at <= e.granted_at
             and l.retired = true
        ),
        existing_basis as (
            select id, idempotency_key_hash
            from app.intro_enrollment_lesson_basis
            where intro_enrollment_id = %s::uuid
            limit 1
        )
        select
            e.id::text as intro_enrollment_id,
            e.user_id::text as user_id,
            e.course_id::text as intro_course_id,
            e.enrollment_source,
            e.required_enrollment_source,
            e.granted_at as enrollment_granted_at,
            coalesce(
                (
                    select jsonb_agg(
                        jsonb_build_object(
                            'lesson_id',
                            arl.lesson_id::text,
                            'position',
                            arl.position,
                            'lesson_title',
                            arl.lesson_title,
                            'created_at',
                            arl.created_at
                        )
                        order by arl.position asc, arl.lesson_id asc
                    )
                    from active_required_lessons as arl
                ),
                '[]'::jsonb
            ) as required_lessons,
            (
                select count(*)::integer
                from active_required_lessons
            ) as active_required_lesson_count,
            (
                select lesson_count
                from all_pre_enrollment_lessons
            ) as pre_enrollment_lesson_count,
            (
                select lesson_count
                from retired_pre_enrollment_lessons
            ) as retired_pre_enrollment_lesson_count,
            fl.lesson_id::text as final_lesson_id,
            fl.position as final_lesson_position,
            fl.lesson_title as final_lesson_title,
            fl.created_at as final_lesson_created_at,
            (
                select eb.id::text
                from existing_basis as eb
            ) as existing_basis_id,
            (
                select eb.idempotency_key_hash
                from existing_basis as eb
            ) as existing_idempotency_key_hash
        from enrollment as e
        left join final_lesson as fl
          on true
    """
    params = (intro_enrollment_id, intro_enrollment_id)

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


async def insert_basis_if_absent(
    *,
    basis_id: str,
    user_id: str,
    intro_enrollment_id: str,
    intro_course_id: str,
    enrollment_granted_at: Any,
    ordered_required_lesson_ids: list[str],
    final_lesson_id: str,
    final_lesson_position: int,
    final_lesson_identity_snapshot: dict[str, Any],
    required_lesson_snapshot: list[dict[str, Any]],
    course_shape_hash: str,
    source_authority_version: str,
    basis_quality: str,
    idempotency_key_hash: str,
    source_evidence_snapshot: dict[str, Any],
    event_metadata: dict[str, Any],
    conn: Any | None = None,
) -> tuple[str, dict[str, Any]]:
    insert_query = (
        """
        insert into app.intro_enrollment_lesson_basis (
            id,
            user_id,
            intro_enrollment_id,
            intro_course_id,
            enrollment_granted_at,
            ordered_required_lesson_ids,
            final_lesson_id,
            final_lesson_position,
            final_lesson_identity_snapshot,
            required_lesson_snapshot,
            course_shape_hash,
            source_authority_version,
            basis_quality,
            idempotency_key_hash,
            source_evidence_snapshot
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s::uuid[],
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::app.intro_enrollment_lesson_basis_quality,
            %s,
            %s
        )
        on conflict (intro_enrollment_id) do nothing
        returning
            """
        + _BASIS_SELECT_COLUMNS
    )
    event_query = """
        insert into app.intro_enrollment_lesson_basis_events (
            basis_id,
            event_type,
            event_metadata
        )
        values (
            %s::uuid,
            %s::app.intro_enrollment_lesson_basis_event_type,
            %s
        )
    """

    async def _execute(active_conn: Any) -> tuple[str, dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    basis_id,
                    user_id,
                    intro_enrollment_id,
                    intro_course_id,
                    enrollment_granted_at,
                    ordered_required_lesson_ids,
                    final_lesson_id,
                    final_lesson_position,
                    Jsonb(final_lesson_identity_snapshot),
                    Jsonb(required_lesson_snapshot),
                    course_shape_hash,
                    source_authority_version,
                    basis_quality,
                    idempotency_key_hash,
                    Jsonb(source_evidence_snapshot),
                ),
            )
            inserted = await cur.fetchone()
            if inserted is not None:
                row = dict(inserted)
                await cur.execute(
                    event_query,
                    (
                        row["id"],
                        "created",
                        Jsonb(event_metadata),
                    ),
                )
                return "created", row

            await cur.execute(
                """
                select
                    """
                + _BASIS_SELECT_COLUMNS
                + """
                from app.intro_enrollment_lesson_basis
                where intro_enrollment_id = %s::uuid
                limit 1
                """,
                (intro_enrollment_id,),
            )
            existing = await cur.fetchone()
            if existing is None:
                raise RuntimeError(
                    "intro enrollment lesson basis conflict did not return row"
                )
            row = dict(existing)
            await cur.execute(
                event_query,
                (
                    row["id"],
                    "capture_replayed",
                    Jsonb(event_metadata),
                ),
            )
            return "capture_replayed", row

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


__all__ = [
    "get_basis_by_intro_enrollment_id",
    "insert_basis_if_absent",
    "load_capture_candidate",
]
