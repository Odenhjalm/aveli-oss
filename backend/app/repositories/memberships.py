from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from psycopg.rows import dict_row

from ..db import get_conn, pool
from ..utils.membership_status import is_membership_active
from . import membership_support

MembershipRow = dict[str, Any]
_UNSET = object()
_MEMBERSHIP_COLUMNS = (
    "membership_id",
    "user_id",
    "status",
    "effective_at",
    "expires_at",
    "canceled_at",
    "ended_at",
    "source",
    "provider",
    "provider_customer_id",
    "provider_subscription_id",
    "created_at",
    "updated_at",
)
_MEMBERSHIP_SELECT = f"""
    SELECT {", ".join(_MEMBERSHIP_COLUMNS)},
           EXISTS(SELECT 1 FROM app.education_membership_credits ec
                  WHERE ec.user_id=memberships.user_id) AS education_credit_recorded
      FROM app.memberships
"""


async def get_membership(user_id: str, *, conn: Any | None = None) -> MembershipRow | None:
    async def _execute(active_conn: Any) -> MembershipRow | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_MEMBERSHIP_SELECT}
                 WHERE user_id = %s
                 LIMIT 1
                """,
                (user_id,),
            )
            row = await cur.fetchone()
        return _normalize_membership_row(row)

    if conn is not None:
        return await _execute(conn)

    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_MEMBERSHIP_SELECT}
             WHERE user_id = %s
             LIMIT 1
            """,
            (user_id,),
        )
        row = await cur.fetchone()
    return _normalize_membership_row(row)


async def get_membership_for_update(
    user_id: str,
    *,
    conn: Any,
) -> MembershipRow | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            {_MEMBERSHIP_SELECT}
             WHERE user_id = %s
             LIMIT 1
             FOR UPDATE
            """,
            (user_id,),
        )
        row = await cur.fetchone()
    return _normalize_membership_row(row)


async def list_current_member_user_ids() -> list[str]:
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT DISTINCT user_id
              FROM app.memberships
             WHERE status = 'active'
                OR (status = 'canceled' AND expires_at IS NOT NULL AND expires_at > now())
            """
        )
        rows = await cur.fetchall()
    return [str(row["user_id"]) for row in (rows or []) if row.get("user_id")]


