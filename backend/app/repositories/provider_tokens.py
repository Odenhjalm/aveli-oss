from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ProviderRoomMappingRow = dict[str, Any]
ProviderTokenEvidenceRow = dict[str, Any]
ProviderFailureEvidenceRow = dict[str, Any]
ProviderEvidenceAuditRow = dict[str, Any]
ProviderRoomMappingTokenHorizon = dict[str, Any]


@asynccontextmanager
async def live_lesson_admission_lock(subject_id: str):
    """Serialize this subject's consuming admissions across rooms and workers."""
    async with pool.connection() as conn:
        await conn.execute(
            "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
            ("gm2_live_lesson:" + subject_id,),
        )
        yield conn


async def read_consumed_live_gatherings(*, subject_id: str, conn: Any) -> set[str]:
    """Count lessons, preserving refreshes and every cross-classroom doorway."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select distinct split_part(mapping.backend_live_activity_key,
                                       ':gathering:', 2) as gathering_id
            from app.provider_token_evidence as evidence
            join app.provider_room_mappings as mapping
              on mapping.id = evidence.room_mapping_id
            where evidence.subject_id = %s::uuid
              and evidence.token_event_type = 'issued'
              and evidence.token_result = 'allowed'
              and evidence.role_claim = 'participant'
              and not (evidence.authority_sources ? 'classroom_access:registered_lesson_invitation')
              and evidence.authority_sources ?| array[
                  'live_projection:live', 'live_projection:ending'
              ]
            """,
            (subject_id,),
        )
        return {row["gathering_id"] for row in await cur.fetchall()}


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def read_room_mapping_token_horizon(
    *,
    room_mapping_id: str,
    provider_name: str = "livekit",
    maximum_token_ttl_seconds: int = 10 * 60,
    evaluated_at: datetime | None = None,
    conn: Any | None = None,
) -> ProviderRoomMappingTokenHorizon:
    """Evaluate the accepted-token horizon for one exact provider mapping."""

    query = """
        select
            mapping.id::text as room_mapping_id,
            mapping.provider_name as mapping_provider_name,
            mapping.classroom_id::text as mapping_classroom_id,
            evidence.id::text as token_evidence_id,
            evidence.provider_name as token_provider_name,
            evidence.classroom_id::text as token_classroom_id,
            evidence.token_event_type,
            evidence.token_result,
            evidence.token_expires_at,
            evidence.token_fingerprint_hash,
            evidence.occurred_at
        from app.provider_room_mappings as mapping
        left join app.provider_token_evidence as evidence
          on evidence.room_mapping_id = mapping.id
         and (
             evidence.token_event_type = 'issued'
             or evidence.token_result = 'allowed'
         )
        where mapping.id = %s::uuid
          and mapping.provider_name = %s
        order by evidence.occurred_at asc, evidence.id asc
    """

    async def _read(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (room_mapping_id, provider_name))
            return [dict(row) for row in await cur.fetchall()]

    if conn is not None:
        rows = await _read(conn)
    else:
        async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
            rows = await _read(owned_conn)

    now = _as_aware_utc(evaluated_at or datetime.now(UTC))
    ttl_seconds = max(1, int(maximum_token_ttl_seconds))
    if not rows:
        return {
            "room_mapping_id": room_mapping_id,
            "status": "operator_review",
            "reason_code": "provider_room_mapping_missing",
            "accepted_token_count": 0,
            "invalid_evidence_count": 0,
            "maximum_token_expires_at": None,
            "evaluated_at": now,
            "horizon_satisfied": False,
        }

    accepted_expiries: list[datetime] = []
    invalid_evidence_count = 0
    fingerprint_expiries: dict[str, datetime] = {}
    for row in rows:
        evidence_id = row.get("token_evidence_id")
        if evidence_id is None:
            continue
        expiry = row.get("token_expires_at")
        occurred_at = row.get("occurred_at")
        is_exact_issuance = (
            row.get("token_event_type") == "issued"
            and row.get("token_result") == "allowed"
            and row.get("token_provider_name") == row.get("mapping_provider_name")
            and row.get("token_classroom_id") == row.get("mapping_classroom_id")
            and isinstance(expiry, datetime)
            and isinstance(occurred_at, datetime)
        )
        if not is_exact_issuance:
            invalid_evidence_count += 1
            continue

        normalized_expiry = _as_aware_utc(expiry)
        normalized_occurred_at = _as_aware_utc(occurred_at)
        latest_policy_expiry = normalized_occurred_at + timedelta(
            seconds=ttl_seconds + 5
        )
        if (
            normalized_expiry <= normalized_occurred_at
            or normalized_expiry > latest_policy_expiry
        ):
            invalid_evidence_count += 1
            continue

        fingerprint = str(row.get("token_fingerprint_hash") or "").strip()
        prior_expiry = fingerprint_expiries.get(fingerprint) if fingerprint else None
        if prior_expiry is not None and prior_expiry != normalized_expiry:
            invalid_evidence_count += 1
            continue
        if fingerprint:
            fingerprint_expiries[fingerprint] = normalized_expiry
        accepted_expiries.append(normalized_expiry)

    maximum_expiry = max(accepted_expiries) if accepted_expiries else None
    if invalid_evidence_count:
        status = "operator_review"
        reason_code = "provider_token_horizon_evidence_ambiguous"
        satisfied = False
    elif maximum_expiry is None:
        status = "satisfied"
        reason_code = "provider_token_horizon_empty"
        satisfied = True
    elif now >= maximum_expiry:
        status = "satisfied"
        reason_code = "provider_token_horizon_elapsed"
        satisfied = True
    else:
        status = "pending"
        reason_code = "provider_token_horizon_pending"
        satisfied = False

    return {
        "room_mapping_id": str(rows[0]["room_mapping_id"]),
        "status": status,
        "reason_code": reason_code,
        "accepted_token_count": len(accepted_expiries),
        "invalid_evidence_count": invalid_evidence_count,
        "maximum_token_expires_at": maximum_expiry,
        "evaluated_at": now,
        "horizon_satisfied": satisfied,
    }


