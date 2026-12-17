"""Durably cancel only the extra Stripe subscription proven by an old Checkout."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .. import stripe_account_guard, stripe_client_facade as stripe, stripe_mode
from ..db import pool
from ..repositories import membership_support

KEY = "second_subscription_cancellation"
logger = logging.getLogger(__name__)
_worker = None


async def enqueue(
    conn,
    *,
    order,
    session_id,
    customer_id,
    kept_id,
    target_id,
    environment,
    money_moved,
):
    if not customer_id or not target_id or not kept_id or target_id == kept_id:
        raise ValueError("Cannot identify separate subscriptions")
    identity = dict(
        user_id=str(order["user_id"]),
        order_id=str(order["id"]),
        session_id=session_id,
        customer_id=customer_id,
        target_id=target_id,
        kept_id=kept_id,
        environment=environment,
    )
    existing = (order.get("metadata") or {}).get(KEY)
    if existing:
        if any(existing.get(k) != v for k, v in identity.items()):
            raise ValueError("Conflicting cancellation identity")
        return
    now = datetime.now(timezone.utc)
    job = {
        **identity,
        "state": "pending",
        "attempts": 0,
        "created_at": now.isoformat(),
        "available_at": now.isoformat(),
        "money_moved": money_moved,
        "operator_review_required": money_moved,
    }
    await conn.execute(
        "UPDATE app.orders SET metadata=COALESCE(metadata,'{}'::jsonb)||%s,updated_at=now() WHERE id=%s",
        (Jsonb({KEY: job}), order["id"]),
    )


async def claim(order_id=None):
    now = datetime.now(timezone.utc)
    async with pool.connection() as conn, conn.transaction(), conn.cursor(
        row_factory=dict_row
    ) as cur:
        await cur.execute(
            """SELECT id,user_id,stripe_checkout_id,stripe_customer_id,stripe_subscription_id,metadata
            FROM app.orders WHERE order_type='subscription' AND metadata ? 'second_subscription_cancellation'
            AND metadata->'second_subscription_cancellation'->>'state' IN ('pending','processing')
            AND (metadata->'second_subscription_cancellation'->>'available_at')::timestamptz <= %s
            AND (%s::uuid IS NULL OR id=%s::uuid)
            ORDER BY (metadata->'second_subscription_cancellation'->>'available_at')::timestamptz,id
            LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (now, order_id, order_id),
        )
        row = await cur.fetchone()
        if not row:
            return None
        job = dict(row["metadata"][KEY])
        await cur.execute(
            "SELECT provider,provider_customer_id,provider_subscription_id FROM app.memberships WHERE user_id=%s",
            (row["user_id"],),
        )
        member = await cur.fetchone()
        await cur.execute(
            "SELECT user_id,customer_id FROM app.stripe_customers WHERE user_id=%s OR customer_id=%s",
            (row["user_id"], job["customer_id"]),
        )
        mappings = await cur.fetchall()
        owner_matches = (
            str(row["id"]) == job["order_id"]
            and str(row["user_id"]) == job["user_id"]
            and job["target_id"] != job["kept_id"]
            and row["stripe_checkout_id"] == job["session_id"]
            and row["stripe_customer_id"] == job["customer_id"]
            and row["stripe_subscription_id"] == job["target_id"]
            and member
            and member["provider"] == "stripe"
            and member["provider_customer_id"] == job["customer_id"]
            and member["provider_subscription_id"] == job["kept_id"]
            and len(mappings) == 1
            and all(
                m["user_id"] == row["user_id"]
                and m["customer_id"] == job["customer_id"]
                for m in mappings
            )
        )
        token = str(uuid4())
        job.update(
            state="processing",
            lease_token=token,
            attempts=job["attempts"] + 1,
            available_at=(now + timedelta(minutes=3)).isoformat(),
        )
        await cur.execute(
            "UPDATE app.orders SET metadata=metadata||%s WHERE id=%s",
            (Jsonb({KEY: job}), row["id"]),
        )
        return job, bool(owner_matches)


class IdentityError(Exception):
    pass


def _verify(subscription, job):
    if (
        subscription.get("id") != job["target_id"]
        or subscription.get("customer") != job["customer_id"]
        or type(subscription.get("livemode")) is not bool
        or subscription["livemode"] != (job["environment"] == "live")
    ):
        raise IdentityError("provider_identity_mismatch")
    return (
        subscription["status"] in ("canceled", "incomplete_expired")
        or subscription.get("cancel_at_period_end") is True
    )


