"""Explicit tier intent in the register established by slot 0163."""

from typing import Any

from psycopg.rows import dict_row

from ..db import get_conn


async def read_election(user_id: str, *, conn: Any | None = None) -> str | None:
    async def read(cur: Any) -> str | None:
        await cur.execute(
            "SELECT elected_tier::text FROM app.membership_tier_elections WHERE user_id = %s",
            (user_id,),
        )
        row = await cur.fetchone()
        return row["elected_tier"] if row else None

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:
            return await read(cur)
    async with get_conn() as cur:
        return await read(cur)


async def record_election(user_id: str, elected_tier: str, *, conn) -> None:
    await conn.execute(
        """INSERT INTO app.membership_tier_elections (user_id, elected_tier)
           VALUES (%s, %s)
           ON CONFLICT (user_id) DO UPDATE
           SET elected_tier = EXCLUDED.elected_tier,
               elected_at = now(), updated_at = now()""",
        (user_id, elected_tier),
    )
