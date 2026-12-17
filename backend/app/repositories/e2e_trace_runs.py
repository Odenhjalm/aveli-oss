from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


class TraceRunConflictError(RuntimeError):
    """Raised when a trace run violates ledger uniqueness."""


async def create_trace_run(
    *,
    trace_key: str,
    trace_owner: str,
    environment: str,
    requested_by_user_id: str | UUID,
) -> dict[str, Any]:
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.e2e_trace_runs (
                        trace_key,
                        trace_owner,
                        environment,
                        requested_by_user_id
                    )
                    VALUES (%s, %s, %s, %s::uuid)
                    RETURNING *
                    """,
                    (
                        trace_key,
                        trace_owner,
                        environment,
                        str(requested_by_user_id),
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()
    except errors.UniqueViolation as exc:
        raise TraceRunConflictError("trace_key already exists") from exc
    if row is None:
        raise RuntimeError("created e2e trace run was not returned")
    return dict(row)


async def set_trace_synthetic_identity(
    *,
    trace_run_id: str | UUID,
    synthetic_user_id: str | UUID,
    synthetic_email: str,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.e2e_trace_runs
                   SET synthetic_user_id = %s::uuid,
                       synthetic_email = %s,
                       updated_at = now()
                 WHERE id = %s::uuid
                RETURNING *
                """,
                (str(synthetic_user_id), synthetic_email, str(trace_run_id)),
            )
            row = await cur.fetchone()
        await conn.commit()
    return dict(row) if row else None


async def update_trace_run_status(
    trace_run_id: str | UUID,
    *,
    status: str,
    failure_reason: str | None = None,
    retained_reason: str | None = None,
    cleanup_started: bool = False,
    cleanup_finished: bool = False,
    verified: bool = False,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.e2e_trace_runs
                   SET status = %s,
                       failure_reason = COALESCE(%s, failure_reason),
                       retained_reason = COALESCE(%s, retained_reason),
                       cleanup_started_at = CASE
                         WHEN %s THEN COALESCE(cleanup_started_at, now())
                         ELSE cleanup_started_at
                       END,
                       cleanup_finished_at = CASE
                         WHEN %s THEN now()
                         ELSE cleanup_finished_at
                       END,
                       verified_at = CASE
                         WHEN %s THEN now()
                         ELSE verified_at
                       END,
                       updated_at = now()
                 WHERE id = %s::uuid
                RETURNING *
                """,
                (
                    status,
                    failure_reason,
                    retained_reason,
                    cleanup_started,
                    cleanup_finished,
                    verified,
                    str(trace_run_id),
                ),
            )
            row = await cur.fetchone()
        await conn.commit()
    return dict(row) if row else None


async def record_artifact(
    *,
    trace_run_id: str | UUID,
    artifact_type: str,
    artifact_ref: str,
    cleanup_order: int,
    artifact_uuid: str | UUID | None = None,
    artifact_metadata: dict[str, Any] | None = None,
    cleanup_status: str = "pending",
    retained_reason: str | None = None,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.e2e_trace_artifacts (
                    trace_run_id,
                    artifact_type,
                    artifact_ref,
                    artifact_uuid,
                    artifact_metadata,
                    cleanup_status,
                    cleanup_order,
                    retained_reason
                )
                VALUES (
                    %s::uuid,
                    %s,
                    %s,
                    %s::uuid,
                    %s,
                    %s,
                    %s,
                    %s
                )
                RETURNING *
                """,
                (
                    str(trace_run_id),
                    artifact_type,
                    artifact_ref,
                    str(artifact_uuid) if artifact_uuid else None,
                    Jsonb(artifact_metadata or {}),
                    cleanup_status,
                    int(cleanup_order),
                    retained_reason,
                ),
            )
            row = await cur.fetchone()
        await conn.commit()
    if row is None:
        raise RuntimeError("created e2e trace artifact was not returned")
    return dict(row)


async def mark_artifact_cleanup_status(
    artifact_id: str | UUID,
    *,
    cleanup_status: str,
    failure_reason: str | None = None,
    retained_reason: str | None = None,
    cleanup_started: bool = False,
    cleanup_finished: bool = False,
    verified: bool = False,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.e2e_trace_artifacts
                   SET cleanup_status = %s,
                       failure_reason = COALESCE(%s, failure_reason),
                       retained_reason = COALESCE(%s, retained_reason),
                       cleanup_started_at = CASE
                         WHEN %s THEN COALESCE(cleanup_started_at, now())
                         ELSE cleanup_started_at
                       END,
                       cleanup_finished_at = CASE
                         WHEN %s THEN now()
                         ELSE cleanup_finished_at
                       END,
                       verified_at = CASE
                         WHEN %s THEN now()
                         ELSE verified_at
                       END,
                       updated_at = now()
                 WHERE id = %s::uuid
                RETURNING *
                """,
                (
                    cleanup_status,
                    failure_reason,
                    retained_reason,
                    cleanup_started,
                    cleanup_finished,
                    verified,
                    str(artifact_id),
                ),
            )
            row = await cur.fetchone()
        await conn.commit()
    return dict(row) if row else None


async def get_trace_run(trace_run_id: str | UUID) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT *
                  FROM app.e2e_trace_runs
                 WHERE id = %s::uuid
                 LIMIT 1
                """,
                (str(trace_run_id),),
            )
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_trace_artifacts(trace_run_id: str | UUID) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT *
                  FROM app.e2e_trace_artifacts
                 WHERE trace_run_id = %s::uuid
                 ORDER BY cleanup_order ASC, created_at ASC, id ASC
                """,
                (str(trace_run_id),),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_trace_artifacts_for_cleanup(
    trace_run_id: str | UUID,
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT *
                  FROM app.e2e_trace_artifacts
                 WHERE trace_run_id = %s::uuid
                 ORDER BY cleanup_order DESC, created_at DESC, id DESC
                """,
                (str(trace_run_id),),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_trace_status(trace_run_id: str | UUID) -> dict[str, Any] | None:
    run = await get_trace_run(trace_run_id)
    if run is None:
        return None
    run["artifacts"] = await list_trace_artifacts(trace_run_id)
    return run
