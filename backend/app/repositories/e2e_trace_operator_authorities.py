from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping
from uuid import UUID

from psycopg.rows import dict_row

from ..db import pool

_SCOPE = "e2e_trace_management"
_VALID_ENVIRONMENTS = frozenset({"local", "staging", "production"})
_COLUMNS = (
    "id",
    "user_id",
    "trace_owner",
    "environment",
    "scope",
    "status",
    "expires_at",
    "revoked_at",
    "bound_trace_run_id",
    "granted_by_user_id",
    "synthetic_identity",
    "membership_id",
    "created_at",
    "updated_at",
)
_SELECT = f"""
    SELECT {", ".join(_COLUMNS)}
      FROM app.e2e_trace_operator_authorities
"""


def _normalize_row(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _normalize_scope(scope: str) -> str:
    normalized = str(scope or "").strip().lower()
    if normalized != _SCOPE:
        raise ValueError("invalid e2e trace operator scope")
    return normalized


def _normalize_environment(environment: str) -> str:
    normalized = str(environment or "").strip().lower()
    if normalized not in _VALID_ENVIRONMENTS:
        raise ValueError("invalid e2e trace operator environment")
    return normalized


async def grant_operator_authority(
    *,
    user_id: str | UUID,
    trace_owner: str,
    environment: str,
    expires_at: datetime,
    granted_by_user_id: str | UUID,
    scope: str = _SCOPE,
    synthetic_identity: bool = False,
    membership_id: str | UUID | None = None,
) -> dict[str, Any]:
    normalized_owner = str(trace_owner or "").strip()
    if not normalized_owner:
        raise ValueError("trace_owner must not be blank")
    normalized_environment = _normalize_environment(environment)
    normalized_scope = _normalize_scope(scope)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                INSERT INTO app.e2e_trace_operator_authorities (
                    user_id,
                    trace_owner,
                    environment,
                    scope,
                    expires_at,
                    granted_by_user_id,
                    synthetic_identity,
                    membership_id
                )
                VALUES (%s::uuid, %s, %s, %s, %s, %s::uuid, %s, %s::uuid)
                RETURNING {", ".join(_COLUMNS)}
                """,
                (
                    str(user_id),
                    normalized_owner,
                    normalized_environment,
                    normalized_scope,
                    expires_at,
                    str(granted_by_user_id),
                    bool(synthetic_identity),
                    str(membership_id) if membership_id else None,
                ),
            )
            row = await cur.fetchone()
        await conn.commit()
    if row is None:
        raise RuntimeError("created e2e trace operator authority was not returned")
    return dict(row)


async def get_operator_authority(
    authority_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_SELECT}
                 WHERE id = %s::uuid
                 LIMIT 1
                """,
                (str(authority_id),),
            )
            row = await cur.fetchone()
    return _normalize_row(row)


async def get_active_operator_authority_for_user(
    user_id: str | UUID,
    *,
    environment: str | None = None,
    scope: str = _SCOPE,
) -> dict[str, Any] | None:
    normalized_scope = _normalize_scope(scope)
    normalized_environment = (
        _normalize_environment(environment) if environment is not None else None
    )
    environment_filter_sql = ""
    params: tuple[Any, ...] = (str(user_id), normalized_scope)
    if normalized_environment is not None:
        environment_filter_sql = "\n                   AND environment = %s"
        params = (*params, normalized_environment)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_SELECT}
                 WHERE user_id = %s::uuid
                   AND scope = %s
                   AND status = 'active'
                   AND revoked_at IS NULL
                   AND expires_at > now(){environment_filter_sql}
                 ORDER BY created_at DESC, id DESC
                 LIMIT 1
                """,
                params,
            )
            row = await cur.fetchone()
    return _normalize_row(row)


async def bind_operator_authority_to_trace(
    *,
    authority_id: str | UUID,
    trace_run_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.e2e_trace_operator_authorities
                   SET bound_trace_run_id = %s::uuid,
                       updated_at = now()
                 WHERE id = %s::uuid
                   AND scope = %s
                   AND status = 'active'
                   AND revoked_at IS NULL
                   AND expires_at > now()
                   AND (
                     bound_trace_run_id IS NULL
                     OR bound_trace_run_id = %s::uuid
                   )
                 RETURNING {", ".join(_COLUMNS)}
                """,
                (str(trace_run_id), str(authority_id), _SCOPE, str(trace_run_id)),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _normalize_row(row)


async def revoke_operator_authority(
    authority_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.e2e_trace_operator_authorities
                   SET status = 'revoked',
                       revoked_at = COALESCE(revoked_at, now()),
                       updated_at = now()
                 WHERE id = %s::uuid
                 RETURNING {", ".join(_COLUMNS)}
                """,
                (str(authority_id),),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _normalize_row(row)


__all__ = [
    "bind_operator_authority_to_trace",
    "get_active_operator_authority_for_user",
    "get_operator_authority",
    "grant_operator_authority",
    "revoke_operator_authority",
]
