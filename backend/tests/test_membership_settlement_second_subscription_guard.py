
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import stripe_client_facade as stripe

from app import db as app_db
from app.services import subscription_service
from app import stripe_mode


KEPT_SUBSCRIPTION = "sub_HK9_kept_first"
SETTLING_SUBSCRIPTION = "sub_HK9_second_from_this_checkout"
CUSTOMER = "cus_HK9_duplicate_membership_shape"


def _uuid(label: str):
    """Generate a unique ID per run because billing logs are append-only."""
    return uuid4()


class _StripeSpy:
    """Record the guard's Stripe calls locally without contacting the provider."""

    def __init__(self, *, status: str = "trialing", cancel_at_period_end: bool = False):
        self.retrieved: list[str] = []
        self.modified: list[tuple[str, dict]] = []
        self._status = status
        self._cancel_at_period_end = cancel_at_period_end

    def retrieve(self, subscription_id, **_kwargs):
        self.retrieved.append(subscription_id)
        return {
            "id": subscription_id,
            "customer": CUSTOMER,
            "livemode": False,
            "status": self._status,
            "cancel_at_period_end": self._cancel_at_period_end,
        }

    def modify(self, subscription_id, **kwargs):
        kwargs.pop("api_key")
        assert kwargs.pop("idempotency_key") == "aveli:cancel-extra:test:" + subscription_id
        self._cancel_at_period_end=True
        self.modified.append((subscription_id, dict(kwargs)))
        return {"id": subscription_id, **kwargs}


@pytest.fixture
def stripe_spy(monkeypatch):
    spy = _StripeSpy()
    monkeypatch.setattr(stripe.Subscription, "retrieve", spy.retrieve)
    monkeypatch.setattr(stripe.Subscription, "modify", spy.modify)

    def _Context():
        return stripe_mode.StripeContext("sk_test_synthetic","test fixture",stripe_mode.StripeMode.test)

    monkeypatch.setattr(stripe_mode, "resolve_stripe_context", lambda: _Context())
    monkeypatch.setattr(
        subscription_service.stripe_mode, "resolve_stripe_context", lambda: _Context()
    )
    return spy


