"""Release a superseded single-course checkout before an overlapping package sale."""

from functools import wraps

from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_client_facade as stripe, stripe_mode
from ..repositories import course_checkout_rights, orders


def proven_expired(order, session, *, live):
    if not (
        session.get("id") == order["session_id"]
        and session.get("object") == "checkout.session"
        and session.get("mode") == "payment"
        and session.get("livemode") is live
        and session.get("status") == "expired"
        and session.get("payment_status") == "unpaid"
        and session.get("client_reference_id") == str(order["id"])
        and session.get("customer")
        and session["customer"] == order["stripe_customer_id"]
        and session.get("amount_total") == order["amount_cents"]
        and session.get("currency") == order["currency"]
    ):
        return False
    intent = session.get("payment_intent")
    return intent is None or (
        isinstance(intent, dict)
        and intent.get("object") == "payment_intent"
        and intent.get("status") == "canceled"
        and intent.get("amount_received") == 0
        and intent.get("customer") == session["customer"]
        and intent.get("livemode") is live
        and intent.get("amount") == order["amount_cents"]
        and intent.get("currency") == order["currency"]
    )


async def release_proven_expired(conflict):
    candidates = await course_checkout_rights.unresolved_courses(
        conflict.user_id, conflict.course_ids
    )
    if not candidates:
        return False
    released = False
    try:
        context = stripe_mode.resolve_stripe_context()
        for order in candidates:
            session = await run_in_threadpool(
                stripe_account_guard.call,
                context,
                stripe.checkout.Session.retrieve,
                order["session_id"],
                expand=["payment_intent"],
            )
            if proven_expired(order, session, live=context.mode.value == "live"):
                released |= await orders.close_expired_course_order(
                    user_id=conflict.user_id,
                    course_id=order["course_id"],
                    order_id=order["id"],
                    session_id=order["session_id"],
                )
    except (stripe.error.StripeError, stripe_mode.StripeConfigurationError):
        pass  # An unavailable provider is never evidence to release an order.
    return released


def recover_before_package_sale(on_refusal):
    """Read Stripe after the refused reservation has rolled back, then retry once."""

    def decorate(operation):
        @wraps(operation)
        async def wrapped(*args, **kwargs):
            try:
                return await operation(*args, **kwargs)
            except course_checkout_rights.PendingSingleCourse as conflict:
                if not await release_proven_expired(conflict):
                    raise on_refusal() from conflict
            try:
                return await operation(*args, **kwargs)
            except course_checkout_rights.PendingSingleCourse as conflict:
                raise on_refusal() from conflict

        return wrapped

    return decorate
