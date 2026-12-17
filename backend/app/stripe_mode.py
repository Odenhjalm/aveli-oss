from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Any

from . import stripe_client_facade as stripe
from starlette.concurrency import run_in_threadpool

from .config import settings
from .schemas.billing import SubscriptionInterval


class StripeMode(str, Enum):
    test = "test"
    live = "live"


class StripeConfigurationError(RuntimeError):
    """Raised when Stripe env/config cannot be resolved safely."""


@dataclass
class StripeContext:
    secret_key: str
    secret_source: str
    mode: StripeMode


@dataclass
class MembershipPriceConfig:
    price_id: str
    env_var: str
    product_id: str | None


def _normalize_mode(raw: str) -> StripeMode | None:
    value = raw.strip().lower()
    if not value:
        return None
    if value in ("test", "testing", "dev", "development"):
        return StripeMode.test
    if value in ("prod", "production", "live"):
        return StripeMode.live
    return None


def _explicit_mode_from_env() -> StripeMode | None:
    raw = (os.environ.get("STRIPE_KEYSET") or os.environ.get("APP_ENV_MODE") or "").strip()
    if not raw:
        return None
    mode = _normalize_mode(raw)
    if not mode:
        raise StripeConfigurationError("STRIPE_KEYSET/APP_ENV_MODE must be 'test' or 'live'.")
    return mode


def _is_prod_env() -> bool:
    raw = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    )
    return raw.strip().lower() in ("prod", "production", "live")


def _infer_mode_from_keys() -> StripeMode | None:
    env_candidates = [
        ((os.environ.get("STRIPE_SECRET_KEY") or "").strip(), "STRIPE_SECRET_KEY"),
        ((os.environ.get("STRIPE_TEST_SECRET_KEY") or "").strip(), "STRIPE_TEST_SECRET_KEY"),
        ((os.environ.get("STRIPE_LIVE_SECRET_KEY") or "").strip(), "STRIPE_LIVE_SECRET_KEY"),
    ]
    if any(value for value, _ in env_candidates):
        candidates = env_candidates
    else:
        candidates = [
            ((settings.stripe_secret_key or "").strip(), "settings.stripe_secret_key"),
            ((settings.stripe_test_secret_key or "").strip(), "settings.stripe_test_secret_key"),
            ((settings.stripe_live_secret_key or "").strip(), "settings.stripe_live_secret_key"),
        ]
    has_test = False
    has_live = False
    for value, _ in candidates:
        if not value:
            continue
        if value.startswith("sk_test_"):
            has_test = True
        elif value.startswith("sk_live_"):
            has_live = True
        if has_test and has_live:
            return None
    if has_test:
        return StripeMode.test
    if has_live:
        return StripeMode.live
    return None


def _resolve_requested_mode() -> StripeMode:
    explicit_mode = _explicit_mode_from_env()
    if explicit_mode:
        if _is_prod_env() and explicit_mode is StripeMode.test:
            raise StripeConfigurationError(
                "APP_ENV selects production but Stripe is in test mode. Set STRIPE_KEYSET/APP_ENV_MODE=live."
            )
        return explicit_mode
    if _is_prod_env():
        return StripeMode.live
    if os.environ.get("BACKEND_ENV_OVERLAY_FILE"):
        return StripeMode.test
    inferred = _infer_mode_from_keys()
    if inferred:
        return inferred
    return StripeMode.live


