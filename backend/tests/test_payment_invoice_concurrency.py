"""Real PostgreSQL coverage for two deliveries recording one invoice payment."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from app.db import pool
from app.repositories import payments as payments_repo

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture
async def invoice_order():
    subject_id, order_id = uuid4(), uuid4()
    async with pool.connection() as conn:
        await conn.execute(
            """INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
               VALUES (%s, %s, 'learner', 'completed')""",
            (subject_id, f"invoice-race-{subject_id}@example.test"),
        )
        await conn.execute(
            """INSERT INTO app.orders
               (id, user_id, order_type, amount_cents, currency, status)
               VALUES (%s, %s, 'subscription', 13000, 'sek', 'paid')""",
            (order_id, subject_id),
        )
        await conn.commit()
    try:
        yield order_id
    finally:
        async with pool.connection() as conn:
            await conn.execute(
                "DELETE FROM app.notification_deliveries WHERE notification_id IN "
                "(SELECT id FROM app.notifications WHERE user_id=%s)", (subject_id,)
            )
            await conn.execute("DELETE FROM app.notifications WHERE user_id=%s", (subject_id,))
            await conn.execute("DELETE FROM app.payments WHERE order_id = %s", (order_id,))
            await conn.execute("DELETE FROM app.orders WHERE id = %s", (order_id,))
            await conn.execute(
                "DELETE FROM app.auth_subjects WHERE user_id = %s", (subject_id,)
            )
            await conn.commit()


def _payment(order_id, *, event: str, **overrides):
    invoice_id = f"in_race_{order_id.hex}"
    return {
        "order_id": order_id,
        "provider": "stripe",
        "provider_reference": f"{event}_{invoice_id}",
        "provider_event_id": f"evt_{event}_{order_id.hex}",
        "status": "paid",
        "amount_cents": 13000,
        "currency": "sek",
        "metadata": {"event": event},
        "payload": {"object": "invoice", "id": invoice_id},
        **overrides,
    }


async def _record_second(values, mode):
    if mode == "owned":
        return await payments_repo.record_payment(**values)
    async with pool.connection() as conn:
        if mode == "autocommit":
            await conn.set_autocommit(True)
        try:
            result = await payments_repo.record_payment(**values, conn=conn)
            await conn.commit()
            return result
        finally:
            await conn.rollback()
            await conn.set_autocommit(False)


@pytest.mark.parametrize("mode", ["owned", "provided", "autocommit"])
@pytest.mark.parametrize("first_event", ["invoice.paid", "invoice.payment_succeeded"])
async def test_concurrent_invoice_events_record_one_payment(invoice_order, mode, first_event):
    """FALSIFICATION TEST: competing invoice events must not book two payments."""
    second_event = (
        "invoice.payment_succeeded" if first_event == "invoice.paid" else "invoice.paid"
    )
    async with pool.connection() as first, pool.connection() as observer:
        # Keep the first write uncommitted, so a competing plain SELECT misses it.
        await first.execute("BEGIN")
        written = await payments_repo.record_payment(
            **_payment(invoice_order, event=first_event), conn=first
        )
        second = asyncio.create_task(
            _record_second(_payment(invoice_order, event=second_event), mode)
        )
        try:
            async with asyncio.timeout(10):
                while not second.done():
                    cursor = await observer.execute(
                        """SELECT EXISTS (SELECT 1 FROM pg_stat_activity
                           WHERE %s = ANY(pg_blocking_pids(pid)))""",
                        (first.info.backend_pid,),
                    )
                    blocked = (await cursor.fetchone())[0]
                    # Refresh pg_stat_activity's transaction-scoped snapshot;
                    # the pool may have just opened the competing connection.
                    await observer.commit()
                    if blocked:
                        break
                    await asyncio.sleep(0.01)
            # The old implementation has already written a second row; the fixed
            # writer is waiting for this transaction and must re-read afterwards.
            await first.commit()
            repeated = await asyncio.wait_for(second, timeout=10)
            cursor = await observer.execute(
                "SELECT count(*) FROM app.payments WHERE order_id = %s", (invoice_order,)
            )
            assert (await cursor.fetchone())[0] == 1, "same invoice booked twice"
            assert repeated["id"] == written["id"]
        finally:
            await first.rollback()
            if not second.done():
                second.cancel()
            await asyncio.gather(second, return_exceptions=True)


async def test_invoice_recording_preserves_callers_rollback(invoice_order):
    """REGRESSION GUARD: the repository cannot commit its caller's transaction."""
    async with pool.connection() as conn, pool.connection() as observer:
        async with conn.transaction(force_rollback=True):
            await payments_repo.record_payment(
                **_payment(invoice_order, event="invoice.paid"), conn=conn
            )
            cursor = await observer.execute(
                "SELECT count(*) FROM app.payments WHERE order_id = %s", (invoice_order,)
            )
            assert (await cursor.fetchone())[0] == 0
        cursor = await observer.execute(
            "SELECT count(*) FROM app.payments WHERE order_id = %s", (invoice_order,)
        )
        assert (await cursor.fetchone())[0] == 0


@pytest.mark.parametrize(
    "difference",
    [
        {"status": "failed"},
        {"provider_environment": "live"},
        {"provider_environment": "test"},
        {"provider": "other-provider"},
        {"payload": {"object": "invoice", "id": "in_other_invoice"}},
    ],
)
async def test_distinct_invoice_identities_are_not_merged(invoice_order, difference):
    """REGRESSION GUARD: status, environment, provider and invoice stay distinct."""
    first = await payments_repo.record_payment(**_payment(invoice_order, event="first"))
    second = await payments_repo.record_payment(
        **_payment(invoice_order, event="second", **difference)
    )
    assert second["id"] != first["id"]
