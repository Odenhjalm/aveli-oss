from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import errors
from psycopg.rows import dict_row

from ..db import pool


async def read_onboarding_checkout_residue_snapshot(
    user_id: str | UUID,
) -> dict[str, Any]:
    return {
        "auth_user": await _fetch_one(
            """
            SELECT id::text,
                   email,
                   created_at
              FROM auth.users
             WHERE id = %s
             LIMIT 1
            """,
            (user_id,),
        ),
        "auth_subject": await _fetch_one(
            """
            SELECT user_id::text,
                   email,
                   onboarding_state::text,
                   role::text,
                   coalesce(to_jsonb(a) ->> 'deletion_state', 'active')
                     as deletion_state,
                   created_at,
                   updated_at
              FROM app.auth_subjects AS a
             WHERE a.user_id = %s
             LIMIT 1
            """,
            (user_id,),
        ),
        "profile": await _fetch_one(
            """
            SELECT user_id::text,
                   avatar_media_id::text,
                   display_name is not null as display_name_present,
                   bio is not null as bio_present,
                   created_at,
                   updated_at
              FROM app.profiles
             WHERE user_id = %s
             LIMIT 1
            """,
            (user_id,),
        ),
        "memberships": await _fetch_all(
            """
            SELECT membership_id::text,
                   user_id::text,
                   status::text,
                   source::text,
                   effective_at,
                   expires_at,
                   canceled_at,
                   ended_at,
                   provider,
                   provider_customer_id,
                   provider_subscription_id,
                   created_at,
                   updated_at
              FROM app.memberships
             WHERE user_id = %s
             ORDER BY created_at DESC, membership_id DESC
            """,
            (user_id,),
        ),
        "orders": await _fetch_all(
            """
            SELECT id::text,
                   user_id::text,
                   course_id::text,
                   bundle_id::text,
                   order_type::text,
                   amount_cents,
                   currency,
                   status::text,
                   stripe_checkout_id,
                   stripe_payment_intent,
                   stripe_subscription_id,
                   stripe_customer_id,
                   metadata,
                   created_at,
                   updated_at
              FROM app.orders
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
            """,
            (user_id,),
        ),
        "payments": await _fetch_all(
            """
            SELECT p.id::text,
                   p.order_id::text,
                   o.user_id::text as order_user_id,
                   p.provider,
                   p.provider_reference,
                   p.status::text,
                   p.amount_cents,
                   p.currency,
                   p.metadata,
                   p.created_at,
                   p.updated_at
              FROM app.payments p
              JOIN app.orders o ON o.id = p.order_id
             WHERE o.user_id = %s
             ORDER BY p.created_at DESC, p.id DESC
            """,
            (user_id,),
        ),
        "billing_logs": await _fetch_all(
            """
            SELECT id::text,
                   user_id::text,
                   related_order_id::text,
                   step,
                   info,
                   created_at
              FROM app.billing_logs
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
             LIMIT 50
            """,
            (user_id,),
        ),
        "stripe_customers": await _fetch_all(
            """
            SELECT user_id::text,
                   customer_id,
                   created_at,
                   updated_at
              FROM app.stripe_customers
             WHERE user_id = %s
             ORDER BY created_at DESC
            """,
            (user_id,),
        ),
        "checkout_attempts": await _fetch_all(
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
                   last_error_code,
                   last_error_at,
                   operator_review_reason,
                   metadata,
                   created_at,
                   updated_at
              FROM app.checkout_attempts
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
            """,
            (user_id,),
        ),
        "media": await _read_media_summary(user_id),
        "provider_available": True,
        "read_only": True,
    }


async def read_locked_onboarding_checkout_residue_snapshot(
    user_id: str | UUID,
    *,
    conn: Any,
) -> dict[str, Any]:
    return {
        "auth_user": await _fetch_one_with_conn(
            conn,
            """
            SELECT id::text,
                   email,
                   created_at
              FROM auth.users
             WHERE id = %s
             LIMIT 1
            """,
            (user_id,),
        ),
        "auth_subject": await _fetch_one_with_conn(
            conn,
            """
            SELECT user_id::text,
                   email,
                   onboarding_state::text,
                   role::text,
                   coalesce(to_jsonb(a) ->> 'deletion_state', 'active')
                     as deletion_state,
                   created_at,
                   updated_at
              FROM app.auth_subjects AS a
             WHERE a.user_id = %s
             FOR UPDATE
            """,
            (user_id,),
        ),
        "profile": await _fetch_one_with_conn(
            conn,
            """
            SELECT user_id::text,
                   avatar_media_id::text,
                   display_name is not null as display_name_present,
                   bio is not null as bio_present,
                   created_at,
                   updated_at
              FROM app.profiles
             WHERE user_id = %s
             FOR UPDATE
            """,
            (user_id,),
        ),
        "memberships": await _fetch_all_with_conn(
            conn,
            """
            SELECT membership_id::text,
                   user_id::text,
                   status::text,
                   source::text,
                   effective_at,
                   expires_at,
                   canceled_at,
                   ended_at,
                   provider,
                   provider_customer_id,
                   provider_subscription_id,
                   created_at,
                   updated_at
              FROM app.memberships
             WHERE user_id = %s
             ORDER BY created_at DESC, membership_id DESC
             FOR UPDATE
            """,
            (user_id,),
        ),
        "orders": await _fetch_all_with_conn(
            conn,
            """
            SELECT id::text,
                   user_id::text,
                   course_id::text,
                   bundle_id::text,
                   order_type::text,
                   amount_cents,
                   currency,
                   status::text,
                   stripe_checkout_id,
                   stripe_payment_intent,
                   stripe_subscription_id,
                   stripe_customer_id,
                   metadata,
                   created_at,
                   updated_at
              FROM app.orders
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
             FOR UPDATE
            """,
            (user_id,),
        ),
        "payments": await _fetch_all_with_conn(
            conn,
            """
            SELECT p.id::text,
                   p.order_id::text,
                   o.user_id::text as order_user_id,
                   p.provider,
                   p.provider_reference,
                   p.status::text,
                   p.amount_cents,
                   p.currency,
                   p.metadata,
                   p.created_at,
                   p.updated_at
              FROM app.payments p
              JOIN app.orders o ON o.id = p.order_id
             WHERE o.user_id = %s
             ORDER BY p.created_at DESC, p.id DESC
             FOR UPDATE OF p
            """,
            (user_id,),
        ),
        "billing_logs": await _fetch_all_with_conn(
            conn,
            """
            SELECT id::text,
                   user_id::text,
                   related_order_id::text,
                   step,
                   info,
                   created_at
              FROM app.billing_logs
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
             LIMIT 50
            """,
            (user_id,),
        ),
        "stripe_customers": await _fetch_all_with_conn(
            conn,
            """
            SELECT user_id::text,
                   customer_id,
                   created_at,
                   updated_at
              FROM app.stripe_customers
             WHERE user_id = %s
             ORDER BY created_at DESC
             FOR UPDATE
            """,
            (user_id,),
        ),
        "checkout_attempts": await _fetch_all_with_conn(
            conn,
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
                   last_error_code,
                   last_error_at,
                   operator_review_reason,
                   metadata,
                   created_at,
                   updated_at
              FROM app.checkout_attempts
             WHERE user_id = %s
             ORDER BY created_at DESC, id DESC
             FOR UPDATE
            """,
            (user_id,),
        ),
        "media": await _read_media_summary_with_conn(conn, user_id),
        "provider_available": True,
        "locked": True,
    }


