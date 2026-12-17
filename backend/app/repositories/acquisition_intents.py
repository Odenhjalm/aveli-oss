from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping
from uuid import UUID

from psycopg.rows import dict_row

from ..db import get_conn, pool


_ACQUISITION_INTENT_SELECT = """
    SELECT id,
           offer_id,
           campaign_id,
           package_id,
           referrer_user_id,
           anonymous_token_hash,
           user_id,
           originating_path,
           destination_path,
           checkout_attempt_id,
           order_id,
           status,
           expires_at,
           created_at,
           updated_at
      FROM app.acquisition_intents
"""


def _row_dict(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return dict(row) if row else None


async def create_intent(
    *,
    intent_id: str | UUID,
    offer_id: str | UUID | None,
    campaign_id: str | None,
    package_id: str | UUID | None,
    referrer_user_id: str | UUID | None,
    anonymous_token_hash: str,
    user_id: str | UUID | None,
    originating_path: str,
    destination_path: str,
    status: str,
    expires_at: datetime,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                INSERT INTO app.acquisition_intents (
                    id,
                    offer_id,
                    campaign_id,
                    package_id,
                    referrer_user_id,
                    anonymous_token_hash,
                    user_id,
                    originating_path,
                    destination_path,
                    status,
                    expires_at
                )
                VALUES (
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s
                )
                RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (
                    intent_id,
                    offer_id,
                    campaign_id,
                    package_id,
                    referrer_user_id,
                    anonymous_token_hash,
                    user_id,
                    originating_path,
                    destination_path,
                    status,
                    expires_at,
                ),
            )
            row = await cur.fetchone()
        await conn.commit()
    if row is None:
        raise RuntimeError("acquisition intent insert returned no row")
    return dict(row)


async def get_intent(intent_id: str | UUID) -> dict[str, Any] | None:
    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ACQUISITION_INTENT_SELECT}
             WHERE id = %s
             LIMIT 1
            """,
            (intent_id,),
        )
        return _row_dict(await cur.fetchone())


async def bind_intent_to_user(
    *,
    intent_id: str | UUID,
    user_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.acquisition_intents
                   SET user_id = %s,
                       status = CASE
                           WHEN status = 'created'::app.acquisition_intent_status
                           THEN 'bound_to_user'::app.acquisition_intent_status
                           ELSE status
                       END,
                       updated_at = now()
                 WHERE id = %s
                   AND (user_id IS NULL OR user_id = %s)
                   AND expires_at > now()
                   AND status IN (
                       'created'::app.acquisition_intent_status,
                       'bound_to_user'::app.acquisition_intent_status,
                       'checkout_started'::app.acquisition_intent_status,
                       'membership_active'::app.acquisition_intent_status
                   )
                 RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (user_id, intent_id, user_id),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _row_dict(row)


async def bind_education_checkout(conn,*,intent_id,user_id,special_offer_id,order_id,attempt_id):
    async with conn.cursor() as cur:
        await cur.execute("""UPDATE app.acquisition_intents SET order_id=%s,checkout_attempt_id=%s,
            status='checkout_started',updated_at=now() WHERE id=%s AND user_id=%s AND offer_id=%s
            AND expires_at>clock_timestamp() AND status IN ('bound_to_user','checkout_started')
            AND (order_id IS NULL OR order_id=%s OR EXISTS(
                SELECT 1 FROM app.orders old WHERE old.id=app.acquisition_intents.order_id
                AND old.user_id=%s AND old.status IN ('canceled','refunded')))""",
            (order_id,attempt_id,intent_id,user_id,special_offer_id,order_id,user_id))
        if cur.rowcount!=1:raise ValueError('Acquisition intent cannot bind this education order')


async def mark_checkout_started(
    *,
    intent_id: str | UUID,
    user_id: str | UUID,
    checkout_attempt_id: str | UUID | None,
    order_id: str | UUID | None,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.acquisition_intents
                   SET checkout_attempt_id = COALESCE(%s, checkout_attempt_id),
                       order_id = COALESCE(%s, order_id),
                       status = 'checkout_started'::app.acquisition_intent_status,
                       updated_at = now()
                 WHERE id = %s
                   AND user_id = %s
                   AND expires_at > now()
                   AND status IN (
                       'created'::app.acquisition_intent_status,
                       'bound_to_user'::app.acquisition_intent_status,
                       'checkout_started'::app.acquisition_intent_status
                   )
                 RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (checkout_attempt_id, order_id, intent_id, user_id),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _row_dict(row)


async def mark_membership_active_by_order(
    *,
    order_id: str | UUID,
    user_id: str | UUID,
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.acquisition_intents
                   SET status = 'membership_active'::app.acquisition_intent_status,
                       updated_at = now()
                 WHERE order_id = %s
                   AND user_id = %s
                   AND expires_at > now()
                   AND status IN (
                       'bound_to_user'::app.acquisition_intent_status,
                       'checkout_started'::app.acquisition_intent_status,
                       'membership_active'::app.acquisition_intent_status
                   )
                 RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (order_id, user_id),
            )
            rows = await cur.fetchall()
        await conn.commit()
    return [dict(row) for row in rows or []]


async def mark_expired(intent_id: str | UUID) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.acquisition_intents
                   SET status = 'expired'::app.acquisition_intent_status,
                       updated_at = now()
                 WHERE id = %s
                   AND status NOT IN (
                       'resolved'::app.acquisition_intent_status,
                       'invalid'::app.acquisition_intent_status
                   )
                 RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (intent_id,),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _row_dict(row)


async def get_latest_resolvable_for_user(
    user_id: str | UUID,
) -> dict[str, Any] | None:
    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ACQUISITION_INTENT_SELECT}
             WHERE user_id = %s
               AND expires_at > now()
               AND status IN (
                   'bound_to_user'::app.acquisition_intent_status,
                   'checkout_started'::app.acquisition_intent_status,
                   'membership_active'::app.acquisition_intent_status,
                   'onboarding_completed'::app.acquisition_intent_status
               )
             ORDER BY updated_at DESC, created_at DESC, id DESC
             LIMIT 1
            """,
            (user_id,),
        )
        return _row_dict(await cur.fetchone())


async def mark_resolved(
    *,
    intent_id: str | UUID,
    user_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.acquisition_intents
                   SET status = 'resolved'::app.acquisition_intent_status,
                       updated_at = now()
                 WHERE id = %s
                   AND user_id = %s
                   AND expires_at > now()
                   AND status IN (
                       'bound_to_user'::app.acquisition_intent_status,
                       'checkout_started'::app.acquisition_intent_status,
                       'membership_active'::app.acquisition_intent_status,
                       'onboarding_completed'::app.acquisition_intent_status
                   )
                 RETURNING {_ACQUISITION_INTENT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (intent_id, user_id),
            )
            row = await cur.fetchone()
        await conn.commit()
    return _row_dict(row)
