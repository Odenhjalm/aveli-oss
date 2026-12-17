
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

from ..config import settings
from ..repositories import pro as repo
from ..stripe_mode import StripeContext, StripeMode
from . import connect_provider_adapter as adapter
from . import seller_money_gate as gate
from .session_stripe_receipts import TARGET, reference
from .teacher_session_service import SessionError

logger = logging.getLogger(__name__)
TEACHER_CHECKOUT_LIT = False
PROVIDER_FACTORY = None       # tests inject a fake; production resolves from the environment
EXPIRY_MARGIN_SECONDS = 60
STRIPE_MIN_EXPIRY_SECONDS = 1800


class StripeCheckoutProvider:
    """The only real provider: platform test key, account-bound by the shared guard, one call per operation."""

    def __init__(self):
        from .. import stripe_account_guard
        import stripe
        from .education_stripe_client import API_VERSION

        key = os.environ.get("DPP_STRIPE_TEST_SECRET_KEY", "")
        if not key.startswith("sk_test_") or not os.environ.get("DPP_STRIPE_TEST_ACCOUNT_ID", "").startswith("acct_"):
            raise SessionError("provider_unavailable", 503)
        self._guard = stripe_account_guard
        self._context = StripeContext(key, "DPP_STRIPE_TEST_SECRET_KEY", StripeMode.test)
        self._client = stripe.StripeClient(key, stripe_version=API_VERSION, max_network_retries=0,
                                           http_client=stripe.RequestsClient(timeout=10))

    def create_checkout(self, params: dict, idempotency_key: str) -> dict:
        from ..stripe_client_facade import plain

        return plain(self._guard.call(
            self._context,
            lambda p, *, api_key, idempotency_key: self._client.v1.checkout.sessions.create(
                p, {"api_key": api_key, "idempotency_key": idempotency_key}),
            params, idempotency_key=idempotency_key))

    def retrieve_checkout(self, session_id: str) -> dict:
        from ..stripe_client_facade import plain

        return plain(self._guard.call(
            self._context,
            lambda s, *, api_key: self._client.v1.checkout.sessions.retrieve(s, options={"api_key": api_key}),
            session_id))


    def create_refund(self, params: dict, idempotency_key: str) -> dict:
        """TS04: the full refund of a booking's charge. Stripe answers a repeated key with the first refund."""
        from ..stripe_client_facade import plain

        return plain(self._guard.call(
            self._context,
            lambda p, *, api_key, idempotency_key: self._client.v1.refunds.create(
                p, {"api_key": api_key, "idempotency_key": idempotency_key}),
            params, idempotency_key=idempotency_key))

    def create_transfer(self, params: dict, idempotency_key: str) -> dict:
        from ..stripe_client_facade import plain

        return plain(self._guard.create_platform_transfer(
            self._context,
            lambda p, *, api_key, idempotency_key: self._client.v1.transfers.create(
                p, {"api_key": api_key, "idempotency_key": idempotency_key}),
            params, idempotency_key=idempotency_key))

    def list_transfers(self, transfer_group: str) -> list[dict]:
        from ..stripe_client_facade import plain

        page = plain(self._guard.list_platform_transfers(
            self._context,
            lambda p, *, api_key: self._client.v1.transfers.list(p, {"api_key": api_key}),
            transfer_group))
        return list(page.get("data") or [])

    def list_refunds(self, charge: str) -> list[dict]:
        from ..stripe_client_facade import plain

        page = plain(self._guard.call(
            self._context,
            lambda p, *, api_key: self._client.v1.refunds.list(p, {"api_key": api_key}),
            {"charge": charge, "limit": 10}))
        return list(page.get("data") or [])

    def create_reversal(self, transfer_id: str, params: dict, idempotency_key: str) -> dict:
        from ..stripe_client_facade import plain

        return plain(self._guard.create_transfer_reversal(
            self._context,
            lambda t, p, *, api_key, idempotency_key: self._client.v1.transfers.reversals.create(
                t, p, {"api_key": api_key, "idempotency_key": idempotency_key}),
            transfer_id, params, idempotency_key=idempotency_key))

    def list_reversals(self, transfer_id: str) -> list[dict]:
        from ..stripe_client_facade import plain

        page = plain(self._guard.list_transfer_reversals(
            self._context,
            lambda t, p, *, api_key: self._client.v1.transfers.reversals.list(t, p, {"api_key": api_key}),
            transfer_id))
        return list(page.get("data") or [])

    def list_payouts(self, binding: dict) -> list[dict]:
        from ..stripe_client_facade import plain

        page = plain(self._guard.list_seller_payouts(
            self._context,
            lambda p, *, api_key, stripe_account: self._client.v1.payouts.list(
                p, {"api_key": api_key, "stripe_account": stripe_account}),
            binding))
        return list(page.get("data") or [])

    def expire_checkout(self, session_id: str) -> dict:
        from ..stripe_client_facade import plain

        return plain(self._guard.call(
            self._context,
            lambda s, *, api_key: self._client.v1.checkout.sessions.expire(s, options={"api_key": api_key}),
            session_id))


