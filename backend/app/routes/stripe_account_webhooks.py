
import hashlib
import logging

from fastapi import APIRouter, HTTPException, Request, status

from .. import stripe_client_facade as stripe
from .. import stripe_mode
from ..db import pool
from ..repositories import connect as repo
from ..services import connect_account_service as connect

router = APIRouter(prefix="/api/stripe", tags=["stripe-account-webhooks"])
logger = logging.getLogger(__name__)
ACCEPTED_EVENT_TYPES = frozenset({"account.updated"})
NOT_LIT_DETAIL = "connect_surface_not_lit"


def _classify(event, server_mode):
    """CONTRACT_DRAFT §4.3: (outcome_class, provider_account_id, mode)."""
    event_type = event.get("type")
    livemode = event.get("livemode")
    data_object = (event.get("data") or {}).get("object") or {}
    account = event.get("account") or (data_object.get("id") if isinstance(data_object, dict) else None)
    mode = "live" if livemode is True else "test" if livemode is False else None
    if event_type not in ACCEPTED_EVENT_TYPES:
        return "ignored_unknown_type", account, mode
    if mode is None or mode != server_mode:
        return "ignored_mode_mismatch", account, mode
    if not isinstance(account, str) or not account.startswith("acct_"):
        return "ignored_unbound_account", account, mode
    return "candidate", account, mode


@router.post("/accounts/webhook", status_code=status.HTTP_200_OK)
async def stripe_account_webhook(request: Request):
    if not connect.ACCOUNT_WEBHOOK_LIT:
        raise HTTPException(status_code=410, detail=NOT_LIT_DETAIL)
    try:
        context = stripe_mode.resolve_stripe_context()
        secret, _ = stripe_mode.resolve_webhook_secret("accounts", context)
    except stripe_mode.StripeConfigurationError:
        logger.warning("connect_account_webhook key_unavailable")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Kontoadressens nyckel saknas") from None
    payload = await request.body()
    signature = request.headers.get("stripe-signature")
    if not signature:
        logger.info("connect_account_webhook rejected class=missing_signature")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe-signatur saknas")
    try:
        event = stripe.Webhook.construct_event(payload=payload.decode("utf-8"), sig_header=signature, secret=secret)
    except (ValueError, UnicodeDecodeError):
        logger.info("connect_account_webhook rejected class=invalid_payload")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ogiltig payload") from None
    except stripe.error.SignatureVerificationError:  # type: ignore[attr-defined]
        logger.info("connect_account_webhook rejected class=invalid_signature")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ogiltig signatur") from None
    event_id = event.get("id") if isinstance(event, dict) else None
    if not isinstance(event_id, str) or not event_id.startswith("evt_"):
        logger.info("connect_account_webhook rejected class=invalid_payload")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ogiltig payload")
    outcome, account, mode = _classify(event, context.mode.value)
    api_version = event.get("api_version") if isinstance(event.get("api_version"), str) else "unknown"
    content_sha256 = hashlib.sha256(payload).hexdigest()
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                if await repo.account_event(conn, event_id) is not None:
                    logger.info("connect_account_webhook outcome=duplicate")
                    return {"status": "ok"}
                journal_class = "ignored"
                if outcome == "candidate":
                    binding = await repo.binding_by_account(conn, account, mode)
                    if binding is None:
                        outcome = "ignored_unbound_account"
                    else:
                        journal_class = "recorded"
                await repo.insert_account_event(
                    conn, event_id=event_id, event_type=str(event.get("type") or "unknown"),
                    provider_account_id=account if isinstance(account, str) else "none",
                    mode=mode or context.mode.value, api_version=api_version,
                    outcome_class=journal_class, content_sha256=content_sha256,
                )
    except Exception as exc:
        logger.warning("connect_account_webhook journal_failed class=%s", type(exc).__name__)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Journalföringen misslyckades") from None
    logger.info("connect_account_webhook outcome=%s", "accepted" if journal_class == "recorded" else outcome)
    if journal_class == "recorded":
        from ..services import connect_worker

        connect_worker.wakeup()
    return {"status": "ok"}