async def upsert_membership_record(
    user_id: str,
    *,
    status: str | None = None,
    effective_at: datetime | None | object = _UNSET,
    expires_at: datetime | None | object = _UNSET,
    canceled_at: datetime | None | object = _UNSET,
    ended_at: datetime | None | object = _UNSET,
    source: str | None | object = _UNSET,
    provider: str | None | object = _UNSET,
    provider_customer_id: str | None | object = _UNSET,
    provider_subscription_id: str | None | object = _UNSET,
    allow_downgrade: bool = False,
    conn: Any | None = None,
) -> MembershipRow:
    if conn is not None:
        existing = await get_membership(user_id, conn=conn)
    else:
        existing = await get_membership(user_id)
    if conn is None and (existing or {}).get('education_credit_recorded'):
        async with membership_support.membership_grant_transaction(user_id) as owned:
            return await upsert_membership_record(user_id,status=status,effective_at=effective_at,expires_at=expires_at,
                canceled_at=canceled_at,ended_at=ended_at,source=source,provider=provider,provider_customer_id=provider_customer_id,
                provider_subscription_id=provider_subscription_id,allow_downgrade=allow_downgrade,conn=owned)
    if conn is not None and (existing or {}).get('education_credit_recorded'):
        await membership_support.lock_membership_subject(user_id,conn=conn)
        existing=await get_membership(user_id,conn=conn)
    membership_id = str((existing or {}).get("membership_id") or uuid4())

    resolved_status = str(status or (existing or {}).get("status") or "inactive").strip().lower()
    raw_source = _resolve_explicit(source, (existing or {}).get("source"))
    resolved_source = str(raw_source or "").strip().lower()
    if not resolved_source:
        raise RuntimeError("app.memberships requires explicit canonical source")

    values = {
        "membership_id": membership_id,
        "user_id": user_id,
        "status": resolved_status,
        "effective_at": _resolve_explicit(effective_at, (existing or {}).get("effective_at")),
        "expires_at": _resolve_explicit(expires_at, (existing or {}).get("expires_at")),
        "canceled_at": _resolve_explicit(canceled_at, (existing or {}).get("canceled_at")),
        "ended_at": _resolve_explicit(ended_at, (existing or {}).get("ended_at")),
        "source": resolved_source,
        "provider": _normalize_optional_text(
            _resolve_explicit(provider, (existing or {}).get("provider"))
        ),
        "provider_customer_id": _normalize_optional_text(
            _resolve_explicit(
                provider_customer_id,
                (existing or {}).get("provider_customer_id"),
            )
        ),
        "provider_subscription_id": _normalize_optional_text(
            _resolve_explicit(
                provider_subscription_id,
                (existing or {}).get("provider_subscription_id"),
            )
        ),
    }
    if values["source"] == "referral" and values["expires_at"] is None:
        raise RuntimeError("referral memberships require expires_at")

    if (existing or {}).get('education_credit_recorded'):
        from ..services.education_membership_access_service import protect_write
        values=await protect_write(conn,user_id,existing,values)

    if not allow_downgrade:
        reason = _membership_downgrade_reason(existing, values)
        if reason is not None:
            await membership_support.insert_billing_log(
                user_id=user_id,
                step="membership_downgrade_refused",
                info={
                    "reason": reason,
                    "kept_expires_at": _isoformat(
                        (existing or {}).get("expires_at")
                    ),
                    "incoming_expires_at": _isoformat(values["expires_at"]),
                    "kept_status": str((existing or {}).get("status") or ""),
                    "incoming_status": values["status"],
                    "kept_subscription_id": (existing or {}).get(
                        "provider_subscription_id"
                    ),
                    "incoming_subscription_id": values["provider_subscription_id"],
                    "kept_source": str((existing or {}).get("source") or ""),
                    "incoming_source": values["source"],
                },
                conn=conn,
            )
            return _normalize_membership_row(existing) or {}

    async def _execute(active_conn: Any) -> MembershipRow:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                INSERT INTO app.memberships (
                    membership_id,
                    user_id,
                    status,
                    effective_at,
                    expires_at,
                    canceled_at,
                    ended_at,
                    source,
                    provider,
                    provider_customer_id,
                    provider_subscription_id,
                    created_at,
                    updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(), now())
                ON CONFLICT (user_id) DO UPDATE
                SET status = EXCLUDED.status,
                    effective_at = EXCLUDED.effective_at,
                    expires_at = EXCLUDED.expires_at,
                    canceled_at = EXCLUDED.canceled_at,
                    ended_at = EXCLUDED.ended_at,
                    source = EXCLUDED.source,
                    provider = EXCLUDED.provider,
                    provider_customer_id = EXCLUDED.provider_customer_id,
                    provider_subscription_id = EXCLUDED.provider_subscription_id,
                    updated_at = now()
                RETURNING {", ".join(_MEMBERSHIP_COLUMNS)}
                """,
                (
                    values["membership_id"],
                    values["user_id"],
                    values["status"],
                    values["effective_at"],
                    values["expires_at"],
                    values["canceled_at"],
                    values["ended_at"],
                    values["source"],
                    values["provider"],
                    values["provider_customer_id"],
                    values["provider_subscription_id"],
                ),
            )
            row = await cur.fetchone()
        return _normalize_membership_row(row) or {}

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        membership = await _execute(conn)
        await conn.commit()
        return membership


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _isoformat(value: Any) -> str | None:
    parsed = _as_datetime(value)
    return parsed.isoformat() if parsed else None


def _membership_downgrade_reason(
    existing: Mapping[str, Any] | None,
    values: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> str | None:
    if not existing:
        return None
    current_expires = _as_datetime(existing.get("expires_at"))
    if current_expires is None:
        return None
    moment = now or datetime.now(timezone.utc)
    if current_expires <= moment:
        return None

    incoming_expires = _as_datetime(values.get("expires_at"))
    if incoming_expires is None:
        return "expiry_removed"
    if incoming_expires < current_expires:
        incoming_sub = values.get("provider_subscription_id")
        current_sub = existing.get("provider_subscription_id")
        if incoming_sub and current_sub and incoming_sub != current_sub:
            return "shorter_expiry_other_subscription"
        return "shorter_expiry"

    current_active = is_membership_active(
        str(existing.get("status") or ""), current_expires, now=moment
    )
    incoming_active = is_membership_active(
        str(values.get("status") or ""), incoming_expires, now=moment
    )
    if current_active and not incoming_active:
        return "status_leaves_active_set"
    return None


def _resolve_explicit(explicit: Any, fallback: Any) -> Any:
    if explicit is _UNSET:
        return fallback
    return explicit


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_membership_row(row: Mapping[str, Any] | None) -> MembershipRow | None:
    if row is None:
        return None
    result=dict(row)
    if result.get('education_credit_recorded') is False:
        result.pop('education_credit_recorded')
    return result


__all__ = [
    "get_membership",
    "get_membership_for_update",
    "list_current_member_user_ids",
    "upsert_membership_record",
]