async def _seed_duplicate_membership_shape(conn, *, label: str) -> dict:
    """Set up one active membership and an unpaid order from a second checkout."""
    user_id = _uuid(f"{label}:user")
    first_order_id = _uuid(f"{label}:order-first")
    second_order_id = _uuid(f"{label}:order-second")
    now = datetime.now(timezone.utc)

    async with conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
            VALUES (%s, %s, 'learner', 'completed')
            """,
            (user_id, f"{label}@example.test"),
        )
        await cur.execute("INSERT INTO app.stripe_customers(user_id,customer_id) VALUES (%s,%s)",(user_id,CUSTOMER))
        await cur.execute(
            """
            INSERT INTO app.orders (id, user_id, order_type, amount_cents, currency,
                                    status, stripe_subscription_id, stripe_customer_id,
                                    metadata)
            VALUES (%s, %s, 'subscription', 13000, 'sek', 'paid', %s, %s,
                    '{"checkout_type":"membership"}'::jsonb)
            """,
            (first_order_id, user_id, KEPT_SUBSCRIPTION, CUSTOMER),
        )
        await cur.execute(
            """
            INSERT INTO app.orders (id, user_id, order_type, amount_cents, currency,
                                    status, metadata)
            VALUES (%s, %s, 'subscription', 13000, 'sek', 'pending',
                    '{"checkout_type":"membership"}'::jsonb)
            """,
            (second_order_id, user_id),
        )
        await cur.execute(
            """
            INSERT INTO app.memberships (user_id, status, source, effective_at,
                                         provider, provider_customer_id,
                                         provider_subscription_id)
            VALUES (%s, 'active', 'purchase', %s, 'stripe', %s, %s)
            """,
            (user_id, now - timedelta(days=57), CUSTOMER, KEPT_SUBSCRIPTION),
        )
    return {
        "user_id": user_id,
        "first_order_id": first_order_id,
        "second_order_id": second_order_id,
    }


async def _cleanup(conn, seeded: dict) -> None:
    """Isolate append-only billing logs with unique identifiers."""
    async with conn.cursor() as cur:
        await cur.execute("DELETE FROM app.stripe_customers WHERE user_id=%s",(seeded['user_id'],))
        await cur.execute(
            "DELETE FROM app.payments WHERE order_id IN (%s, %s)",
            (seeded["first_order_id"], seeded["second_order_id"]),
        )
        await cur.execute(
            "DELETE FROM app.memberships WHERE user_id = %s", (seeded["user_id"],)
        )
        await cur.execute(
            "DELETE FROM app.orders WHERE user_id = %s", (seeded["user_id"],)
        )


def _second_checkout_payload(seeded: dict) -> dict:
    """Simulate a second checkout completing with a zero-total trial."""
    return {
        "id": "cs_test_hk9_second_checkout",
        "object": "checkout.session",
        "livemode": False,
        "mode": "subscription",
        "subscription": SETTLING_SUBSCRIPTION,
        "customer": CUSTOMER,
        "amount_total": 0,
        "currency": "sek",
        "created": int(datetime.now(timezone.utc).timestamp()),
        "metadata": {
            "order_id": str(seeded["second_order_id"]),
            "checkout_type": "membership",
        },
    }


@pytest.mark.anyio("asyncio")
async def test_paid_checkout_after_teacher_grant_keeps_payment_history_without_provider_action(stripe_spy, monkeypatch):
    async def no_onboarding_mutation(_user_id):
        return None

    monkeypatch.setattr(subscription_service, "sync_onboarding_state", no_onboarding_mutation)
    async with app_db.pool.connection() as conn:
        seeded = await _seed_duplicate_membership_shape(conn, label="teacher-grant-late-checkout")
        async with conn.cursor() as cur:
            await cur.execute(
                """update app.memberships set source='teacher_manual_grant',
              expires_at=clock_timestamp()+interval '12 months',provider=null,
              provider_customer_id=null,provider_subscription_id=null where user_id=%s""",
                (seeded["user_id"],),
            )
            await cur.execute(
                "select membership_id,expires_at from app.memberships where user_id=%s", (seeded["user_id"],)
            )
            before = await cur.fetchone()
    try:
        payload = _second_checkout_payload(seeded)
        payload["amount_total"] = 13000
        order = {"id": seeded["second_order_id"], "user_id": seeded["user_id"]}
        first = await subscription_service._settle_membership_checkout_session(order=order, payload=payload)
        again = await subscription_service._settle_membership_checkout_session(order=order, payload=payload)
        assert first["payment_recorded"] is True
        assert again["payment_recorded"] is False
        assert first["membership_requires_review"] is True
        assert again["membership_requires_review"] is True
        assert first["membership_activated"] is False
        assert stripe_spy.modified == []
        assert stripe_spy.retrieved == []
        async with app_db.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "select membership_id,expires_at,source::text from app.memberships where user_id=%s",
                    (seeded["user_id"],),
                )
                assert await cur.fetchone() == (*before, "teacher_manual_grant")
                await cur.execute(
                    "select count(*),sum(amount_cents) from app.payments where order_id=%s",
                    (seeded["second_order_id"],),
                )
                assert await cur.fetchone() == (1, 13000)
                await cur.execute("select status::text from app.orders where id=%s", (seeded["second_order_id"],))
                assert (await cur.fetchone())[0] == "paid"
    finally:
        async with app_db.pool.connection() as conn:
            await _cleanup(conn, seeded)


@pytest.mark.anyio("asyncio")
async def test_andra_kassan_lamnar_ingen_andra_prenumeration(stripe_spy) -> None:
    """Reject a second checkout at settlement when membership is already active."""
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        seeded = await _seed_duplicate_membership_shape(conn, label="refusal")
    try:
        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, user_id FROM app.orders WHERE id = %s",
                    (seeded["second_order_id"],),
                )
                row = await cur.fetchone()
        order = {"id": row[0], "user_id": row[1]}

        resultat = await subscription_service._settle_membership_checkout_session(
            order=order,
            payload=_second_checkout_payload(seeded),
        )

        assert resultat["membership_activated"] is False
        assert resultat["order_marked_paid"] is False
        assert resultat["payment_recorded"] is False
        assert resultat.get("second_subscription_refused") is True

        # Cancel only the second subscription.
        assert stripe_spy.modified == [
            (SETTLING_SUBSCRIPTION, {"cancel_at_period_end": True})
        ]
        assert KEPT_SUBSCRIPTION not in [sub for sub, _ in stripe_spy.modified]

        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT status, provider_subscription_id FROM app.memberships"
                    " WHERE user_id = %s",
                    (seeded["user_id"],),
                )
                medlem = await cur.fetchone()
                await cur.execute(
                    "SELECT status::text FROM app.orders WHERE id = %s",
                    (seeded["second_order_id"],),
                )
                andra_ordern = await cur.fetchone()
                await cur.execute(
                    "SELECT step FROM app.billing_logs WHERE user_id = %s",
                    (seeded["user_id"],),
                )
                steg = {r[0] for r in await cur.fetchall()}
                await cur.execute(
                    "SELECT count(*) FROM app.payments WHERE order_id = %s",
                    (seeded["second_order_id"],),
                )
                betalningar = (await cur.fetchone())[0]

        # Preserve the existing membership and its subscription.
        assert medlem == ("active", KEPT_SUBSCRIPTION)
        # Record the order without granting a second membership.
        assert andra_ordern[0] == "canceled"
        assert betalningar == 0
        assert "membership_second_subscription_refused" in steg
        assert "membership_second_subscription_canceled" in steg
    finally:
        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            await _cleanup(conn, seeded)


@pytest.mark.anyio("asyncio")
async def test_samma_leverans_tva_ganger_sager_upp_en_gang(stripe_spy) -> None:
    """A repeated Stripe delivery must never cancel twice."""
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        seeded = await _seed_duplicate_membership_shape(conn, label="idempotens")
    try:
        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, user_id FROM app.orders WHERE id = %s",
                    (seeded["second_order_id"],),
                )
                row = await cur.fetchone()
        order = {"id": row[0], "user_id": row[1]}
        payload = _second_checkout_payload(seeded)

        await subscription_service._settle_membership_checkout_session(
            order=order, payload=payload
        )
        await subscription_service._settle_membership_checkout_session(
            order=order, payload=payload
        )

        assert len(stripe_spy.modified) == 1
        assert stripe_spy.modified[0][0] == SETTLING_SUBSCRIPTION

        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT status, provider_subscription_id FROM app.memberships"
                    " WHERE user_id = %s",
                    (seeded["user_id"],),
                )
                medlem = await cur.fetchone()
        assert medlem == ("active", KEPT_SUBSCRIPTION)
    finally:
        async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
            await _cleanup(conn, seeded)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    "fault",
    [
        "timeout_before",
        "timeout_after",
        "crash_after_commit",
        "wrong_customer",
        "new_kept_target",
        "missing_mapping",
    ],
)
async def test_durable_cancellation_verified_even_without_another_event(
    stripe_spy, monkeypatch, fault
):
    from app.services import second_subscription_cancellation as work
    from app import stripe_client_facade as facade

    async with app_db.pool.connection() as conn:
        seeded = await _seed_duplicate_membership_shape(conn, label=fault)
    order = {"id": seeded["second_order_id"], "user_id": seeded["user_id"]}
    payload = _second_checkout_payload(seeded)
    writes = []

    def failing_modify(sid, **kw):
        writes.append((sid, kw.get("idempotency_key")))
        if len(writes) == 1 and fault.startswith("timeout"):
            if fault == "timeout_after":
                stripe_spy.modify(sid, **kw)
            raise TimeoutError("synthetic connection loss")
        return stripe_spy.modify(sid, **kw)

    monkeypatch.setattr(facade.Subscription, "modify", failing_modify)
    if fault == "wrong_customer":
        monkeypatch.setattr(
            facade.Subscription,
            "retrieve",
            lambda *a, **kw: {
                **stripe_spy.retrieve(*a, **kw),
                "customer": "cus_foreign",
            },
        )
    original_process = work.process_one

    async def read_job():
        async with app_db.pool.connection() as conn:
            return await (
                await conn.execute(
                    "select status,metadata->'second_subscription_cancellation' from app.orders where id=%s",
                    (order["id"],),
                )
            ).fetchone()

    try:
        if fault in ("crash_after_commit", "new_kept_target", "missing_mapping"):

            async def crash(*_):
                raise RuntimeError("simulated process crash")

            monkeypatch.setattr(work, "process_one", crash)
            with pytest.raises(RuntimeError, match="simulated process crash"):
                await subscription_service._settle_membership_checkout_session(
                    order=order, payload=payload
                )
            monkeypatch.setattr(work, "process_one", original_process)
        else:
            await subscription_service._settle_membership_checkout_session(
                order=order, payload=payload
            )
        if fault in ("new_kept_target", "missing_mapping"):
            async with app_db.pool.connection() as cn:
                if fault == "new_kept_target":
                    await cn.execute(
                        "UPDATE app.memberships SET provider_subscription_id=%s WHERE user_id=%s",
                        (SETTLING_SUBSCRIPTION, order["user_id"]),
                    )
                else:
                    await cn.execute(
                        "DELETE FROM app.stripe_customers WHERE user_id=%s",
                        (order["user_id"],),
                    )
            assert await work.process_one(order["id"])
        status, job = await read_job()
        assert status == "canceled"
        if fault in ("wrong_customer", "new_kept_target", "missing_mapping"):
            assert (
                job["state"] == "manual_review"
                and job["operator_review_required"]
                and writes == []
            )
            return
        if fault == "timeout_before" or fault == "crash_after_commit":
            assert job["state"] == "pending"
            async with app_db.pool.connection() as conn:
                await conn.execute(
                    """UPDATE app.orders SET metadata=jsonb_set(metadata,
                    '{second_subscription_cancellation,available_at}',to_jsonb(now()::text)) WHERE id=%s""",
                    (order["id"],),
                )
            import asyncio

            await asyncio.gather(
                work.process_one(order["id"]), work.process_one(order["id"])
            )
        _, job = await read_job()
        assert job["state"] == "confirmed"
        assert writes == [
            (SETTLING_SUBSCRIPTION, "aveli:cancel-extra:test:" + SETTLING_SUBSCRIPTION)
        ] * (2 if fault == "timeout_before" else 1)
        assert len(stripe_spy.modified) == 1
        async with app_db.pool.connection() as conn:
            member = await (
                await conn.execute(
                    "select status,provider_subscription_id from app.memberships where user_id=%s",
                    (order["user_id"],),
                )
            ).fetchone()
            assert member == ("active", KEPT_SUBSCRIPTION)
    finally:
        async with app_db.pool.connection() as conn:await _cleanup(conn,seeded)


@pytest.mark.parametrize(
    "flow,settling",
    [
        (None, KEPT_SUBSCRIPTION),
        (subscription_service.MEMBERSHIP_FLOW_REACTIVATION, SETTLING_SUBSCRIPTION),
    ],
)
def test_existing_subscription_or_explicit_reactivation_is_never_a_cancellation_target(
    flow, settling
):
    active = {
        "provider": "stripe",
        "status": "active",
        "source": "purchase",
        "provider_subscription_id": KEPT_SUBSCRIPTION,
        "effective_at": datetime.now(timezone.utc) - timedelta(days=1),
        "expires_at": None,
    }
    assert subscription_service._second_membership_subscription_id(membership=active,membership_flow=flow,settling_subscription_id=settling) is None