def _update_provider(job):
    ctx = stripe_mode.resolve_stripe_context()
    if ctx.mode.value != job["environment"]:
        raise IdentityError("provider_environment_mismatch")

    def retrieve():
        return stripe_account_guard.call(
            ctx, stripe.Subscription.retrieve, job["target_id"]
        )

    current = retrieve()
    if _verify(current, job):
        return True, current.get("trial_end"), current.get("status")
    trial_end = current.get("trial_end")
    try:
        stripe_account_guard.call(
            ctx,
            stripe.Subscription.modify,
            job["target_id"],
            cancel_at_period_end=True,
            idempotency_key=f"aveli:cancel-extra:{job['environment']}:{job['target_id']}",
        )
    except Exception as exc:
        # A transport timeout may hide a successful write. A fresh GET, including
        # the next worker's first GET, is the only proof used to finish the job.
        try:
            observed = retrieve()
        except Exception as read_error:
            raise ProviderRetry(type(read_error).__name__, trial_end) from read_error
        if _verify(observed, job):
            return True, trial_end, observed.get("status")
        raise ProviderRetry(type(exc).__name__, trial_end) from exc
    try:
        confirmed = retrieve()
    except Exception as read_error:
        raise ProviderRetry(type(read_error).__name__, trial_end) from read_error
    return _verify(confirmed, job), trial_end, confirmed.get("status")


class ProviderRetry(Exception):
    def __init__(self, code, deadline):
        super().__init__(code)
        self.deadline = deadline


async def process_one(order_id=None):
    claimed = await claim(order_id)
    if not claimed:
        return False
    job, owner_matches = claimed
    now = datetime.now(timezone.utc)
    state, reason, deadline = "pending", None, job.get("trial_end")
    try:
        if not owner_matches:
            raise IdentityError("local_identity_mismatch")
        confirmed, deadline, provider_status = await asyncio.to_thread(
            _update_provider, job
        )
        if confirmed:
            state = "confirmed"
            job["provider_status"] = provider_status
        else:
            reason = "awaiting_provider_confirmation"
    except IdentityError as exc:
        state, reason = "manual_review", str(exc)
    except ProviderRetry as exc:
        reason, deadline = str(exc), exc.deadline
    except Exception as exc:
        reason = type(exc).__name__
    urgent = (
        job["attempts"] >= 3
        or now - datetime.fromisoformat(job["created_at"]) >= timedelta(minutes=10)
        or (isinstance(deadline, int) and deadline <= now.timestamp() + 3600)
    )
    delay = min(300, 5 * 2 ** min(6, job["attempts"] - 1))
    lease = job.pop("lease_token")
    job.update(
        state=state,
        last_error=reason,
        trial_end=deadline,
        updated_at=now.isoformat(),
        available_at=(now + timedelta(seconds=delay)).isoformat(),
        operator_review_required=bool(
            job["money_moved"]
            or job.get("provider_status") in ("active", "past_due", "unpaid")
            or state == "manual_review"
            or (state == "pending" and urgent)
        ),
    )
    if state == "confirmed":
        job["confirmed_at"] = now.isoformat()
    async with pool.connection() as conn, conn.transaction():
        changed = await conn.execute(
            """UPDATE app.orders SET metadata=metadata||%s,updated_at=now()
            WHERE id=%s AND metadata->'second_subscription_cancellation'->>'lease_token'=%s""",
            (Jsonb({KEY: job}), job["order_id"], lease),
        )
        if changed.rowcount:
            await membership_support.insert_billing_log(
                user_id=job["user_id"],
                step="membership_second_subscription_canceled"
                if state == "confirmed"
                else "membership_second_subscription_cancel_failed",
                info={
                    "order_id": job["order_id"],
                    "kept_subscription_id": job["kept_id"],
                    "canceled_subscription_id": job["target_id"],
                    "reason": reason,
                    "state": state,
                    "requires_operator_review": job["operator_review_required"],
                },
                conn=conn,
            )
            if job["operator_review_required"]:
                logger.error(
                    "Second subscription requires billing review: order=%s state=%s",
                    job["order_id"],
                    state,
                )
    return True


async def _loop():
    while True:
        try:
            for _ in range(20):
                if not await process_one():
                    break
        except Exception:
            logger.exception("Second subscription cancellation worker failed")
        await asyncio.sleep(5)


async def start_worker():
    global _worker
    if _worker is None:
        _worker = asyncio.create_task(_loop())


async def stop_worker():
    global _worker
    if _worker:
        _worker.cancel()
        try:
            await _worker
        except asyncio.CancelledError:
            pass
        _worker = None
