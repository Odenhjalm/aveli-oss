from __future__ import annotations

import json
from typing import Any, Mapping
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from contextlib import contextmanager
from contextvars import ContextVar

from ..db import pool

_PAYMENT_SELECT = """
    SELECT id,
           order_id,
           provider,
           provider_reference,
           status,
           amount_cents,
           currency,
           metadata,
           raw_payload,
           created_at,
           updated_at
      FROM app.payments
"""


async def mark_order_paid(
    order_id: str | UUID,
    *,
    payment_intent: str | None = None,
    checkout_id: str | None = None,
    subscription_id: str | None = None,
    customer_id: str | None = None,
    provider: str | None = None,
    provider_checkout_id: str | None = None,
    provider_payment_reference: str | None = None,
    provider_subscription_id: str | None = None,
    provider_customer_id: str | None = None,
    provider_environment: str | None = None,
    product_key: str | None = None,
    provider_mapping_id: str | UUID | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    has_provider_aliases = any(
        value is not None
        for value in (
            provider,
            provider_checkout_id,
            provider_payment_reference,
            provider_subscription_id,
            provider_customer_id,
            provider_environment,
            product_key,
            provider_mapping_id,
        )
    )

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            if not has_provider_aliases:
                await cur.execute(
                    """
                    UPDATE app.orders
                       SET status = 'paid',
                           stripe_payment_intent = COALESCE(%s, stripe_payment_intent),
                           stripe_checkout_id = COALESCE(%s, stripe_checkout_id),
                           stripe_subscription_id = COALESCE(%s, stripe_subscription_id),
                           stripe_customer_id = COALESCE(%s, stripe_customer_id),
                           updated_at = now()
                     WHERE id = %s
                         RETURNING id, user_id, course_id, bundle_id, special_offer_id,
                               order_type, amount_cents, currency, status,
                               stripe_checkout_id, stripe_payment_intent,
                               stripe_subscription_id, stripe_customer_id,
                               metadata, created_at, updated_at
                    """,
                    (payment_intent, checkout_id, subscription_id, customer_id, order_id),
                )
            else:
                await cur.execute(
                    """
                    UPDATE app.orders
                       SET status = 'paid',
                           stripe_payment_intent = COALESCE(%s, stripe_payment_intent),
                           stripe_checkout_id = COALESCE(%s, stripe_checkout_id),
                           stripe_subscription_id = COALESCE(%s, stripe_subscription_id),
                           stripe_customer_id = COALESCE(%s, stripe_customer_id),
                           provider = COALESCE(%s, provider),
                           provider_checkout_id = COALESCE(%s, provider_checkout_id),
                           provider_payment_reference = COALESCE(%s, provider_payment_reference),
                           provider_subscription_id = COALESCE(%s, provider_subscription_id),
                           provider_customer_id = COALESCE(%s, provider_customer_id),
                           provider_environment = COALESCE(%s, provider_environment),
                           product_key = COALESCE(%s, product_key),
                           provider_mapping_id = COALESCE(%s::uuid, provider_mapping_id),
                           updated_at = now()
                     WHERE id = %s
                         RETURNING id, user_id, course_id, bundle_id, special_offer_id,
                               order_type, amount_cents, currency, status,
                               stripe_checkout_id, stripe_payment_intent,
                               stripe_subscription_id, stripe_customer_id,
                               provider, provider_checkout_id, provider_payment_reference,
                               provider_subscription_id, provider_customer_id,
                               provider_environment, product_key, provider_mapping_id,
                               purchase_context_id, metadata, created_at, updated_at
                    """,
                    (
                        payment_intent,
                        checkout_id,
                        subscription_id,
                        customer_id,
                        provider,
                        provider_checkout_id,
                        provider_payment_reference,
                        provider_subscription_id,
                        provider_customer_id,
                        provider_environment,
                        product_key,
                        provider_mapping_id,
                        order_id,
                    ),
                )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await _execute(conn)
        await conn.commit()
        return row


async def get_latest_payment_for_order(
    order_id: str | UUID,
    *,
    status: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    clauses = ["order_id = %s"]
    params: list[Any] = [order_id]
    if status:
        clauses.append("status = %s")
        params.append(str(status).strip().lower())

    query = f"""
        {_PAYMENT_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY created_at DESC, id DESC
         LIMIT 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None


async def get_latest_paid_membership_payment(
    user_id: str | UUID,
    *,
    provider_subscription_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    clauses = [
        "o.user_id = %s",
        "o.order_type = 'subscription'::app.order_type",
        "o.course_id IS NULL",
        "o.bundle_id IS NULL",
        "p.status = 'paid'::app.payment_status",
    ]
    params: list[Any] = [user_id]
    normalized_subscription_id = str(provider_subscription_id or "").strip()
    if normalized_subscription_id:
        clauses.append("o.stripe_subscription_id = %s")
        params.append(normalized_subscription_id)

    query = f"""
        SELECT p.id,
               p.order_id,
               p.provider,
               p.provider_reference,
               p.status,
               p.amount_cents,
               p.currency,
               p.metadata,
               p.raw_payload,
               p.created_at,
               p.updated_at
          FROM app.payments p
          JOIN app.orders o ON o.id = p.order_id
         WHERE {' AND '.join(clauses)}
         ORDER BY p.created_at DESC, p.id DESC
         LIMIT 1
    """

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None


async def get_payment_for_order_by_reference(
    order_id: str | UUID,
    provider_reference: str,
    *,
    status: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    clauses = [
        "order_id = %s",
        "provider_reference = %s",
    ]
    params: list[Any] = [order_id, provider_reference]
    if status:
        clauses.append("status = %s")
        params.append(str(status).strip().lower())

    query = f"""
        {_PAYMENT_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY created_at DESC, id DESC
         LIMIT 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None


# Propagate the Stripe event ID to payment writes, as for other providers.
_CURRENT_PROVIDER_EVENT_ID: ContextVar[str | None] = ContextVar(
    "aveli_current_provider_event_id", default=None
)


@contextmanager
def provider_event_scope(event_id: str | None):
    """Bind the provider event ID to all writes in this block."""
    token = _CURRENT_PROVIDER_EVENT_ID.set(str(event_id).strip() or None if event_id else None)
    try:
        yield
    finally:
        _CURRENT_PROVIDER_EVENT_ID.reset(token)


def bind_provider_event_id(event_id: str | None) -> None:
    """Bind the event ID for the lifetime of the current task."""
    _CURRENT_PROVIDER_EVENT_ID.set(str(event_id).strip() if event_id else None)


def current_provider_event_id() -> str | None:
    return _CURRENT_PROVIDER_EVENT_ID.get()


async def get_payment_by_provider_event(
    provider: str,
    provider_event_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Check whether this provider event was already recorded."""
    sql = """
        SELECT id, order_id, provider, provider_reference, status, amount_cents,
               currency, provider_event_id, created_at
          FROM app.payments
         WHERE provider = %s AND provider_event_id = %s
         LIMIT 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(sql, (provider, provider_event_id))
            return await cur.fetchone()

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _execute(owned)


_INVOICE_IDENTITY_KEY = "provider_invoice_id"


def _stripe_invoice_identity(payload: Any) -> str | None:
    """Extract an invoice ID only when the payload identifies itself as an invoice."""
    if not isinstance(payload, Mapping):
        return None
    if str(payload.get("object") or "").strip().lower() != "invoice":
        return None
    invoice_id = payload.get("id")
    if invoice_id is None:
        return None
    return str(invoice_id).strip() or None


async def get_payment_by_provider_invoice(
    provider: str,
    provider_invoice_id: str,
    *,
    provider_environment: str | None = None,
    status: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Check whether this invoice already has an entry of the specified accounting type."""
    sql = f"""
        SELECT id, order_id, provider, provider_reference, status, amount_cents,
               currency, provider_event_id, created_at
          FROM app.payments
         WHERE provider = %s
           AND provider_environment IS NOT DISTINCT FROM %s
           AND status = %s
           AND metadata->>'{_INVOICE_IDENTITY_KEY}' = %s
         LIMIT 1
    """
    params = (provider, provider_environment, status, provider_invoice_id)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(sql, params)
            return await cur.fetchone()

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _execute(owned)


async def record_education_refund(conn, *, order, refund, environment, event_id):
    return await record_verified_stripe_refund(
        conn,
        order=order,
        refund=refund,
        environment=environment,
        event_id=event_id,
        terms_version="education_package_v3",
        payment_intent=order["provider_payment_reference"],
    )


async def record_verified_stripe_refund(
    conn, *, order, refund, environment, event_id, terms_version, payment_intent
):
    """Record one real refund ID, independently of repeated charge events.

    The actual provider event belongs to the outer atomic webhook claim.
    Several refunds can share that event; its ID is retained as evidence.
    """
    refund_id = refund["id"]
    await lock_special_offer_payment_reference(
        "refund:" + environment + ":" + refund_id, conn=conn
    )
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT * FROM app.payments WHERE provider='stripe' AND provider_reference=%s AND provider_environment=%s",
            (refund_id, environment),
        )
        previous = await cur.fetchall()
        if previous:
            if len(previous) != 1 or any(
                str(p["order_id"]) != str(order["id"])
                or p["status"] != "refunded"
                or p["amount_cents"] != refund["amount"]
                or p["currency"] != refund["currency"]
                or (p.get("metadata") or {}).get("original_payment_reference")
                != payment_intent
                or (p.get("metadata") or {}).get("terms_version") != terms_version
                for p in previous
            ):
                raise ValueError("Refund identity collision")
            return dict(previous[0])
        await cur.execute(
            """INSERT INTO app.payments(order_id,provider,provider_reference,status,amount_cents,currency,
            provider_environment,metadata,raw_payload)
            VALUES(%s,'stripe',%s,'refunded',%s,%s,%s,%s,%s) RETURNING *""",
            (
                order["id"],
                refund_id,
                refund["amount"],
                refund["currency"],
                environment,
                Jsonb(
                    {
                        "terms_version": terms_version,
                        "source_provider_event_id": event_id,
                        "original_payment_reference": payment_intent,
                    }
                ),
                Jsonb(refund),
            ),
        )
        return dict(await cur.fetchone())


async def record_payment(
    *,
    order_id: str | UUID,
    provider: str,
    provider_reference: str | None,
    status: str,
    amount_cents: int,
    currency: str,
    provider_environment: str | None = None,
    provider_event_id: str | None = None,
    product_key: str | None = None,
    provider_mapping_id: str | UUID | None = None,
    purchase_settlement_event_id: str | UUID | None = None,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    # Check both identities at the write boundary so every caller receives the same protection.
    if provider_event_id is None:
        provider_event_id = current_provider_event_id()

    invoice_identity = _stripe_invoice_identity(payload)
    if invoice_identity:
        metadata = {**(metadata or {}), _INVOICE_IDENTITY_KEY: invoice_identity}

    has_provider_aliases = any(
        value is not None
        for value in (
            provider_environment,
            provider_event_id,
            product_key,
            provider_mapping_id,
            purchase_settlement_event_id,
        )
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        if provider_event_id:
            redan = await get_payment_by_provider_event(
                provider, str(provider_event_id), conn=active_conn
            )
            if redan is not None:
                return redan
        if invoice_identity:
            redan = await get_payment_by_provider_invoice(
                provider,
                invoice_identity,
                provider_environment=provider_environment,
                status=status,
                conn=active_conn,
            )
            if redan is not None:
                return redan
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            if not has_provider_aliases:
                await cur.execute(
                    """
                    INSERT INTO app.payments (
                        order_id,
                        provider,
                        provider_reference,
                        status,
                        amount_cents,
                        currency,
                        metadata,
                        raw_payload,
                        created_at,
                        updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now(), now())
                    RETURNING id, order_id, provider, provider_reference,
                              status, amount_cents, currency, metadata,
                              raw_payload, created_at, updated_at
                    """,
                    (
                        order_id,
                        provider,
                        provider_reference,
                        status,
                        amount_cents,
                        currency,
                        Jsonb(metadata or {}),
                        Jsonb(payload or {}),
                    ),
                )
            else:
                await cur.execute(
                    """
                    INSERT INTO app.payments (
                        order_id,
                        provider,
                        provider_reference,
                        status,
                        amount_cents,
                        currency,
                        provider_environment,
                        provider_event_id,
                        product_key,
                        provider_mapping_id,
                        purchase_settlement_event_id,
                        metadata,
                        raw_payload,
                        created_at,
                        updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        now(), now()
                    )
                    RETURNING id, order_id, provider, provider_reference,
                              status, amount_cents, currency,
                              provider_environment, provider_event_id, product_key,
                              provider_mapping_id, purchase_settlement_event_id,
                              metadata, raw_payload, created_at, updated_at
                    """,
                    (
                        order_id,
                        provider,
                        provider_reference,
                        status,
                        amount_cents,
                        currency,
                        provider_environment,
                        provider_event_id,
                        product_key,
                        provider_mapping_id,
                        purchase_settlement_event_id,
                        Jsonb(metadata or {}),
                        Jsonb(payload or {}),
                    ),
                )
            row = await cur.fetchone()
        written = dict(row)
        if written.get("status") == "paid":
            from ..services import receipt_email_service

            await receipt_email_service.queue_receipt_for_payment(
                written, conn=active_conn,
            )
        return written

    async def _record(active_conn: Any) -> dict[str, Any]:
        if not invoice_identity:
            return await _execute(active_conn)
        # A supplied transaction keeps ownership of commit/rollback; a supplied
        # autocommit connection still needs one transaction around lock + write.
        async with active_conn.transaction():
            async with active_conn.cursor() as cur:
                await cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (
                        "app.payments.invoice:"
                        + json.dumps([provider, provider_environment, invoice_identity, status]),
                    ),
                )
            return await _execute(active_conn)

    if conn is not None:
        return await _record(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await _record(conn)
        await conn.commit()
        return row


async def lock_special_offer_payment_reference(reference: str, *, conn: Any) -> None:
    """Serialize new-generation settlement by reference before the order lock."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"app.payments.special_offer.stripe:{reference}",),
        )


async def get_exact_special_offer_payment(
    *,
    order_id: str,
    reference: str,
    amount_cents: int,
    currency: str,
    environment: str,
    buyer_user_id: str,
    event_id: str | None = None,
    conn: Any,
) -> dict[str, Any] | None:
    """Reject conflicting reference/event/order evidence, including cross-order reuse."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT * FROM app.payments
                 WHERE (provider = 'stripe' AND provider_reference = %s)
                    OR (provider = 'stripe' AND %s::text IS NOT NULL AND provider_event_id = %s)
                    OR (order_id = %s AND status = 'paid')
                 ORDER BY id FOR UPDATE""",
            (reference, event_id, event_id, order_id),
        )
        rows = await cur.fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("Ambiguous Special Offer payment evidence")
    row = dict(rows[0])
    if (
        str(row["order_id"]) != order_id
        or row["provider"] != "stripe"
        or row["provider_reference"] != reference
        or row["status"] != "paid"
        or type(row["amount_cents"]) is not int
        or row["amount_cents"] != amount_cents
        or row["currency"] != currency
        or row.get("provider_environment") != environment
    ):
        raise ValueError("Special Offer payment economic identity mismatch")
    payload = row.get("raw_payload") or {}
    metadata = payload.get("metadata") if isinstance(payload, dict) else None
    if isinstance(metadata, dict) and metadata.get("user_id") not in (
        None,
        buyer_user_id,
    ):
        raise ValueError("Special Offer payment buyer mismatch")
    return row