def _resolve_secret_key(env_mode: StripeMode) -> tuple[str, str]:
    env_candidates = [
        ((os.environ.get("STRIPE_SECRET_KEY") or "").strip(), "STRIPE_SECRET_KEY"),
        ((os.environ.get("STRIPE_TEST_SECRET_KEY") or "").strip(), "STRIPE_TEST_SECRET_KEY"),
        ((os.environ.get("STRIPE_LIVE_SECRET_KEY") or "").strip(), "STRIPE_LIVE_SECRET_KEY"),
        ((settings.stripe_secret_key or "").strip(), "settings.stripe_secret_key"),
        ((settings.stripe_test_secret_key or "").strip(), "settings.stripe_test_secret_key"),
        ((settings.stripe_live_secret_key or "").strip(), "settings.stripe_live_secret_key"),
    ]

    test_candidates: list[tuple[str, str]] = []
    live_candidates: list[tuple[str, str]] = []

    for value, name in env_candidates:
        if not value:
            continue
        if value.startswith("sk_test_"):
            test_candidates.append((value, name))
        elif value.startswith("sk_live_"):
            live_candidates.append((value, name))
        else:
            raise StripeConfigurationError(f"{name} must start with sk_test_ or sk_live_")

    test_values = {value for value, _ in test_candidates}
    live_values = {value for value, _ in live_candidates}
    if len(test_values) > 1:
        sources = ", ".join(name for _, name in test_candidates)
        raise StripeConfigurationError(f"Conflicting Stripe test keys in {sources}")
    if len(live_values) > 1:
        sources = ", ".join(name for _, name in live_candidates)
        raise StripeConfigurationError(f"Conflicting Stripe live keys in {sources}")

    def pick(
        preferred_order: tuple[str, ...], candidates: list[tuple[str, str]]
    ) -> tuple[str, str] | None:
        for name in preferred_order:
            match = next((pair for pair in candidates if pair[1] == name), None)
            if match:
                return match
        return candidates[0] if candidates else None

    if env_mode is StripeMode.test:
        preferred_test = (
            "STRIPE_TEST_SECRET_KEY",
            "settings.stripe_test_secret_key",
            "STRIPE_SECRET_KEY",
            "settings.stripe_secret_key",
        )
        match = pick(preferred_test, test_candidates)
        if match:
            return match
        if live_candidates:
            raise StripeConfigurationError("Stripe test mode requires a test key. Only live keys are configured.")
    else:
        preferred_live = (
            "STRIPE_SECRET_KEY",
            "settings.stripe_secret_key",
            "STRIPE_LIVE_SECRET_KEY",
            "settings.stripe_live_secret_key",
        )
        match = pick(preferred_live, live_candidates)
        if match:
            return match
        if test_candidates:
            raise StripeConfigurationError("Stripe live mode requires a live key. Only test keys are configured.")

    raise StripeConfigurationError("Missing Stripe key. Set STRIPE_SECRET_KEY.")


def resolve_server_mode() -> StripeMode:
    """The server's Stripe mode (``test`` or ``live``) without resolving a key.

    C5A binds each account to the mode it was created in (C5A-A01); the mode is a
    label the Connect substrate stores, never a credential. STRIPE_KEYSET/APP_ENV_MODE,
    a production APP_ENV or the configured key prefixes decide it, exactly as the
    context resolver does before it looks for a key.
    """
    return _resolve_requested_mode()


def resolve_stripe_context() -> StripeContext:
    env_mode = _resolve_requested_mode()
    secret_key, secret_source = _resolve_secret_key(env_mode)
    if secret_key.startswith("sk_test_"):
        mode = StripeMode.test
    elif secret_key.startswith("sk_live_"):
        mode = StripeMode.live
    else:
        raise StripeConfigurationError(f"{secret_source} must start with sk_test_ or sk_live_")

    if mode is StripeMode.test and env_mode is StripeMode.live:
        raise StripeConfigurationError(
            f"{secret_source} is a test key but Stripe is in live mode"
        )
    if mode is StripeMode.live and env_mode is StripeMode.test:
        raise StripeConfigurationError(
            f"{secret_source} is a live key but Stripe is in test mode"
        )

    return StripeContext(secret_key=secret_key, secret_source=secret_source, mode=mode)


def resolve_membership_price(
    interval: SubscriptionInterval, context: StripeContext
) -> MembershipPriceConfig:
    if context.mode is StripeMode.test:
        product_id = settings.stripe_test_membership_product_id
        if not product_id:
            raise StripeConfigurationError(
                "STRIPE_TEST_MEMBERSHIP_PRODUCT_ID is required in Stripe test mode"
            )
        if interval is SubscriptionInterval.month:
            price_id = settings.stripe_test_membership_price_monthly
            env_var = "STRIPE_TEST_MEMBERSHIP_PRICE_MONTHLY"
        elif interval is SubscriptionInterval.year:
            price_id = settings.stripe_test_membership_price_id_yearly
            env_var = "STRIPE_TEST_MEMBERSHIP_PRICE_ID_YEARLY"
        else:  # pragma: no cover - defensive
            raise StripeConfigurationError(f"Unsupported subscription interval {interval}")
        if not price_id:
            raise StripeConfigurationError(f"{env_var} is required in Stripe test mode")
        return MembershipPriceConfig(price_id=price_id, env_var=env_var, product_id=product_id)

    if interval is SubscriptionInterval.month:
        price_id = settings.stripe_price_monthly
        env_var = "AVELI_PRICE_MONTHLY"
    elif interval is SubscriptionInterval.year:
        price_id = settings.stripe_price_yearly
        env_var = "AVELI_PRICE_YEARLY"
    else:  # pragma: no cover - defensive
        raise StripeConfigurationError(f"Unsupported subscription interval {interval}")

    if not price_id:
        raise StripeConfigurationError(f"{env_var} is required in Stripe live mode")

    return MembershipPriceConfig(
        price_id=price_id,
        env_var=env_var,
        product_id=settings.stripe_membership_product_id,
    )


