from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


async def insert_backfilled_checkout_attempt(
    *,
    conn: Any,
    attempt_id: str | UUID,
    user_id: str | UUID,
    email: str,
    order_id: str | UUID,
    product_key: str,
    interval: str,
    runtime_channel: str,
    stripe_customer_id: str,
    stripe_checkout_id: str,
    provider_idempotency_key_hash: str,
    expires_at: Any,
    provider_created_at: Any,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            INSERT INTO app.checkout_attempts (
                id,
                user_id,
                email,
                order_id,
                product_key,
                interval,
                runtime_channel,
                provider,
                stripe_customer_id,
                stripe_checkout_id,
                provider_idempotency_key_hash,
                state,
                recovery_action,
                expires_at,
                provider_created_at,
                metadata
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                'stripe',
                %s,
                %s,
                %s,
                'open'::app.checkout_attempt_state,
                'resume_checkout'::app.checkout_recovery_action,
                %s,
                %s,
                %s
            )
            ON CONFLICT DO NOTHING
            RETURNING id::text,
                      user_id::text,
                      email,
                      order_id::text,
                      product_key,
                      interval,
                      runtime_channel,
                      provider,
                      stripe_customer_id,
                      stripe_checkout_id,
                      state::text,
                      recovery_action::text,
                      expires_at,
                      provider_created_at,
                      created_at,
                      updated_at
            """,
            (
                attempt_id,
                user_id,
                email,
                order_id,
                product_key,
                interval,
                runtime_channel,
                stripe_customer_id,
                stripe_checkout_id,
                provider_idempotency_key_hash,
                expires_at,
                provider_created_at,
                Jsonb(metadata),
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def mark_backfilled_attempt_operator_review(
    *,
    conn: Any,
    attempt_id: str | UUID,
    reason: str,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            UPDATE app.checkout_attempts
               SET state = 'operator_review'::app.checkout_attempt_state,
                   recovery_action = 'contact_support'::app.checkout_recovery_action,
                   operator_review_reason = %s,
                   metadata = metadata || %s,
                   updated_at = now()
             WHERE id = %s
             RETURNING id::text,
                       user_id::text,
                       email,
                       order_id::text,
                       state::text,
                       recovery_action::text,
                       operator_review_reason
            """,
            (reason, Jsonb(metadata), attempt_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def insert_phase5c_resolved_checkout_attempt(
    *,
    conn: Any,
    attempt_id: str | UUID,
    user_id: str | UUID,
    email: str,
    order_id: str | UUID,
    product_key: str,
    interval: str,
    runtime_channel: str,
    stripe_customer_id: str,
    stripe_checkout_id: str,
    provider_idempotency_key_hash: str,
    state: str,
    recovery_action: str,
    expires_at: Any,
    provider_created_at: Any,
    superseded_by_attempt_id: str | UUID | None,
    operator_review_reason: str | None,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            INSERT INTO app.checkout_attempts (
                id,
                user_id,
                email,
                order_id,
                product_key,
                interval,
                runtime_channel,
                provider,
                stripe_customer_id,
                stripe_checkout_id,
                provider_idempotency_key_hash,
                state,
                recovery_action,
                expires_at,
                provider_created_at,
                superseded_by_attempt_id,
                operator_review_reason,
                metadata
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                'stripe',
                %s,
                %s,
                %s,
                %s::app.checkout_attempt_state,
                %s::app.checkout_recovery_action,
                %s,
                %s,
                %s,
                %s,
                %s
            )
            ON CONFLICT DO NOTHING
            RETURNING id::text,
                      user_id::text,
                      email,
                      order_id::text,
                      product_key,
                      interval,
                      runtime_channel,
                      provider,
                      stripe_customer_id,
                      stripe_checkout_id,
                      state::text,
                      recovery_action::text,
                      expires_at,
                      provider_created_at,
                      superseded_by_attempt_id::text,
                      operator_review_reason,
                      created_at,
                      updated_at
            """,
            (
                attempt_id,
                user_id,
                email,
                order_id,
                product_key,
                interval,
                runtime_channel,
                stripe_customer_id,
                stripe_checkout_id,
                provider_idempotency_key_hash,
                state,
                recovery_action,
                expires_at,
                provider_created_at,
                superseded_by_attempt_id,
                operator_review_reason,
                Jsonb(metadata),
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_checkout_attempt_by_order_id(
    *,
    conn: Any,
    order_id: str | UUID,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            SELECT id::text,
                   user_id::text,
                   email,
                   order_id::text,
                   product_key,
                   interval,
                   runtime_channel,
                   provider,
                   stripe_customer_id,
                   stripe_checkout_id,
                   state::text,
                   recovery_action::text,
                   expires_at,
                   provider_created_at,
                   superseded_by_attempt_id::text,
                   operator_review_reason,
                   created_at,
                   updated_at
              FROM app.checkout_attempts
             WHERE order_id = %s
             LIMIT 1
            """,
            (order_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def bind_existing_phase5d_expired_checkout_attempt(
    *,
    conn: Any,
    user_id: str | UUID,
    order_id: str | UUID,
    product_key: str,
    interval: str,
    runtime_channel: str,
    stripe_customer_id: str,
    stripe_checkout_id: str,
    expires_at: Any,
    provider_created_at: Any,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            UPDATE app.checkout_attempts
               SET product_key = %s,
                   interval = %s,
                   runtime_channel = %s,
                   stripe_customer_id = %s,
                   stripe_checkout_id = %s,
                   recovery_action = 'restart_checkout'::app.checkout_recovery_action,
                   expires_at = %s,
                   provider_created_at = %s,
                   metadata = metadata || %s,
                   updated_at = now()
             WHERE user_id = %s
               AND order_id = %s
               AND state = 'expired'::app.checkout_attempt_state
             RETURNING id::text,
                       user_id::text,
                       email,
                       order_id::text,
                       product_key,
                       interval,
                       runtime_channel,
                       provider,
                       stripe_customer_id,
                       stripe_checkout_id,
                       state::text,
                       recovery_action::text,
                       expires_at,
                       provider_created_at,
                       superseded_by_attempt_id::text,
                       operator_review_reason,
                       created_at,
                       updated_at
            """,
            (
                product_key,
                interval,
                runtime_channel,
                stripe_customer_id,
                stripe_checkout_id,
                expires_at,
                provider_created_at,
                Jsonb(metadata),
                user_id,
                order_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None
