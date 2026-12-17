from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg import errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool

ACTIVE_COMPATIBLE_STATES = (
    "creating",
    "open",
    "settlement_pending",
    "creation_unknown",
    "operator_review",
)
ORDINARY_PRODUCT_KEY = "ordinary_membership"
ORDINARY_RUNTIME_CHANNEL = "ordinary_self_signup"

_ATTEMPT_SELECT = """
    SELECT id,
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
           last_error_code,
           last_error_at,
           operator_review_reason,
           metadata,
           created_at,
           updated_at
      FROM app.checkout_attempts
"""


class CheckoutAttemptConflict(RuntimeError):
    def __init__(self, constraint_name: str | None = None) -> None:
        super().__init__("checkout attempt uniqueness conflict")
        self.constraint_name = constraint_name


def _row_dict(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return dict(row) if row else None


async def _fetch_rows(
    query: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    async def execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            return [dict(row) for row in await cur.fetchall()]

    if conn is not None:
        return await execute(conn)
    async with pool.connection() as owned:
        return await execute(owned)


async def _fetch_one(
    query: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    async def execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            return _row_dict(await cur.fetchone())

    if conn is not None:
        return await execute(conn)
    async with pool.connection() as owned:
        return await execute(owned)


async def get_active_compatible_attempt(
    *,
    user_id: str | UUID,
    product_key: str,
    interval: str,
    runtime_channel: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _fetch_one(
        f"""
            {_ATTEMPT_SELECT}
             WHERE user_id = %s
               AND product_key = %s
               AND interval = %s
               AND runtime_channel = %s
               AND state::text = ANY(%s)
             ORDER BY created_at ASC, id ASC
             LIMIT 1
            """,
        (
            user_id,
            product_key,
            interval,
            runtime_channel,
            list(ACTIVE_COMPATIBLE_STATES),
        ),
        conn=conn,
    )


async def get_latest_compatible_attempt(
    *,
    user_id: str | UUID,
    product_key: str,
    interval: str,
    runtime_channel: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _fetch_one(
        f"""
            {_ATTEMPT_SELECT}
             WHERE user_id = %s
               AND product_key = %s
               AND interval = %s
               AND runtime_channel = %s
             ORDER BY created_at DESC, id DESC
             LIMIT 1
            """,
        (
            user_id,
            product_key,
            interval,
            runtime_channel,
        ),
        conn=conn,
    )


async def get_attempt_by_stripe_checkout_id(
    checkout_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _fetch_one(
        f"""
            {_ATTEMPT_SELECT}
             WHERE provider = 'stripe'
               AND stripe_checkout_id = %s
             LIMIT 1
            """,
        (checkout_id,),
        conn=conn,
    )


async def get_attempt_by_id(
    attempt_id: str | UUID, *, conn: Any | None = None
) -> dict[str, Any] | None:
    return await _fetch_one(
        f"{_ATTEMPT_SELECT} WHERE id = %s", (attempt_id,), conn=conn
    )


async def get_attempt_by_order_id(
    order_id: str | UUID, *, conn: Any | None = None
) -> dict[str, Any] | None:
    return await _fetch_one(
        f"{_ATTEMPT_SELECT} WHERE order_id = %s", (order_id,), conn=conn
    )


def _lock_suffix(*, conn: Any | None, for_update: bool) -> str:
    if for_update and conn is None:
        raise ValueError("row locking requires a caller-owned transaction")
    return " FOR UPDATE" if for_update else ""


async def list_ordinary_purchase_attempts(
    user_id: str | UUID,
    *,
    conn: Any | None = None,
    for_update: bool = False,
) -> list[dict[str, Any]]:
    """Read both intervals, including retained terminal replacement lineage."""
    suffix = _lock_suffix(conn=conn, for_update=for_update)
    return await _fetch_rows(
        f"""{_ATTEMPT_SELECT}
             WHERE user_id = %s AND product_key = %s AND runtime_channel = %s
             ORDER BY id{suffix}""",
        (user_id, ORDINARY_PRODUCT_KEY, ORDINARY_RUNTIME_CHANNEL),
        conn=conn,
    )


def _unrelated_subscription_order(order: Mapping[str, Any]) -> bool:
    metadata = order.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    # These are existing distinct checkout routes, not commercial comparisons.
    return (
        metadata.get("checkout_type")
        in {"membership_reactivation", "special_offer_acquisition"}
        or metadata.get("membership_flow")
        in {"membership_reactivation", "reactivation", "special_offer_acquisition"}
        or any(
            order.get(key) is not None
            for key in ("course_id", "bundle_id", "special_offer_id")
        )
    )


async def get_ordinary_purchase_snapshot(
    user_id: str | UUID,
    *,
    conn: Any | None = None,
    for_update: bool = False,
) -> dict[str, Any]:
    """Read lifecycle evidence; only the service admits commercial compatibility.

    A mutation caller first owns membership_grant_transaction(user_id), then
    locks attempts, orders, payments and the customer mapping in this order.
    A read-only caller gets the same shape without locks or evidence writes.
    """
    suffix = _lock_suffix(conn=conn, for_update=for_update)
    if conn is None:
        async with pool.connection() as owned:
            return await get_ordinary_purchase_snapshot(user_id, conn=owned)

    attempts = await list_ordinary_purchase_attempts(
        user_id, conn=conn, for_update=for_update
    )
    referenced_order_ids = [
        str(row["order_id"]) for row in attempts if row.get("order_id")
    ]
    orders = await _fetch_rows(
        f"""SELECT * FROM app.orders
             WHERE user_id = %s
               AND (id = ANY(%s::uuid[])
                    OR (order_type = 'subscription'::app.order_type
                        AND status = 'pending'::app.order_status))
             ORDER BY id{suffix}""",
        (user_id, referenced_order_ids),
        conn=conn,
    )
    order_ids = [str(row["id"]) for row in orders]
    payments = await _fetch_rows(
        f"""SELECT * FROM app.payments
             WHERE order_id = ANY(%s::uuid[])
             ORDER BY id{suffix}""",
        (order_ids,),
        conn=conn,
    )
    bindings = await _fetch_rows(
        "SELECT order_id FROM app.checkout_attempts WHERE order_id = ANY(%s::uuid[])",
        (order_ids,),
        conn=conn,
    )
    bound_order_ids = {str(row["order_id"]) for row in bindings}
    orphan_orders = [
        row
        for row in orders
        if str(row.get("status")) == "pending"
        and str(row.get("order_type")) == "subscription"
        and str(row["id"]) not in bound_order_ids
        and not _unrelated_subscription_order(row)
    ]
    customer_mapping = await _fetch_one(
        f"""SELECT user_id, customer_id, created_at, updated_at
              FROM app.stripe_customers WHERE user_id = %s{suffix}""",
        (user_id,),
        conn=conn,
    )
    return {
        "attempts": attempts,
        "orders": orders,
        "payments": payments,
        "orphan_orders": orphan_orders,
        "customer_mapping": customer_mapping,
    }


async def find_attempts_by_provider_references(
    *,
    order_id: str | UUID | None = None,
    checkout_id: str | None = None,
    subscription_id: str | None = None,
    payment_intent_id: str | None = None,
    invoice_id: str | None = None,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    """Return all exact-reference candidates, never infer the latest order.

    References are ORed deliberately: contradictory incoming identities must
    remain visible to the service rather than hiding one side of a mismatch.
    """
    clauses: list[str] = []
    params: list[Any] = []
    if order_id is not None:
        clauses.append("a.order_id = %s")
        params.append(order_id)
    if checkout_id:
        clauses.append("(a.stripe_checkout_id = %s OR o.stripe_checkout_id = %s)")
        params.extend((checkout_id, checkout_id))
    if subscription_id:
        clauses.append("o.stripe_subscription_id = %s")
        params.append(subscription_id)
    if payment_intent_id:
        clauses.append(
            "(o.stripe_payment_intent = %s OR EXISTS ("
            "SELECT 1 FROM app.payments p WHERE p.order_id = o.id "
            "AND p.provider = 'stripe' AND p.provider_reference = %s))"
        )
        params.extend((payment_intent_id, payment_intent_id))
    if invoice_id:
        clauses.append(
            "EXISTS (SELECT 1 FROM app.payments p WHERE p.order_id = o.id "
            "AND p.provider = 'stripe' AND (p.metadata->>'provider_invoice_id' = %s "
            "OR (p.raw_payload->>'object' = 'invoice' AND p.raw_payload->>'id' = %s)))"
        )
        params.extend((invoice_id, invoice_id))
    if not clauses:
        return []
    return await _fetch_rows(
        "SELECT a.* FROM app.checkout_attempts a "
        "LEFT JOIN app.orders o ON o.id = a.order_id "
        "WHERE a.provider = 'stripe' AND (" + " OR ".join(clauses) + ") ORDER BY a.id",
        tuple(params),
        conn=conn,
    )


async def create_attempt(
    *,
    attempt_id: str | UUID,
    user_id: str | UUID,
    email: str,
    product_key: str,
    interval: str,
    runtime_channel: str,
    stripe_customer_id: str | None,
    provider_idempotency_key_hash: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    async def execute(active_conn: Any) -> dict[str, Any]:
        try:
            # A savepoint keeps a uniqueness loser from aborting its caller's
            # admission transaction or releasing the caller's advisory lock.
            async with active_conn.transaction():
                return await insert(active_conn)
        except errors.UniqueViolation as exc:
            raise CheckoutAttemptConflict(
                getattr(getattr(exc, "diag", None), "constraint_name", None)
            ) from exc

    async def insert(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"""
                    INSERT INTO app.checkout_attempts (
                        id,
                        user_id,
                        email,
                        product_key,
                        interval,
                        runtime_channel,
                        provider,
                        stripe_customer_id,
                        provider_idempotency_key_hash,
                        state,
                        recovery_action,
                        metadata
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        'stripe',
                        %s,
                        %s,
                        'creating'::app.checkout_attempt_state,
                        'none'::app.checkout_recovery_action,
                        %s
                    )
                    RETURNING {_ATTEMPT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                    """,
                (
                    attempt_id,
                    user_id,
                    email,
                    product_key,
                    interval,
                    runtime_channel,
                    stripe_customer_id,
                    provider_idempotency_key_hash,
                    Jsonb(metadata or {}),
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("checkout attempt insert returned no row")
        return dict(row)

    if conn is not None:
        return await execute(conn)
    async with pool.connection() as owned:
        return await execute(owned)


async def attach_order(
    *,
    attempt_id: str | UUID,
    order_id: str | UUID,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET order_id = %s,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
         RETURNING {select_columns}
        """,
        (order_id, Jsonb(metadata or {}), attempt_id),
        conn=conn,
    )


async def mark_attempt_open(
    *,
    attempt_id: str | UUID,
    stripe_checkout_id: str,
    stripe_customer_id: str,
    expires_at: Any,
    provider_created_at: Any,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
    expected_states: Sequence[str] | None = None,
    expected_request_id: str | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET stripe_checkout_id = %s,
               stripe_customer_id = %s,
               expires_at = %s,
               provider_created_at = %s,
               state = 'open'::app.checkout_attempt_state,
               recovery_action = 'resume_checkout'::app.checkout_recovery_action,
               last_error_code = NULL,
               last_error_at = NULL,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
         RETURNING {select_columns}
        """,
        (
            stripe_checkout_id,
            stripe_customer_id,
            expires_at,
            provider_created_at,
            Jsonb(metadata or {}),
            attempt_id,
        ),
        conn=conn,
        expected_states=expected_states,
        expected_request_id=expected_request_id,
    )


async def mark_attempt_settlement_pending(
    *,
    attempt_id: str | UUID,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET state = CASE
                 WHEN state = 'paid_applied'::app.checkout_attempt_state
                 THEN state
                 ELSE 'settlement_pending'::app.checkout_attempt_state
               END,
               recovery_action = CASE
                 WHEN state = 'paid_applied'::app.checkout_attempt_state
                 THEN recovery_action
                 ELSE 'wait_for_settlement'::app.checkout_recovery_action
               END,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'settlement_pending'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state,
             'paid_applied'::app.checkout_attempt_state
           )
         RETURNING {select_columns}
        """,
        (Jsonb(metadata or {}), attempt_id),
        conn=conn,
    )


async def mark_attempt_paid_applied(
    *,
    attempt_id: str | UUID,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET state = 'paid_applied'::app.checkout_attempt_state,
               recovery_action = 'none'::app.checkout_recovery_action,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'settlement_pending'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state,
             'paid_applied'::app.checkout_attempt_state
           )
         RETURNING {select_columns}
        """,
        (Jsonb(metadata or {}), attempt_id),
        conn=conn,
    )


async def mark_attempt_expired(
    *,
    attempt_id: str | UUID,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET state = 'expired'::app.checkout_attempt_state,
               recovery_action = 'restart_checkout'::app.checkout_recovery_action,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state,
             'expired'::app.checkout_attempt_state
           )
         RETURNING {select_columns}
        """,
        (Jsonb(metadata or {}), attempt_id),
        conn=conn,
    )


SPECIAL_OFFER_RUNTIME_CHANNEL = "special_offer_acquisition"
# Every Special Offer attempt, and only those: the membership lifecycle above
# (GM7) owns the ordinary attempts and is never reached from here.
_SPECIAL_OFFER_ATTEMPT_SCOPE = """
           AND runtime_channel = 'special_offer_acquisition'
           AND product_key LIKE 'special_offer:%%'
"""
# Paid, and still so after a refund: that attempt's session took a payment.
_ORDER_IS_PAID = """EXISTS (
             SELECT 1 FROM app.orders AS o
              WHERE o.id = checkout_attempts.order_id
                AND o.status IN ('paid'::app.order_status,
                                 'refunded'::app.order_status))"""


async def mark_special_offer_attempt_paid_applied(
    *,
    order_id: str | UUID,
    stripe_checkout_id: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """The attempt of a paid Special Offer order is paid, never expired
    (a refunded order was paid too).

    Also from `expired`: a late payment on an attempt closed for its expiry
    settles against its own frozen order, and its attempt follows the order.
    Idempotent: an attempt already `paid_applied` is left as it is (None).
    """
    return await _update_attempt(
        f"""
        UPDATE app.checkout_attempts
           SET state = 'paid_applied'::app.checkout_attempt_state,
               recovery_action = 'none'::app.checkout_recovery_action,
               metadata = metadata || %s,
               updated_at = now()
         WHERE order_id = %s
           AND provider = 'stripe'
           AND (stripe_checkout_id = %s OR stripe_checkout_id IS NULL)
           {_SPECIAL_OFFER_ATTEMPT_SCOPE}
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'settlement_pending'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state,
             'expired'::app.checkout_attempt_state
           )
           AND {_ORDER_IS_PAID}
         RETURNING {{select_columns}}
        """,
        (Jsonb(metadata or {}), order_id, stripe_checkout_id),
        conn=conn,
    )


async def mark_special_offer_attempt_expired(
    *,
    stripe_checkout_id: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Stripe says the session expired. An attempt whose order is paid is
    never expired; one already closed is left as it is (None)."""
    return await _update_attempt(
        f"""
        UPDATE app.checkout_attempts
           SET state = 'expired'::app.checkout_attempt_state,
               recovery_action = 'restart_checkout'::app.checkout_recovery_action,
               metadata = metadata || %s,
               updated_at = now()
         WHERE provider = 'stripe'
           AND stripe_checkout_id = %s
           AND order_id IS NOT NULL
           {_SPECIAL_OFFER_ATTEMPT_SCOPE}
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state
           )
           AND NOT {_ORDER_IS_PAID}
         RETURNING {{select_columns}}
        """,
        (Jsonb(metadata or {}), stripe_checkout_id),
        conn=conn,
    )


async def close_special_offer_attempt(
    *,
    attempt_id: str | UUID,
    expected_state: str,
    expected_stripe_checkout_id: str | None,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        f"""
        UPDATE app.checkout_attempts
           SET state = CASE WHEN order_id IS NULL
                            THEN 'create_failed'::app.checkout_attempt_state
                            ELSE 'expired'::app.checkout_attempt_state END,
               recovery_action = 'restart_checkout'::app.checkout_recovery_action,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
           AND state::text = %s
           AND stripe_checkout_id IS NOT DISTINCT FROM %s
           AND state IN (
             'creating'::app.checkout_attempt_state,
             'open'::app.checkout_attempt_state,
             'creation_unknown'::app.checkout_attempt_state
           )
           {_SPECIAL_OFFER_ATTEMPT_SCOPE}
           AND NOT {_ORDER_IS_PAID}
         RETURNING {{select_columns}}
        """,
        (
            Jsonb(metadata or {}),
            attempt_id,
            expected_state,
            expected_stripe_checkout_id,
        ),
        conn=conn,
    )


async def mark_attempt_create_failed(
    *,
    attempt_id: str | UUID,
    error_code: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
    expected_states: Sequence[str] | None = None,
    expected_request_id: str | None = None,
) -> dict[str, Any] | None:
    return await _mark_attempt_creation_terminal(
        attempt_id=attempt_id,
        state="create_failed",
        recovery_action="restart_checkout",
        error_code=error_code,
        metadata=metadata,
        conn=conn,
        expected_states=expected_states,
        expected_request_id=expected_request_id,
    )


async def mark_attempt_creation_unknown(
    *,
    attempt_id: str | UUID,
    error_code: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
    expected_states: Sequence[str] | None = None,
    expected_request_id: str | None = None,
) -> dict[str, Any] | None:
    return await _mark_attempt_creation_terminal(
        attempt_id=attempt_id,
        state="creation_unknown",
        recovery_action="contact_support",
        error_code=error_code,
        metadata=metadata,
        conn=conn,
        expected_states=expected_states,
        expected_request_id=expected_request_id,
    )


async def mark_attempt_operator_review(
    *,
    attempt_id: str | UUID,
    reason: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET state = CASE
                 WHEN state = 'superseded'::app.checkout_attempt_state THEN state
                 ELSE 'operator_review'::app.checkout_attempt_state
               END,
               recovery_action = 'contact_support'::app.checkout_recovery_action,
               operator_review_reason = %s,
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
         RETURNING {select_columns}
        """,
        (reason, Jsonb(metadata or {}), attempt_id),
        conn=conn,
    )


async def _mark_attempt_creation_terminal(
    *,
    attempt_id: str | UUID,
    state: str,
    recovery_action: str,
    error_code: str,
    metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
    expected_states: Sequence[str] | None = None,
    expected_request_id: str | None = None,
) -> dict[str, Any] | None:
    return await _update_attempt(
        """
        UPDATE app.checkout_attempts
           SET state = %s::app.checkout_attempt_state,
               recovery_action = %s::app.checkout_recovery_action,
               last_error_code = %s,
               last_error_at = now(),
               metadata = metadata || %s,
               updated_at = now()
         WHERE id = %s
         RETURNING {select_columns}
        """,
        (state, recovery_action, error_code, Jsonb(metadata or {}), attempt_id),
        conn=conn,
        expected_states=expected_states,
        expected_request_id=expected_request_id,
    )


async def _update_attempt(
    query_template: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None = None,
    expected_states: Sequence[str] | None = None,
    expected_request_id: str | None = None,
) -> dict[str, Any] | None:
    guards: list[str] = []
    if expected_states is not None:
        guards.append("state::text = ANY(%s)")
        params += (list(expected_states),)
    if expected_request_id is not None:
        guards.append("metadata->>'gm7_request_id' = %s")
        params += (expected_request_id,)
    if guards:
        query_template = query_template.replace(
            "RETURNING {select_columns}",
            "AND " + " AND ".join(guards) + " RETURNING {select_columns}",
        )
    select_columns = _ATTEMPT_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]
    query = query_template.format(select_columns=select_columns)
    return await _fetch_one(query, params, conn=conn)


_IMMUTABLE_CREATION_KEYS = frozenset(
    {"gm7_creation_request", "gm7_creation_confirmation"}
)
_APPENDED_EVIDENCE_KEYS = frozenset(
    {"gm7_provider_observations", "gm7_financial_events"}
)
_IMMUTABLE_REPLACEMENT_FIELDS = frozenset(
    {
        "operation_id",
        "predecessor_attempt_id",
        "predecessor_session_id",
        "requested_terms",
        "successor_attempt_id",
        "proof_observation_id",
    }
)
_ATTEMPT_STATES = frozenset(ACTIVE_COMPATIBLE_STATES) | {
    "paid_applied",
    "expired",
    "canceled",
    "superseded",
    "create_failed",
}
_RECOVERY_ACTIONS = frozenset(
    {
        "none",
        "resume_checkout",
        "restart_checkout",
        "wait_for_settlement",
        "contact_support",
    }
)


def _evidence_items(value: Any) -> list[dict[str, Any]]:
    if (
        not isinstance(value, Mapping)
        or type(value.get("version")) is not int
        or value["version"] != 1
        or not isinstance(value.get("items"), list)
        or not all(isinstance(item, Mapping) for item in value["items"])
    ):
        raise ValueError("GM7 appended evidence requires a version 1 items envelope")
    return [deepcopy(dict(item)) for item in value["items"]]


def _evidence_identity(key: str, item: Mapping[str, Any]) -> tuple[Any, ...] | None:
    if key == "gm7_financial_events" and item.get("event_id"):
        return (item.get("provider"), item["event_id"])
    if key == "gm7_provider_observations" and item.get("observation_id"):
        return (item["observation_id"],)
    return None


def _merge_evidence_metadata(
    previous: Mapping[str, Any], patch: Mapping[str, Any]
) -> dict[str, Any]:
    """Preserve originals and contradictory evidence; never turn JSON into policy."""
    merged = deepcopy(dict(previous))
    conflicts: list[dict[str, Any]] = []
    for key, incoming in patch.items():
        existing = merged.get(key)
        if key in _IMMUTABLE_CREATION_KEYS and key in merged:
            if existing != incoming:
                conflicts.append(
                    {
                        "kind": "immutable_creation_evidence_conflict",
                        "evidence_key": key,
                        "preserved": deepcopy(existing),
                        "incoming": deepcopy(incoming),
                    }
                )
            continue
        if key in _APPENDED_EVIDENCE_KEYS:
            items = _evidence_items(existing) if existing is not None else []
            for item in _evidence_items(incoming):
                if item in items:
                    continue
                identity = _evidence_identity(key, item)
                if identity is not None and any(
                    _evidence_identity(key, old) == identity for old in items
                ):
                    merged["gm7_reconciliation_required"] = True
                items.append(item)
            merged[key] = {"version": 1, "items": items}
            continue
        if key == "gm7_replacement" and existing is not None:
            if not isinstance(existing, Mapping) or not isinstance(incoming, Mapping):
                conflicts.append(
                    {
                        "kind": "replacement_binding_conflict",
                        "preserved": deepcopy(existing),
                        "incoming": deepcopy(incoming),
                    }
                )
                continue
            if any(
                field in existing
                and field in incoming
                and existing[field] != incoming[field]
                for field in _IMMUTABLE_REPLACEMENT_FIELDS
            ):
                conflicts.append(
                    {
                        "kind": "replacement_binding_conflict",
                        "preserved": deepcopy(dict(existing)),
                        "incoming": deepcopy(dict(incoming)),
                    }
                )
                continue
            merged[key] = {**deepcopy(dict(existing)), **deepcopy(dict(incoming))}
            continue
        if key == "gm7_reconciliation_required" and existing is True:
            continue
        merged[key] = deepcopy(incoming)
    if conflicts:
        items = (
            _evidence_items(merged["gm7_provider_observations"])
            if (merged.get("gm7_provider_observations") is not None)
            else []
        )
        for conflict in conflicts:
            if conflict not in items:
                items.append(conflict)
        merged["gm7_provider_observations"] = {"version": 1, "items": items}
        merged["gm7_reconciliation_required"] = True
    return merged


async def _lock_ordinary_attempt(
    attempt_id: str | UUID, *, conn: Any
) -> dict[str, Any] | None:
    if conn is None:
        raise ValueError("GM7 mutations require a caller-owned transaction")
    return await _fetch_one(
        f"""{_ATTEMPT_SELECT}
             WHERE id = %s AND product_key = %s AND runtime_channel = %s
             FOR UPDATE""",
        (attempt_id, ORDINARY_PRODUCT_KEY, ORDINARY_RUNTIME_CHANNEL),
        conn=conn,
    )


async def append_ordinary_attempt_evidence(
    attempt_id: str | UUID,
    metadata_patch: Mapping[str, Any],
    *,
    conn: Any,
) -> dict[str, Any] | None:
    """Append evidence under the caller's user lock without changing lifecycle."""
    attempt = await _lock_ordinary_attempt(attempt_id, conn=conn)
    if attempt is None:
        return None
    metadata = _merge_evidence_metadata(attempt.get("metadata") or {}, metadata_patch)
    return await _update_attempt(
        """UPDATE app.checkout_attempts SET metadata = %s, updated_at = now()
             WHERE id = %s RETURNING {select_columns}""",
        (Jsonb(metadata), attempt_id),
        conn=conn,
    )


async def transition_ordinary_attempt(
    *,
    attempt_id: str | UUID,
    expected_states: Sequence[str],
    state: str,
    recovery_action: str,
    metadata_patch: Mapping[str, Any] | None = None,
    expected_operation_id: str | None = None,
    operator_review_reason: str | None = None,
    superseded_by_attempt_id: str | UUID | None = None,
    conn: Any,
) -> dict[str, Any] | None:
    if state not in _ATTEMPT_STATES or recovery_action not in _RECOVERY_ACTIONS:
        raise ValueError("unknown checkout lifecycle or recovery action")
    if (state == "superseded") != (superseded_by_attempt_id is not None):
        raise ValueError("superseded state and successor identity must agree")
    if superseded_by_attempt_id is not None and str(superseded_by_attempt_id) == str(
        attempt_id
    ):
        raise ValueError("a checkout attempt cannot supersede itself")
    if state == "operator_review" and not str(operator_review_reason or "").strip():
        raise ValueError("operator review requires a reason")

    attempt = await _lock_ordinary_attempt(attempt_id, conn=conn)
    if attempt is None or str(attempt.get("state")) not in expected_states:
        return None
    if str(attempt.get("state")) == "superseded" and state != "superseded":
        return None
    previous = attempt.get("metadata") or {}
    replacement = previous.get("gm7_replacement") or {}
    if expected_operation_id is not None and (
        not isinstance(replacement, Mapping)
        or replacement.get("operation_id") != expected_operation_id
    ):
        return None
    metadata = _merge_evidence_metadata(previous, metadata_patch or {})
    if (
        metadata.get("gm7_reconciliation_required") is True
        and state != "operator_review"
    ):
        await _update_attempt(
            """UPDATE app.checkout_attempts SET metadata = %s, updated_at = now()
                 WHERE id = %s RETURNING {select_columns}""",
            (Jsonb(metadata), attempt_id),
            conn=conn,
        )
        return None
    guards = ""
    params: tuple[Any, ...] = (
        state,
        recovery_action,
        Jsonb(metadata),
        operator_review_reason,
        superseded_by_attempt_id,
        attempt_id,
        list(expected_states),
    )
    if expected_operation_id is not None:
        guards = " AND metadata->'gm7_replacement'->>'operation_id' = %s"
        params += (expected_operation_id,)
    return await _update_attempt(
        """UPDATE app.checkout_attempts
               SET state = %s::app.checkout_attempt_state,
                   recovery_action = %s::app.checkout_recovery_action,
                   metadata = %s, operator_review_reason = %s,
                   superseded_by_attempt_id = %s, updated_at = now()
             WHERE id = %s AND state::text = ANY(%s)"""
        + guards
        + " RETURNING {select_columns}",
        params,
        conn=conn,
    )


async def claim_replacement(
    attempt_id: str | UUID,
    *,
    operation_id: str,
    metadata_patch: Mapping[str, Any],
    conn: Any,
) -> dict[str, Any] | None:
    """Persist the service-admitted neutral claim; no provider action follows here."""
    if not operation_id:
        raise ValueError("replacement claim requires an operation identity")
    replacement = dict(metadata_patch.get("gm7_replacement") or {})
    if replacement.get("operation_id", operation_id) != operation_id:
        raise ValueError("replacement claim operation identity mismatch")
    replacement.update(version=1, operation_id=operation_id)
    attempt = await _lock_ordinary_attempt(attempt_id, conn=conn)
    if attempt is None:
        return None
    previous = (attempt.get("metadata") or {}).get("gm7_replacement")
    if previous is not None and (
        not isinstance(previous, Mapping)
        or previous.get("operation_id") != operation_id
    ):
        await append_ordinary_attempt_evidence(
            attempt_id,
            {**metadata_patch, "gm7_replacement": replacement},
            conn=conn,
        )
        return None
    return await transition_ordinary_attempt(
        attempt_id=attempt_id,
        expected_states=("open", "operator_review"),
        state="operator_review",
        recovery_action="contact_support",
        operator_review_reason="gm7_replacement_provider_proof_required",
        metadata_patch={**metadata_patch, "gm7_replacement": replacement},
        conn=conn,
    )


async def handoff_replacement(
    predecessor_id: str | UUID,
    *,
    successor_params: Mapping[str, Any],
    successor_order_id: str | UUID,
    operation_id: str,
    terminal_state: str,
    proof_observation_id: str,
    conn: Any,
) -> dict[str, dict[str, Any]] | None:
    """Apply a service-validated local handoff under its existing subject lock.

    The service has already validated typed provider evidence, current requested
    terms and payment precedence. This function only requires the immutable
    operation and the recorded proof reference; it cannot authorize provider
    closure or provider creation. The successor order is owned by the caller's
    transaction. A savepoint makes each intermediate state invisible on failure.
    """
    if conn is None:
        raise ValueError("replacement handoff requires a caller-owned transaction")
    if terminal_state not in {"expired", "canceled"}:
        raise ValueError("replacement predecessor requires a legal terminal state")
    if not operation_id or not proof_observation_id:
        raise ValueError("replacement handoff requires operation and proof identities")
    params = dict(successor_params)
    allowed = {
        "attempt_id",
        "user_id",
        "email",
        "product_key",
        "interval",
        "runtime_channel",
        "stripe_customer_id",
        "provider_idempotency_key_hash",
        "metadata",
    }
    if set(params) - allowed or not (allowed - {"metadata"}).issubset(params):
        raise ValueError("replacement successor parameters must match create_attempt")
    if str(params["attempt_id"]) == str(predecessor_id):
        raise ValueError("a checkout attempt cannot replace itself")

    predecessor = await _lock_ordinary_attempt(predecessor_id, conn=conn)
    if predecessor is None:
        return None
    metadata = predecessor.get("metadata") or {}
    binding = metadata.get("gm7_replacement")
    if (
        not isinstance(binding, Mapping)
        or binding.get("version") != 1
        or binding.get("operation_id") != operation_id
        or metadata.get("gm7_reconciliation_required") is True
    ):
        return None
    recorded_observations = metadata.get("gm7_provider_observations")
    if recorded_observations is None:
        return None
    observations = _evidence_items(recorded_observations)
    if not any(
        item.get("observation_id") == proof_observation_id for item in observations
    ):
        return None
    if (
        str(params["user_id"]) != str(predecessor["user_id"])
        or params["email"] != predecessor["email"]
        or params["product_key"] != ORDINARY_PRODUCT_KEY
        or params["runtime_channel"] != ORDINARY_RUNTIME_CHANNEL
        or params["stripe_customer_id"] != predecessor.get("stripe_customer_id")
        or params["provider_idempotency_key_hash"]
        == predecessor["provider_idempotency_key_hash"]
        or str(successor_order_id) == str(predecessor.get("order_id"))
    ):
        raise ValueError(
            "replacement successor must retain subject and use fresh identities"
        )
    if predecessor["state"] == "superseded":
        if (
            str(predecessor.get("superseded_by_attempt_id"))
            != str(params["attempt_id"])
            or binding.get("proof_observation_id") != proof_observation_id
        ):
            return None
        successor = await get_attempt_by_id(params["attempt_id"], conn=conn)
        if successor is None or str(successor.get("order_id")) != str(
            successor_order_id
        ):
            return None
        return {"predecessor": predecessor, "successor": successor}
    if predecessor["state"] != "operator_review" or predecessor.get("order_id") is None:
        return None
    attempts = await list_ordinary_purchase_attempts(params["user_id"], conn=conn)
    if any(
        str(row["id"]) != str(predecessor_id)
        and row["state"] in ACTIVE_COMPATIBLE_STATES
        for row in attempts
    ):
        return None
    order = await _fetch_one(
        "SELECT * FROM app.orders WHERE id = %s FOR UPDATE",
        (successor_order_id,),
        conn=conn,
    )
    if (
        order is None
        or str(order["user_id"]) != str(params["user_id"])
        or str(order.get("status")) != "pending"
        or str(order.get("order_type")) != "subscription"
        or _unrelated_subscription_order(order)
        or any(
            order.get(key)
            for key in (
                "stripe_checkout_id",
                "stripe_subscription_id",
                "stripe_payment_intent",
            )
        )
    ):
        return None
    lineage = {
        "version": 1,
        "operation_id": operation_id,
        "phase": "local_handoff_complete",
        "predecessor_attempt_id": str(predecessor_id),
        "successor_attempt_id": str(params["attempt_id"]),
        "proof_observation_id": proof_observation_id,
    }
    successor_metadata = _merge_evidence_metadata(
        params.get("metadata") or {}, {"gm7_replacement": lineage}
    )
    if successor_metadata.get("gm7_reconciliation_required") is True:
        raise ValueError("replacement successor contains contradictory evidence")
    params["metadata"] = successor_metadata

    async with conn.transaction():
        terminal = await transition_ordinary_attempt(
            attempt_id=predecessor_id,
            expected_states=("operator_review",),
            state=terminal_state,
            recovery_action="none",
            expected_operation_id=operation_id,
            conn=conn,
        )
        if terminal is None:
            return None
        successor = await create_attempt(**params, conn=conn)
        successor = await attach_order(
            attempt_id=successor["id"],
            order_id=successor_order_id,
            conn=conn,
        )
        if successor is None:
            raise RuntimeError("replacement successor order binding was lost")
        predecessor = await transition_ordinary_attempt(
            attempt_id=predecessor_id,
            expected_states=(terminal_state,),
            state="superseded",
            recovery_action="none",
            superseded_by_attempt_id=successor["id"],
            expected_operation_id=operation_id,
            metadata_patch={"gm7_replacement": lineage},
            conn=conn,
        )
        if predecessor is None:
            raise RuntimeError("replacement predecessor lineage binding was lost")
    return {"predecessor": predecessor, "successor": successor}
