
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Final

from ..db import get_conn

CHOICE_GRANTED: Final = "granted"
CHOICE_DECLINED: Final = "declined"
_CHOICES: Final = frozenset({CHOICE_GRANTED, CHOICE_DECLINED})


async def record_decision(
    *,
    user_id: str,
    choice: str,
    consent_version: int,
    decided_at: datetime | None = None,
    deduplicate: bool = False,
) -> bool:
    subject = (user_id or "").strip()
    if not subject or choice not in _CHOICES:
        return False
    if not isinstance(consent_version, int) or consent_version < 1:
        return False

    # Cap client timestamps at the current time to account for clock skew.
    now = datetime.now(timezone.utc)
    when = decided_at or now
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    future_clock = when > now
    if future_clock:
        when = now

    async with get_conn() as cur:
        # Serialize writers without changing the append-only schema. Dated
        # client retries preserve the original choice/time and must neither
        # duplicate a row nor restore an older grant over a newer refusal.
        await cur.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            ("marketing_consent:" + subject,),
        )
        if deduplicate:
            await cur.execute(
                """
                SELECT choice, consent_version, decided_at
                  FROM app.marketing_consent_decisions
                 WHERE user_id = %s::uuid
                 ORDER BY decided_at DESC, id DESC LIMIT 1
                """,
                (subject,),
            )
            latest = await cur.fetchone()
            if latest and (
                (latest["decided_at"] > when and choice == CHOICE_GRANTED)
                or (
                    latest["choice"] == choice
                    and latest["consent_version"] == consent_version
                    and (latest["decided_at"] >= when or future_clock)
                )
            ):
                return True
            if latest and when < latest["decided_at"] and choice == CHOICE_DECLINED:
                # A slow client clock cannot silently discard a withdrawal.
                # Conservatively record receipt now; only grants may be stale.
                when = max(now, latest["decided_at"])
        await cur.execute(
            """
            INSERT INTO app.marketing_consent_decisions
                (user_id, choice, consent_version, decided_at)
            VALUES (%s::uuid, %s, %s, %s)
            """,
            (subject, choice, consent_version, when),
        )
        return cur.rowcount == 1


async def latest_decision(*, user_id: str) -> dict[str, Any] | None:
    subject = (user_id or "").strip()
    if not subject:
        return None
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT choice, consent_version, decided_at
              FROM app.marketing_consent_decisions
             WHERE user_id = %s::uuid
             ORDER BY decided_at DESC, id DESC
             LIMIT 1
            """,
            (subject,),
        )
        return await cur.fetchone()


_UTC_DAY = "(decided_at at time zone 'UTC')::date"

# Keep the queries separate so tests can control the database clock at day boundaries.
GRANT_RATE_SQL: Final = f"""
    WITH forsta AS (
      SELECT DISTINCT ON (user_id)
             user_id, choice, decided_at
        FROM app.marketing_consent_decisions
       WHERE decided_at >= %s
       ORDER BY user_id, decided_at ASC, id ASC
    )
    SELECT {_UTC_DAY} AS dag,
           count(*) AS beslut,
           count(*) FILTER (WHERE choice = 'granted') AS ja,
           round(
             100.0 * count(*) FILTER (WHERE choice = 'granted')
             / nullif(count(*), 0), 1
           ) AS andel_ja
      FROM forsta
     GROUP BY 1
     ORDER BY 1
"""

DAILY_DECISION_COUNTS_SQL: Final = f"""
    SELECT {_UTC_DAY} AS day,
           count(*) AS decisions,
           count(*) FILTER (WHERE choice = 'granted') AS granted,
           count(*) FILTER (WHERE choice = 'declined') AS declined,
           count(DISTINCT user_id) AS subjects
      FROM app.marketing_consent_decisions
     WHERE decided_at >= %s
     GROUP BY 1
     ORDER BY 1
"""


async def grant_rate(*, since: datetime) -> list[dict[str, Any]]:
    async with get_conn() as cur:
        await cur.execute(GRANT_RATE_SQL, (since,))
        return list(await cur.fetchall())


async def daily_decision_counts(*, since: datetime) -> list[dict[str, Any]]:
    async with get_conn() as cur:
        await cur.execute(DAILY_DECISION_COUNTS_SQL, (since,))
        return list(await cur.fetchall())
