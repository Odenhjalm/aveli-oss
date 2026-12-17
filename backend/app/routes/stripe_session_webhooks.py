
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .. import stripe_client_facade as stripe
from .. import stripe_mode
from ..services import connect_worker, session_stripe_receipts as receipts

router = APIRouter(prefix="/api/stripe", tags=["stripe-session-webhooks"])


@router.post("/sessions/webhook")
async def session_receipt(request: Request):
    try:
        context = stripe_mode.StripeContext("", "sessions", stripe_mode.StripeMode.test)
        secret, _ = stripe_mode.resolve_webhook_secret("sessions", context)
    except stripe_mode.StripeConfigurationError:
        raise HTTPException(503, "Sessionsmottagaren är inte konfigurerad") from None
    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(
            payload, request.headers.get("stripe-signature", ""), secret
        )
        if (
            not isinstance(event.get("id"), str)
            or not event["id"].startswith("evt_")
            or type(event.get("livemode")) is not bool
            or not isinstance(event.get("type"), str)
            or not isinstance(event.get("data", {}).get("object"), dict)
        ):
            raise ValueError()
    except (ValueError, TypeError, KeyError, stripe.error.SignatureVerificationError):
        raise HTTPException(400, "Ogiltig sessionshändelse") from None
    try:
        await run_in_threadpool(receipts.record, event, payload)
    except receipts.Review:
        raise HTTPException(409, "Motstridiga händelseuppgifter") from None
    except Exception:
        raise HTTPException(503, "Händelsen kunde inte journalföras") from None
    connect_worker.wakeup()
    return {"status": "ok"}
