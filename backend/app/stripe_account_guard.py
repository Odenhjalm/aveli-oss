from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import logging
import re
import ssl
import threading
from typing import Any, Callable, TypeVar

import httpx

from .stripe_mode import StripeConfigurationError, StripeContext, StripeMode

EXPECTED_LIVE_ACCOUNT_ID = "acct_fixture_f81a34c1fbce"
_ACCOUNT_URL = "https://api.stripe.com/v1/account"
_MAX_RESPONSE_BYTES = 1_000_000
_MAX_VERIFIED_KEYS = 32
_verified: OrderedDict[tuple[str, str, str], None] = OrderedDict()
_lock = threading.Lock()
_T = TypeVar("_T")
logger = logging.getLogger(__name__)


class StripeAccountVerificationError(StripeConfigurationError):
    """A safe failure before any account-dependent operation reaches Stripe."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(
            "Betalningstjänstens konto kunde inte verifieras. "
            "Ingen ny åtgärd har skickats till Stripe. Försök igen om en stund."
        )


def _retrieve_account_id(secret_key: str) -> str:
    # Use an isolated HTTP client with an explicit key. This preserves the
    # application's existing Stripe SDK/API version and never changes its global
    # key. Neither redirects nor ambient proxy configuration can retarget the key.
    try:
        with httpx.Client(
            timeout=httpx.Timeout(5.0, connect=2.0),
            verify=ssl.create_default_context(),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            with client.stream(
                "GET", _ACCOUNT_URL,
                headers={"Authorization": "Bearer " + secret_key},
            ) as response:
                if response.status_code != 200:
                    raise StripeAccountVerificationError("stripe_account_unverified")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > _MAX_RESPONSE_BYTES:
                        raise StripeAccountVerificationError("stripe_account_unverified")
        account = json.loads(body)
        account_id = account.get("id") if isinstance(account, dict) else None
        if not isinstance(account_id, str) or not re.fullmatch(r"acct_[A-Za-z0-9]+", account_id):
            raise StripeAccountVerificationError("stripe_account_unverified")
        return account_id
    except StripeAccountVerificationError:
        raise
    except Exception:
        # Exception chains can contain HTTP headers or provider response bodies.
        raise StripeAccountVerificationError("stripe_account_unverified") from None


def ensure_expected_account(context: StripeContext) -> str | None:
    key = context.secret_key
    if context.mode is StripeMode.test:
        if not key.startswith("sk_test_"):
            raise StripeAccountVerificationError("stripe_account_mode_mismatch")
        # Existing sandbox integrations remain isolated from the live account pin.
        return None
    if context.mode is not StripeMode.live or not key.startswith("sk_live_"):
        raise StripeAccountVerificationError("stripe_account_mode_mismatch")
    fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
    cache_key = (fingerprint, context.mode.value, EXPECTED_LIVE_ACCOUNT_ID)
    with _lock:
        if cache_key in _verified:
            _verified.move_to_end(cache_key)
            return EXPECTED_LIVE_ACCOUNT_ID
        actual = _retrieve_account_id(key)
        if actual != EXPECTED_LIVE_ACCOUNT_ID:
            logger.error("STRIPE_ACCOUNT_GUARD account_mismatch")
            raise StripeAccountVerificationError("stripe_account_mismatch")
        _verified[cache_key] = None
        if len(_verified) > _MAX_VERIFIED_KEYS:
            _verified.popitem(last=False)
    return EXPECTED_LIVE_ACCOUNT_ID


def call(
    context: StripeContext,
    operation: Callable[..., _T],
    *args: Any,
    **kwargs: Any,
) -> _T:
    """Verify and pin the same key to this particular Stripe SDK operation."""
    snapshot = StripeContext(
        secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode
    )
    supplied_key = kwargs.pop("api_key", snapshot.secret_key)
    if supplied_key != snapshot.secret_key:
        raise StripeAccountVerificationError("stripe_account_key_override")
    # Stripe SDK 5 accepts request headers that override its own Authorization
    # and Stripe-Account headers, even when api_key is pinned explicitly.
    if kwargs.get("headers"):
        raise StripeAccountVerificationError("stripe_account_headers_override")
    routing_scopes = [kwargs]
    for name in ("payment_intent_data", "subscription_data", "invoice_data"):
        if isinstance(kwargs.get(name), dict):
            routing_scopes.append(kwargs[name])
    for scope in routing_scopes:
        if any(scope.get(name) for name in ("stripe_account", "stripe_context", "on_behalf_of", "transfer_data", "destination")):
            raise StripeAccountVerificationError("stripe_account_routing_override")
    ensure_expected_account(snapshot)
    return operation(*args, api_key=snapshot.secret_key, **kwargs)


def warm_account_verification() -> None:
    """Best-effort read only; never change webhooks, readiness or account state."""
    from .stripe_mode import resolve_stripe_context

    try:
        ensure_expected_account(resolve_stripe_context())
    except StripeConfigurationError:
        logger.warning("STRIPE_ACCOUNT_GUARD warmup_unverified")


def read_test_binding_payout(api, binding, payout_id):
    if (binding.get("binding_mode") != "test" or binding.get("origin") != "ja_fact"
            or not re.fullmatch(r"acct_[A-Za-z0-9]+", binding.get("account") or "")
            or not re.fullmatch(r"po_[A-Za-z0-9]+", payout_id)):
        raise StripeAccountVerificationError("stripe_payout_binding_unverified")
    return api.payouts.retrieve(payout_id, options={"stripe_account": binding["account"]})


_TRANSFER_FIELDS = {"amount", "currency", "destination", "transfer_group", "source_transaction", "metadata"}


def create_platform_transfer(context: StripeContext, operation: Callable[..., _T], params: dict, *, idempotency_key: str) -> _T:
    if not isinstance(params, dict) or set(params) != _TRANSFER_FIELDS:
        raise StripeAccountVerificationError("stripe_transfer_fields")
    if (type(params["amount"]) is not int or params["amount"] <= 0 or params["currency"] != "sek"
            or not re.fullmatch(r"acct_[A-Za-z0-9]+", str(params["destination"]))
            or not re.fullmatch(r"dpp-session-[0-9a-f-]{36}", str(params["transfer_group"]))
            or not re.fullmatch(r"(ch|py)_[A-Za-z0-9]+", str(params["source_transaction"]))
            or not isinstance(params["metadata"], dict)
            or set(params["metadata"]) != {"aveli_booking", "aveli_purpose"}
            or params["metadata"]["aveli_purpose"] != "dpp_session_transfer"
            or not re.fullmatch(r"dpp-transfer-[0-9a-f-]{36}", str(idempotency_key))):
        raise StripeAccountVerificationError("stripe_transfer_fields")
    snapshot = StripeContext(secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode)
    ensure_expected_account(snapshot)
    return operation(dict(params), api_key=snapshot.secret_key, idempotency_key=idempotency_key)


def list_platform_transfers(context: StripeContext, operation: Callable[..., _T], transfer_group: str) -> _T:
    if not re.fullmatch(r"dpp-session-[0-9a-f-]{36}", str(transfer_group)):
        raise StripeAccountVerificationError("stripe_transfer_fields")
    snapshot = StripeContext(secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode)
    ensure_expected_account(snapshot)
    return operation({"transfer_group": transfer_group, "limit": 10}, api_key=snapshot.secret_key)


_REVERSAL_FIELDS = {"amount", "metadata"}


def create_transfer_reversal(context: StripeContext, operation: Callable[..., _T], transfer_id: str, params: dict, *,
                             idempotency_key: str) -> _T:
    if (not isinstance(params, dict) or set(params) != _REVERSAL_FIELDS
            or type(params["amount"]) is not int or params["amount"] <= 0
            or not isinstance(params["metadata"], dict)
            or set(params["metadata"]) != {"aveli_booking", "aveli_purpose"}
            or params["metadata"]["aveli_purpose"] != "dpp_session_reversal"
            or not re.fullmatch(r"tr_[A-Za-z0-9]+", str(transfer_id))
            or not re.fullmatch(r"dpp-reversal-[0-9a-f-]{36}", str(idempotency_key))):
        raise StripeAccountVerificationError("stripe_reversal_fields")
    snapshot = StripeContext(secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode)
    ensure_expected_account(snapshot)
    return operation(transfer_id, dict(params), api_key=snapshot.secret_key, idempotency_key=idempotency_key)


def list_transfer_reversals(context: StripeContext, operation: Callable[..., _T], transfer_id: str) -> _T:
    if not re.fullmatch(r"tr_[A-Za-z0-9]+", str(transfer_id)):
        raise StripeAccountVerificationError("stripe_reversal_fields")
    snapshot = StripeContext(secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode)
    ensure_expected_account(snapshot)
    return operation(transfer_id, {"limit": 10}, api_key=snapshot.secret_key)


def list_seller_payouts(context: StripeContext, operation: Callable[..., _T], binding: dict) -> _T:
    if (context.mode is not StripeMode.test or binding.get("mode") != "test"
            or binding.get("closed_at") is not None
            or not re.fullmatch(r"acct_[A-Za-z0-9]+", str(binding.get("provider_account_id") or ""))):
        raise StripeAccountVerificationError("stripe_payout_binding_unverified")
    snapshot = StripeContext(secret_key=context.secret_key, secret_source=context.secret_source, mode=context.mode)
    ensure_expected_account(snapshot)
    return operation({"limit": 10}, api_key=snapshot.secret_key, stripe_account=binding["provider_account_id"])
