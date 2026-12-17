
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Mapping

from ..config import settings
from ..repositories import memberships
from ..utils.membership_status import is_membership_row_active

logger = logging.getLogger(__name__)


class MembershipTierReadError(RuntimeError):

    def __init__(self, row_tier: str) -> None:
        super().__init__("membership tier contribution unavailable")
        self.row_tier = row_tier


async def _pro_contribution(subject_id: str, *, conn: Any | None = None) -> bool:
    from ..repositories import pro as pro_repo

    async def read(active_conn: Any) -> bool:
        if await pro_repo.stored_status(active_conn, subject_id) != "active":
            return False
        return bool(await pro_repo.active_credentials(active_conn, subject_id))

    if conn is not None:
        return await read(conn)
    from ..db import pool

    async with pool.connection() as active_conn:
        return await read(active_conn)


async def _tier_facts(subject_id: str, *, conn: Any | None = None) -> tuple[str | None, bool | None]:

    async def read(active_conn: Any) -> tuple[str | None, bool | None]:
        membership = await memberships.get_membership(subject_id, conn=active_conn)
        row_tier = membership_tier_from_row(membership)
        if row_tier is None:
            return None, False
        try:
            return row_tier, await _pro_contribution(subject_id, conn=active_conn)
        except Exception as exc:
            logger.warning("membership tier contribution unreadable class=%s", type(exc).__name__)
            return row_tier, None

    if conn is not None:
        return await read(conn)
    from ..db import pool

    async with pool.connection() as active_conn:
        async with active_conn.transaction():
            await active_conn.execute("set transaction isolation level repeatable read")
            return await read(active_conn)


async def read_current_membership_tier(subject_id: str) -> str | None:
    row_tier, contribution = await _tier_facts(subject_id)
    if row_tier is None:
        return None
    if contribution is None:
        if row_tier == "paid":
            return "paid"
        raise MembershipTierReadError(row_tier)
    return "pro" if contribution else row_tier


async def read_membership_tier_typed(subject_id: str, *, conn: Any | None = None) -> str | None:
    row_tier, contribution = await _tier_facts(subject_id, conn=conn)
    if row_tier is None:
        return None
    if contribution is None:
        return "unavailable"
    if contribution:
        return "pro"
    return "free_member" if row_tier == "free" else "member"


def membership_tier_from_row(membership: Mapping[str, Any] | None) -> str | None:
    """Derive the held tier from settled membership authority, as in GM-2."""
    if membership and membership.get('education_credit_recorded') and not is_membership_row_active(membership):
        return 'free'
    if membership is None or not is_membership_row_active(membership):
        return None
    return "free" if membership.get("source") == "free" else "paid"


def free_learner_app_entry_access_enabled() -> bool:
    """Check whether this run enables the free_learner policy."""

    return settings.free_learner_app_entry_access_enabled


def app_entry_membership_active(
    membership: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Check app access against the stored membership or the free learner policy."""

    if is_membership_row_active(membership, now=now):
        return True
    if membership and membership.get('education_credit_recorded'):
        return True  # Retained purchased courses remain reachable on the base tier.
    return free_learner_app_entry_access_enabled()


__all__ = [
    "app_entry_membership_active",
    "free_learner_app_entry_access_enabled",
]