def _provider():
    return PROVIDER_FACTORY() if PROVIDER_FACTORY else StripeCheckoutProvider()


# Where Stripe sends the buyer afterwards: the booking page, which shows the state from verified rows.
# The generic purchase result page asks billing about the session, and billing knows no session payment,
# so it told a buyer who had paid that the purchase could not be verified.
RETURN_PATH = "/booking?checkout=return"
CANCEL_PATH = "/booking?checkout=cancel"


def _urls() -> tuple[str, str]:
    base = (settings.frontend_base_url or "").rstrip("/")
    if not base:
        raise SessionError("provider_unavailable", 503)
    return base + RETURN_PATH, base + CANCEL_PATH


async def issue(conn, buyer_id, reservation_id, *, at: datetime | None = None, buyer_terms: dict | None = None) -> dict:
    """Create (or return) the Checkout Session for one reservation. Refuses before any provider call."""
    buyer_id, reservation_id = str(buyer_id), str(UUID(str(reservation_id)))
    row = await repo.one(
        conn,
        "select r.id, r.state, r.expires_at, r.recipient_subject_id as buyer, r.provider_subject_id as seller, "
        "sn.gross_ore, sn.currency, sn.mode, sn.expires_at as snapshot_expires, sn.family_id, s.origin, "
        "exists(select from app.dpp_verified_charge c where c.reservation_id=r.id) as paid "
        "from app.dpp_reservations r join app.dpp_price_snapshot sn on sn.reservation_id=r.id "
        "join app.dpp_practice_slots sl on sl.id=r.slot_id join app.dpp_session_revisions v on v.id=sl.session_revision_id "
        "join app.dpp_practice_sessions s on s.id=v.session_id "
        "where r.id=%s and r.recipient_subject_id=%s",
        (reservation_id, buyer_id),
    )
    if not row or row["origin"] not in ("teacher", "pro"):
        raise SessionError("not_found", 404)
    if row["paid"]:
        raise SessionError("payment_verified", 409)
    instant = at or await repo.now(conn)
    if row["state"] != "active" or row["expires_at"] <= instant:
        raise SessionError("reservation_expired", 409)
    if row["mode"] != "test" or row["currency"] != "SEK":
        raise SessionError("live_not_commissioned", 409)
    family = str(row["family_id"]) if row["family_id"] else None  # a Pro session is gated in its own family
    decision = await gate.seller_money_gate(conn, str(row["seller"]), family, instant, "charge")
    if decision["result"] != "allowed":
        raise SessionError("money_not_open", 409, reason=decision.get("reason"))
    if adapter.server_mode() != "test":
        raise SessionError("live_not_commissioned", 409)
    from . import terms_facts_service as terms

    if buyer_terms is not None:
        try:
            await terms.accept_buyer_terms(conn, buyer_id, reservation_id, **buyer_terms)
        except terms.TermsError as exc:
            if exc.code != "buyer_terms_already_bound":  # a repeated pay tap keeps the first binding
                raise SessionError(exc.code, 404 if exc.code == "not_found" else 409) from exc
    if not await repo.one(conn, "select 1 as bound from app.dpp_buyer_terms_acceptances where reservation_id=%s and buyer=%s",
                          (reservation_id, buyer_id)):
        raise SessionError("buyer_terms_not_accepted", 409)

    command_id = reference("command", reservation_id)
    transfer_group = f"dpp-session-{reservation_id}"
    provider = _provider()
    existing = await repo.one(conn, "select checkout_ref from app.dpp_issued_checkout where reservation_id=%s", (reservation_id,))
    if existing:
        session = await asyncio.to_thread(provider.retrieve_checkout, existing["checkout_ref"])
        return _answer(reservation_id, session, row)

    success_url, cancel_url = _urls()
    expires = int(row["expires_at"].astimezone(timezone.utc).timestamp()) + EXPIRY_MARGIN_SECONDS
    expires = max(expires, int(instant.timestamp()) + STRIPE_MIN_EXPIRY_SECONDS + EXPIRY_MARGIN_SECONDS)
    tags = {"target": TARGET, "reservation_id": reservation_id}
    params = {
        "mode": "payment",
        "client_reference_id": reservation_id,
        "success_url": success_url,
        "cancel_url": cancel_url,
        "expires_at": expires,
        "metadata": tags,
        "line_items": [{"quantity": 1, "price_data": {
            "currency": "sek", "unit_amount": int(row["gross_ore"]), "product_data": {"name": "Session"}}}],
        "payment_intent_data": {"transfer_group": transfer_group, "metadata": tags},
    }
    session = await asyncio.to_thread(provider.create_checkout, params, str(command_id))
    ref = session.get("id")
    if not isinstance(ref, str) or not ref.startswith("cs_") or session.get("livemode") is not False:
        raise SessionError("provider_unavailable", 503)
    await conn.execute(
        "insert into app.dpp_issued_checkout(reservation_id,mode,checkout_ref,transfer_group,command_id) "
        "values(%s,'test',%s,%s,%s) on conflict(reservation_id) do nothing",
        (reservation_id, ref, transfer_group, command_id),
    )
    bound = await repo.one(conn, "select checkout_ref, transfer_group from app.dpp_issued_checkout where reservation_id=%s", (reservation_id,))
    if not bound or bound["checkout_ref"] != ref or bound["transfer_group"] != transfer_group:
        raise SessionError("checkout_conflict", 409)
    return _answer(reservation_id, session, row)


async def expire_after_release(conn, reservation_id) -> str:
    """Close the open Stripe session of a released reservation. Best effort: a failure leaves Stripe's own expiry
    (one minute past the reservation) and the receipt worker's late-payment review as the safety net."""
    row = await repo.one(conn, "select checkout_ref from app.dpp_issued_checkout where reservation_id=%s", (str(reservation_id),))
    if not row:
        return "no_checkout"
    try:
        session = await asyncio.to_thread(_provider().expire_checkout, row["checkout_ref"])
    except Exception:
        logger.warning("teacher checkout expiry deferred to Stripe for one reservation")
        return "expiry_deferred"
    return "expired" if session.get("status") == "expired" else "expiry_deferred"


def _answer(reservation_id: str, session: dict, row) -> dict:
    open_session = session.get("status") == "open" and session.get("url")
    return {"reservation_id": reservation_id, "price_ore": row["gross_ore"], "currency": "SEK",
            "checkout_url": session["url"] if open_session else None,
            "state": "waiting_payment" if open_session else "checkout_closed"}
