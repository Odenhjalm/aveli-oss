from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row

from ..db import get_conn, pool

ShareLinkRow = dict[str, Any]


async def create_share_link(
    *,
    link_id: str | UUID,
    token_hash: str,
    teacher_id: str | UUID,
    special_offer_id: str | UUID,
    campaign_id: str,
    expires_at: datetime,
) -> ShareLinkRow:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.special_offer_share_links (
                  id,
                  token_hash,
                  teacher_id,
                  special_offer_id,
                  campaign_id,
                  active,
                  expires_at,
                  created_at
                )
                VALUES (%s, %s, %s, %s, %s, true, %s, now())
                RETURNING
                  id,
                  token_hash,
                  teacher_id,
                  special_offer_id,
                  campaign_id,
                  active,
                  expires_at,
                  created_at,
                  revoked_at
                """,
                (
                    str(link_id),
                    token_hash,
                    str(teacher_id),
                    str(special_offer_id),
                    campaign_id,
                    expires_at,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("special offer share link insert returned no row")
    return dict(row)


async def get_share_link_by_token_hash(token_hash: str) -> ShareLinkRow | None:
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT
              id,
              token_hash,
              teacher_id,
              special_offer_id,
              campaign_id,
              active,
              expires_at,
              created_at,
              revoked_at
            FROM app.special_offer_share_links
            WHERE token_hash = %s
            LIMIT 1
            """,
            (token_hash,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


__all__ = [
    "ShareLinkRow",
    "create_share_link",
    "get_share_link_by_token_hash",
]
