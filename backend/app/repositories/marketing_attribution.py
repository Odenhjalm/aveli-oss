"""First-party A5 linkage; no click cookies, IP, email or URLs enter this book."""
from __future__ import annotations

from datetime import datetime
import hashlib

from ..db import get_conn


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def record_visit(payload) -> bool:
    async with get_conn() as cur:
        await cur.execute(
            """INSERT INTO app.marketing_attribution
                (token_hash, campaign_id, adset_id, ad_id, consent_version)
               VALUES (%s, %s, %s, %s, 3)
               ON CONFLICT (token_hash) DO NOTHING RETURNING token_hash""",
            (digest(payload.token), payload.campaign_id, payload.adset_id, payload.ad_id),
        )
        if await cur.fetchone():
            return True
        await cur.execute(
            """SELECT token_hash FROM app.marketing_attribution
               WHERE token_hash = %s AND NOT revoked AND expires_at > now()
                 AND campaign_id = %s AND adset_id = %s AND ad_id = %s""",
            (digest(payload.token), payload.campaign_id, payload.adset_id, payload.ad_id),
        )
        return await cur.fetchone() is not None


async def bind_registration(*, user_id: str, token: str) -> bool:
    async with get_conn() as cur:
        # Same account lock as deletion; serializes two claims and revocation.
        await cur.execute(
            """SELECT created_at FROM app.auth_subjects WHERE user_id = %s::uuid
               AND deletion_state = 'active' AND created_at >= now() - interval '48 hours'
               FOR UPDATE""", (user_id,),
        )
        subject = await cur.fetchone()
        if not subject:
            return False
        await cur.execute(
            """SELECT choice FROM app.marketing_consent_decisions
               WHERE user_id = %s::uuid ORDER BY decided_at DESC, id DESC LIMIT 1""",
            (user_id,),
        )
        decision = await cur.fetchone()
        if decision and decision["choice"] == "declined":
            return False
        await cur.execute(
            """SELECT token_hash FROM app.marketing_attribution
               WHERE user_id = %s::uuid""", (user_id,),
        )
        existing = await cur.fetchone()
        if existing:
            return existing["token_hash"] == digest(token)
        await cur.execute(
            """UPDATE app.marketing_attribution
               SET user_id = %s::uuid, registered_at = %s
               WHERE token_hash = %s AND user_id IS NULL AND NOT revoked
                 AND expires_at > now()
                 AND arrived_at <= %s::timestamptz + interval '30 minutes'
                 AND %s <= arrived_at + interval '7 days'
               RETURNING token_hash""",
            (user_id, subject["created_at"], digest(token),
             subject["created_at"], subject["created_at"]),
        )
        return await cur.fetchone() is not None


async def attach_event(*, user_id: str, event_id: str) -> None:
    async with get_conn() as cur:
        await cur.execute(
            """UPDATE app.marketing_attribution SET event_id_sha256 = %s
               WHERE user_id = %s::uuid AND NOT revoked AND expires_at > now()
                 AND event_id_sha256 IS NULL""", (digest(event_id), user_id),
        )


async def record_receipt(*, event_id: str) -> None:
    async with get_conn() as cur:
        await cur.execute(
            """UPDATE app.marketing_attribution SET meta_received_at = now()
               WHERE event_id_sha256 = %s AND NOT revoked AND expires_at > now()
                 AND meta_received_at IS NULL""", (digest(event_id),),
        )


async def revoke(*, token: str | None, user_id: str | None) -> None:
    async with get_conn() as cur:
        if user_id:
            await cur.execute("SELECT user_id FROM app.auth_subjects WHERE user_id = %s::uuid FOR UPDATE", (user_id,))
        if token:
            # A withdrawal may race ahead of the original visit. The tombstone
            # defeats that delayed INSERT; it contains no campaign or account.
            await cur.execute(
                """INSERT INTO app.marketing_attribution
                     (token_hash, consent_version, revoked)
                   VALUES (%s, 3, true) ON CONFLICT (token_hash) DO NOTHING""",
                (digest(token),),
            )
        await cur.execute(
            """UPDATE app.marketing_attribution SET revoked = true,
                   campaign_id = NULL, adset_id = NULL, ad_id = NULL,
                   user_id = NULL, registered_at = NULL, event_id_sha256 = NULL,
                   meta_received_at = NULL
               WHERE token_hash = %s OR user_id = %s::uuid""",
            (digest(token) if token else None, user_id),
        )


async def purge_expired() -> int:
    async with get_conn() as cur:
        await cur.execute("DELETE FROM app.marketing_attribution WHERE expires_at <= now()")
        return cur.rowcount


async def summary(*, since: datetime, until: datetime) -> list[dict]:
    async with get_conn() as cur:
        await cur.execute(
            """SELECT (arrived_at AT TIME ZONE 'UTC')::date::text AS arrival_day,
                 campaign_id, adset_id, ad_id, count(*) AS visits,
                 count(user_id) AS registrations, count(meta_received_at) AS meta_receipts
               FROM app.marketing_attribution
               WHERE NOT revoked AND expires_at > now()
                 AND arrived_at >= %s AND arrived_at < %s
               GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""", (since, until),
        )
        return list(await cur.fetchall())


async def registration_summary(*, since: datetime, until: datetime) -> list[dict]:
    async with get_conn() as cur:
        await cur.execute(
            """SELECT (registered_at AT TIME ZONE 'UTC')::date::text AS registration_day,
                 campaign_id, adset_id, ad_id, count(*) AS registrations,
                 count(meta_received_at) AS meta_receipts
               FROM app.marketing_attribution
               WHERE NOT revoked AND expires_at > now()
                 AND registered_at >= %s AND registered_at < %s
               GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""", (since, until),
        )
        return list(await cur.fetchall())