def resolve_webhook_secret(kind: str, context: StripeContext) -> tuple[str, str]:
    if kind == "sessions":
        env_var = "STRIPE_TEST_SESSIONS_WEBHOOK_SECRET" if context.mode is StripeMode.test else "STRIPE_SESSIONS_WEBHOOK_SECRET"
        secret = os.environ.get(env_var)
    elif kind == "accounts":
        if context.mode is StripeMode.test:
            secret = settings.stripe_test_accounts_webhook_secret
            env_var = "STRIPE_TEST_ACCOUNTS_WEBHOOK_SECRET"
        else:
            secret = settings.stripe_accounts_webhook_secret
            env_var = "STRIPE_ACCOUNTS_WEBHOOK_SECRET"
    elif kind == "billing":
        if context.mode is StripeMode.test:
            secret = settings.stripe_test_webhook_billing_secret
            env_var = "STRIPE_TEST_WEBHOOK_BILLING_SECRET"
        else:
            secret = settings.stripe_billing_webhook_secret or settings.stripe_webhook_secret
            env_var = (
                "STRIPE_BILLING_WEBHOOK_SECRET"
                if settings.stripe_billing_webhook_secret
                else "STRIPE_WEBHOOK_SECRET"
            )
    else:
        if context.mode is StripeMode.test:
            secret = settings.stripe_test_webhook_secret
            env_var = "STRIPE_TEST_WEBHOOK_SECRET"
        else:
            secret = settings.stripe_webhook_secret
            env_var = "STRIPE_WEBHOOK_SECRET"

    if not secret:
        raise StripeConfigurationError(f"{env_var} is required in Stripe {context.mode.value} mode")
    return secret, env_var


async def ensure_price_accessible(
    price_config: MembershipPriceConfig, context: StripeContext
) -> dict[str, Any]:
    def _retrieve() -> dict[str, Any]:
        from . import stripe_account_guard

        return stripe_account_guard.call(context, stripe.Price.retrieve, price_config.price_id)

    try:
        price = await run_in_threadpool(_retrieve)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        if getattr(exc, "code", "") == "resource_missing":
            raise StripeConfigurationError(
                f"{price_config.env_var} ({price_config.price_id}) is unavailable in "
                f"Stripe {context.mode.value} mode ({context.secret_source})"
            ) from exc
        raise StripeConfigurationError(
            f"Stripe rejected price {price_config.price_id} from {price_config.env_var} ({context.mode.value} mode)"
        ) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise StripeConfigurationError(
            f"Could not retrieve Stripe price {price_config.price_id} from {price_config.env_var} "
            f"({context.mode.value} mode)"
        ) from exc

    livemode = price.get("livemode")
    if isinstance(livemode, bool):
        if context.mode is StripeMode.test and livemode:
            raise StripeConfigurationError(
                f"{price_config.env_var} ({price_config.price_id}) references a live price while "
                f"a test key is active ({context.secret_source})"
            )
        if context.mode is StripeMode.live and not livemode:
            raise StripeConfigurationError(
                f"{price_config.env_var} ({price_config.price_id}) references a test price while "
                f"a live key is active ({context.secret_source})"
            )

    product = price.get("product")
    if price_config.product_id and str(product) != price_config.product_id:
        raise StripeConfigurationError(
            f"{price_config.env_var} ({price_config.price_id}) is linked to product {product} "
            f"instead of {price_config.product_id}"
        )

    return price


__all__ = [
    "StripeConfigurationError",
    "StripeContext",
    "StripeMode",
    "MembershipPriceConfig",
    "ensure_price_accessible",
    "resolve_membership_price",
    "resolve_stripe_context",
    "resolve_webhook_secret",
]
