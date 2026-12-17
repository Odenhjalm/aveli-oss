from __future__ import annotations

from collections.abc import Iterable

from ..db import pool


class NyfikenUnsubscribeRepository:

    async def create_link(
        self, *, token_digest: str, address_digest: str, purpose: str
    ) -> None:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    insert into app.nyfiken_winback_unsubscribe_links
                        (token_digest, address_digest, purpose)
                    values (%s, %s, %s)
                    """,
                    (token_digest, address_digest, purpose),
                )

    async def record_opt_out(self, *, token_digest: str, purpose: str) -> bool:
        async with pool.connection() as conn:
            async with conn.transaction():
                link = await (
                    await conn.execute(
                        """
                        select address_digest
                          from app.nyfiken_winback_unsubscribe_links
                         where token_digest = %s and purpose = %s
                        """,
                        (token_digest, purpose),
                    )
                ).fetchone()
                if link is None:
                    return False
                await conn.execute(
                    """
                    insert into app.nyfiken_winback_suppressions
                        (address_digest, purpose, source_token_digest)
                    values (%s, %s, %s)
                    on conflict (address_digest, purpose) do nothing
                    """,
                    (link[0], purpose, token_digest),
                )
            return True

    async def find_suppressed(
        self, *, address_digests: Iterable[str], purpose: str
    ) -> frozenset[str]:
        digests = sorted(set(address_digests))
        if not digests:
            return frozenset()
        async with pool.connection() as conn:
            rows = await (
                await conn.execute(
                    """
                    select address_digest
                      from app.nyfiken_winback_suppressions
                     where purpose = %s and address_digest = any(%s::text[])
                    union all
                    select address_digest from app.email_opt_outs
                     where address_digest = any(%s::text[])
                    """,
                    (purpose, digests, digests),
                )
            ).fetchall()
        return frozenset(str(row[0]) for row in rows)