async def _read_media_summary(user_id: str | UUID) -> dict[str, Any]:
    profile_media_count = await _fetch_count(
        """
        SELECT count(*)::int AS count
          FROM app.profile_media_placements
         WHERE subject_user_id = %s
        """,
        (user_id,),
    )
    upload_session_count = await _fetch_count(
        """
        SELECT count(*)::int AS count
          FROM app.media_upload_sessions
         WHERE owner_user_id = %s
        """,
        (user_id,),
    )
    course_enrollment_count = await _fetch_count(
        """
        SELECT count(*)::int AS count
          FROM app.course_enrollments
         WHERE user_id = %s
        """,
        (user_id,),
    )
    return {
        "profile_media_placement_count": profile_media_count,
        "media_upload_session_count": upload_session_count,
        "course_enrollment_count": course_enrollment_count,
    }


async def _read_media_summary_with_conn(
    conn: Any,
    user_id: str | UUID,
) -> dict[str, Any]:
    profile_media_count = await _fetch_count_with_conn(
        conn,
        """
        SELECT count(*)::int AS count
          FROM app.profile_media_placements
         WHERE subject_user_id = %s
        """,
        (user_id,),
    )
    upload_session_count = await _fetch_count_with_conn(
        conn,
        """
        SELECT count(*)::int AS count
          FROM app.media_upload_sessions
         WHERE owner_user_id = %s
        """,
        (user_id,),
    )
    course_enrollment_count = await _fetch_count_with_conn(
        conn,
        """
        SELECT count(*)::int AS count
          FROM app.course_enrollments
         WHERE user_id = %s
        """,
        (user_id,),
    )
    return {
        "profile_media_placement_count": profile_media_count,
        "media_upload_session_count": upload_session_count,
        "course_enrollment_count": course_enrollment_count,
    }


async def _fetch_count(query: str, params: tuple[Any, ...]) -> int:
    row = await _fetch_one(query, params)
    if not row:
        return 0
    return int(row.get("count") or 0)


async def _fetch_count_with_conn(
    conn: Any,
    query: str,
    params: tuple[Any, ...],
) -> int:
    row = await _fetch_one_with_conn(conn, query, params)
    if not row:
        return 0
    return int(row.get("count") or 0)


async def _fetch_one(
    query: str,
    params: tuple[Any, ...],
) -> dict[str, Any] | None:
    rows = await _fetch_all(query, params)
    return rows[0] if rows else None


async def _fetch_one_with_conn(
    conn: Any,
    query: str,
    params: tuple[Any, ...],
) -> dict[str, Any] | None:
    rows = await _fetch_all_with_conn(conn, query, params)
    return rows[0] if rows else None


async def _fetch_all(
    query: str,
    params: tuple[Any, ...],
) -> list[dict[str, Any]]:
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.transaction():
                await conn.execute("SET LOCAL TRANSACTION READ ONLY")
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    await cur.execute(query, params)
                    rows = await cur.fetchall()
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return []
    return [dict(row) for row in rows]


async def _fetch_all_with_conn(
    conn: Any,
    query: str,
    params: tuple[Any, ...],
) -> list[dict[str, Any]]:
    try:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return []
    return [dict(row) for row in rows]
