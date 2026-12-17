from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping


def _normalize_datetime(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def membership_expires_at(
    membership: Mapping[str, Any] | None,
) -> datetime | str | None:
    if not membership:
        return None
    return membership.get("expires_at")


_EXPIRY_BOUND_ACTIVE_STATUSES = frozenset({"canceled", "past_due"})


def is_membership_active(
    status: str,
    expires_at: datetime | str | None = None,
    *,
    now: datetime | None = None,
) -> bool:
    normalized_status = str(status or "").strip().lower()
    if (
        normalized_status != "active"
        and normalized_status not in _EXPIRY_BOUND_ACTIVE_STATUSES
    ):
        return False

    if expires_at is None:
        return normalized_status == "active"

    normalized_expiry = _normalize_datetime(expires_at)
    if normalized_expiry is None:
        return False

    current_time = _normalize_datetime(now) or datetime.now(timezone.utc)
    return normalized_expiry > current_time


def is_membership_row_active(
    membership: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
) -> bool:
    if not membership:
        return False
    return is_membership_active(
        str(membership.get("status") or ""),
        membership_expires_at(membership),
        now=now,
    )


def membership_access_sql(alias: str, *, now_sql: str = "now()") -> str:
    if not alias.isidentifier():
        raise ValueError('membership_access_sql requires a table alias')
    return (
        f"(({alias}.status = 'active'"
        f" and ({alias}.expires_at is null or {alias}.expires_at > {now_sql}))"
        f" or ({alias}.status in ('canceled', 'past_due')"
        f" and {alias}.expires_at > {now_sql}))"
    )


def is_unsettled_past_due_subscription(
    membership: Mapping[str, Any] | None,
) -> bool:
    if not membership:
        return False
    status = str(membership.get("status") or "").strip().lower()
    source = str(membership.get("source") or "").strip().lower()
    provider = str(membership.get("provider") or "").strip().lower()
    subscription_id = str(membership.get("provider_subscription_id") or "").strip()
    return (
        status == "past_due"
        and source == "purchase"
        and provider in {"", "stripe"}
        and subscription_id.startswith("sub_")
    )