async def list_active_room_mappings(
    *,
    provider_name: str,
    classroom_id: str,
    backend_live_activity_key: str,
) -> list[ProviderRoomMappingRow]:
    query = """
        select
            mapping.id::text as id,
            mapping.provider_name,
            mapping.classroom_id::text as classroom_id,
            mapping.backend_live_activity_key,
            mapping.provider_room_id,
            mapping.provider_room_name,
            mapping.mapping_status,
            mapping.idempotency_key
        from app.provider_room_mappings as mapping
        where mapping.provider_name = %s
          and mapping.classroom_id = %s::uuid
          and mapping.backend_live_activity_key = %s
          and mapping.mapping_status = 'active'
        order by mapping.accepted_at desc, mapping.id desc
        limit 2
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    provider_name,
                    classroom_id,
                    backend_live_activity_key,
                ),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def append_token_evidence(
    *,
    provider_name: str,
    classroom_id: str,
    subject_id: str | None,
    token_event_type: str,
    token_result: str,
    room_mapping_id: str | None = None,
    role_claim: str | None = None,
    token_expires_at: Any | None = None,
    token_fingerprint_hash: str | None = None,
    authority_sources: list[str] | None = None,
    failure_reason_code: str | None = None,
    conn: Any,
) -> ProviderTokenEvidenceRow:
    query = """
        insert into app.provider_token_evidence (
            room_mapping_id,
            provider_name,
            classroom_id,
            subject_id,
            token_event_type,
            token_result,
            role_claim,
            token_expires_at,
            token_fingerprint_hash,
            authority_sources,
            failure_reason_code
        )
        values (
            %s::uuid,
            %s,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s::timestamptz,
            %s,
            %s::jsonb,
            %s
        )
        returning
            id::text as id,
            room_mapping_id::text as room_mapping_id,
            provider_name,
            classroom_id::text as classroom_id,
            subject_id::text as subject_id,
            token_event_type,
            token_result,
            role_claim,
            token_expires_at,
            token_fingerprint_hash,
            authority_sources,
            failure_reason_code,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                room_mapping_id,
                provider_name,
                classroom_id,
                subject_id,
                token_event_type,
                token_result,
                role_claim,
                token_expires_at,
                token_fingerprint_hash,
                Jsonb(authority_sources or []),
                failure_reason_code,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider token evidence insert did not return a row")
    return dict(row)


async def append_failure_evidence(
    *,
    provider_name: str,
    failure_code: str,
    room_mapping_id: str | None = None,
    evidence_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderFailureEvidenceRow:
    query = """
        insert into app.provider_failure_evidence (
            room_mapping_id,
            provider_name,
            failure_scope,
            failure_status,
            failure_code,
            evidence_metadata
        )
        values (
            %s::uuid,
            %s,
            'token',
            'failed_closed',
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            room_mapping_id::text as room_mapping_id,
            provider_name,
            failure_scope,
            failure_status,
            failure_code,
            evidence_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                room_mapping_id,
                provider_name,
                failure_code,
                Jsonb(evidence_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider failure evidence insert did not return a row")
    return dict(row)


async def append_audit_event(
    *,
    provider_name: str,
    audit_event_type: str,
    room_mapping_id: str | None = None,
    token_evidence_id: str | None = None,
    failure_evidence_id: str | None = None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ProviderEvidenceAuditRow:
    query = """
        insert into app.provider_evidence_audit_events (
            provider_name,
            audit_event_type,
            room_mapping_id,
            token_evidence_id,
            failure_evidence_id,
            audit_metadata
        )
        values (
            %s,
            %s,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::jsonb
        )
        returning
            id::text as id,
            provider_name,
            audit_event_type,
            room_mapping_id::text as room_mapping_id,
            token_evidence_id::text as token_evidence_id,
            failure_evidence_id::text as failure_evidence_id,
            audit_metadata,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                provider_name,
                audit_event_type,
                room_mapping_id,
                token_evidence_id,
                failure_evidence_id,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("provider evidence audit insert did not return a row")
    return dict(row)
