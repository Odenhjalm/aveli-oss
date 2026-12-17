
from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5

import psycopg
import pytest

from app.db import pool
from app.repositories import memberships as memberships_repo
from app.repositories import payments as payments_repo


def _uuid(label: str):
    return uuid5(NAMESPACE_URL, f"aveli:payments-ledger-zero-amount:{label}")


async def _seed_subject_and_order(conn, *, label: str):
    """Provide an account and order for the ledger entry."""
    user_id = _uuid(f"{label}:user")
    order_id = _uuid(f"{label}:order")
    async with conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
            VALUES (%s, %s, 'learner', 'completed')
            """,
            (user_id, f"{label}@example.test"),
        )
        await cur.execute(
            """
            INSERT INTO app.orders (id, user_id, order_type, amount_cents, currency, status)
            VALUES (%s, %s, 'subscription', 13000, 'sek', 'paid')
            """,
            (order_id, user_id),
        )
    return user_id, order_id


@pytest.mark.anyio("asyncio")
async def test_nollbelopp_slapps_in_i_liggaren() -> None:
    """Allow a trial invoice to be recorded at zero value."""
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction(force_rollback=True):
            _, order_id = await _seed_subject_and_order(conn, label="nollrad")

            skriven = await payments_repo.record_payment(
                order_id=order_id,
                provider="stripe",
                provider_reference=f"cs_test_{_uuid('nollrad:ref').hex[:24]}",
                status="paid",
                amount_cents=0,
                currency="sek",
                metadata={"event": "checkout.session.completed", "trial": True},
                conn=conn,
            )

            assert skriven["amount_cents"] == 0, (
                'a zero payment must retain its value regardless of the order amount'
            )

            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT amount_cents FROM app.payments WHERE order_id = %s",
                    (order_id,),
                )
                rader = await cur.fetchall()
            assert [rad[0] for rad in rader] == [0]


@pytest.mark.anyio("asyncio")
async def test_medlemsraden_uteblir_nar_liggarskrivningen_falls() -> None:
    """Stop before membership changes if the ledger write fails."""
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        user_id, order_id = None, None
        async with conn.transaction(force_rollback=True):
            user_id, order_id = await _seed_subject_and_order(conn, label="sprangradie")

            medlemsskrivningen_nåddes = False
            try:
                async with conn.transaction():
                    await payments_repo.record_payment(
                        order_id=order_id,
                        provider="stripe",
                        provider_reference=f"cs_test_{_uuid('sprangradie:ref').hex[:24]}",
                        status="paid",
                        amount_cents=0,
                        currency="sek",
                        metadata={"event": "checkout.session.completed"},
                        conn=conn,
                    )
                    await memberships_repo.upsert_membership_record(
                        str(user_id),
                        status="active",
                        source="purchase",
                        effective_at=None,
                        expires_at=None,
                        canceled_at=None,
                        ended_at=None,
                        provider="stripe",
                        conn=conn,
                    )
                    medlemsskrivningen_nåddes = True
            except psycopg.errors.CheckViolation as exc:  # pragma: no cover - se docstring
                pytest.fail(
                    f'the schema rejected the ledger write before membership activation: {exc.diag.constraint_name}'
                )

            assert medlemsskrivningen_nåddes

            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT status FROM app.memberships WHERE user_id = %s",
                    (user_id,),
                )
                medlem = await cur.fetchone()
            assert medlem is not None and medlem[0] == "active"
