
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_mode
from .. import stripe_client_facade as stripe
from ..config import settings

logger = logging.getLogger(__name__)

# C5A §4.1 rows with status beslutad/planbunden, bound verbatim from connect_configuration.
CONFIGURATION_VERSION = "accounts-v1.c5a-4.1.2026-11-02"
CONTROLLER = {
    "stripe_dashboard": {"type": "express"},
    "fees": {"payer": "application"},
    "losses": {"payments": "application"},
    "requirement_collection": "stripe",
}
CAPABILITIES = {"card_payments": {"requested": True}, "transfers": {"requested": True}}
ACCOUNT_LINK_TYPE = "account_onboarding"
ACCOUNT_LINK_COLLECTION_OPTIONS = {"fields": "eventually_due"}
FORBIDDEN_CREATE_FIELDS = ("type", "business_type", "business_profile", "tax_reporting", "tos_acceptance")


@dataclass(frozen=True)
class Leg:

    name: str
    enabled: bool
    source: str
    opens_with: str


EMAIL_PREFILL_LEG = Leg("email_prefill", False, "CONTRACT_DRAFT §4.1 `email`", "C5A-V01 + C5A-V03")
# §4.1 `country`: SE only if P08A shows the account would otherwise get another country.
COUNTRY_SE_LEG = Leg("country_se", False, "CONTRACT_DRAFT §4.1 `country`", "C5A-V01")
# §4.1 `metadata`: the opaque creation ref for reconciliation; personkopplad (C5A-A02).
METADATA_REF_LEG = Leg("metadata_creation_ref", False, "CONTRACT_DRAFT §4.1 `metadata`", "C5A-V01 + C5A-V03")
# §4.1 provider idempotency: only in the form P08A verifies for the locked SDK.
PROVIDER_IDEMPOTENCY_LEG = Leg("provider_idempotency_key", False, "CONTRACT_DRAFT §4.1 idempotens", "C5A-V01")
# §4.5 / C5A-V04: no verified provider source for the tax id status exists; unknown.
TAX_ID_SOURCE_LEG = Leg("tax_id_verification_source", False, "CONTRACT_DRAFT §4.5", "C5A-V04 (P08B, P13B)")
# C5A-V07: no verified closure primitive; no closure is ever executed here.
CLOSURE_PRIMITIVE_LEG = Leg("closure_primitive", False, "C5A-R15 / C5A-V07", "C5A-V07 (P08A, P13A)")
LEGS = (EMAIL_PREFILL_LEG, COUNTRY_SE_LEG, METADATA_REF_LEG, PROVIDER_IDEMPOTENCY_LEG, TAX_ID_SOURCE_LEG, CLOSURE_PRIMITIVE_LEG)

TAX_SOURCE_UNVERIFIED_REF = uuid5(NAMESPACE_URL, "aveli:connect:tax-id-source:unverified:C5A-V04")
METADATA_KEY = "aveli_creation_ref"
RETURN_PATH = "/pro/account-step/{context}/{context_ref}"
PROBE_RETURN_PATH = "/"
MAX_SEARCH_PAGES = 20
_PROVIDER_TIMEOUT_SECONDS = 20.0

CONTEXT_PATHS = {"final_exam_result": "result", "requirements_view": "requirements", "diploma_view": "diploma_view"}


def leg_report() -> list[dict[str, Any]]:
    return [{"leg": leg.name, "enabled": leg.enabled, "source": leg.source, "opens_with": leg.opens_with} for leg in LEGS]


def server_mode() -> str:
    return stripe_mode.resolve_server_mode().value


def create_account_payload(*, creation_metadata_ref: str | None = None, email: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"controller": CONTROLLER, "capabilities": CAPABILITIES}
    if email is not None:
        payload["email"] = email
    if METADATA_REF_LEG.enabled and creation_metadata_ref:
        payload["metadata"] = {METADATA_KEY: str(creation_metadata_ref)}
    if COUNTRY_SE_LEG.enabled:
        payload["country"] = "SE"
    assert_create_payload(payload)
    return payload


def assert_create_payload(payload: dict[str, Any]) -> None:
    for name in FORBIDDEN_CREATE_FIELDS:
        if name in payload:
            raise ValueError("forbidden_create_field")
    if "email" in payload and not EMAIL_PREFILL_LEG.enabled:
        raise ValueError("email_leg_disabled")
    if payload.get("controller") != CONTROLLER or payload.get("capabilities") != CAPABILITIES:
        raise ValueError("decided_configuration_required")


def _base_url() -> str:
    base = (settings.frontend_base_url or "").rstrip("/")
    if not base:
        raise ProviderUnavailable("frontend_base_url_unset")
    return base


def return_urls(context: str, context_ref: str) -> dict[str, str]:
    if context == "teacher_settings":
        base = _base_url()
        return {"return_url": base + "/settings?connectOutcome=return",
                "refresh_url": base + "/settings?connectOutcome=refresh"}
    if context not in CONTEXT_PATHS:
        raise ValueError("unknown_context")
    path = RETURN_PATH.format(context=CONTEXT_PATHS[context], context_ref=str(context_ref))
    base = _base_url()
    return {"return_url": base + path + "?outcome=return", "refresh_url": base + path + "?outcome=refresh"}


def probe_return_urls() -> dict[str, str]:
    base = _base_url()
    return {"return_url": base + PROBE_RETURN_PATH, "refresh_url": base + PROBE_RETURN_PATH}


def account_link_payload(provider_account_id: str, urls: dict[str, str]) -> dict[str, Any]:
    return {
        "account": provider_account_id,
        "type": ACCOUNT_LINK_TYPE,
        "collection_options": dict(ACCOUNT_LINK_COLLECTION_OPTIONS),
        "refresh_url": urls["refresh_url"],
        "return_url": urls["return_url"],
    }


# --- readiness derivation (CONTRACT_DRAFT §4.4, field mapping a draft until C5A-V01) ---------------

_CAPABILITY_STATUSES = ("unrequested", "pending", "active", "inactive")
_READINESS_CLASSES = ("unknown", "pending", "ready", "restricted")
STEP_CLASSES = ("unknown", "onboarding_required", "action_required", "restricted", "verification_pending", "ready")


def _capability_status(value: Any) -> str:
    status = value.get("status") if isinstance(value, dict) else value
    return status if isinstance(status, str) and status in _CAPABILITY_STATUSES else "unknown"


def minimized_facts(account: Any) -> dict[str, Any]:
    """The minimized provider facts C5A-A05 names, derived from one account read.

    Nothing personal is kept: capability statuses, the count and class of outstanding
    requirements and whether a disabled reason exists. Unrecognized shapes are unknown.
    """
    if not isinstance(account, dict):
        return _unknown_facts()
    capabilities = account.get("capabilities") or {}
    requirements = account.get("requirements") or {}
    if not isinstance(capabilities, dict) or not isinstance(requirements, dict):
        return _unknown_facts()
    card = _capability_status(capabilities.get("card_payments"))
    transfers = _capability_status(capabilities.get("transfers"))
    # Accounts v1 permits null lists. A missing or malformed field is an unknown shape.
    fields = ("currently_due", "past_due", "eventually_due", "pending_verification")
    if any(field not in requirements or not isinstance(requirements[field], (list, type(None))) for field in fields):
        return _unknown_facts()
    currently, past, eventually, pending_verification = (requirements[field] or [] for field in fields)
    disabled = bool(requirements.get("disabled_reason"))
    due_count = len(currently) + len(past)
    if past:
        requirements_class = "past_due"
    elif currently:
        requirements_class = "currently_due"
    elif eventually:
        requirements_class = "eventually_due"
    else:
        requirements_class = "none"
    details_submitted = account.get("details_submitted")
    charges = account.get("charges_enabled")
    payouts = account.get("payouts_enabled")
    if "unknown" in (card, transfers) or not isinstance(details_submitted, bool):
        readiness = "unknown"
    elif not details_submitted or due_count:
        readiness = "pending"
    elif disabled:
        readiness = "restricted"
    elif pending_verification or "pending" in (card, transfers):
        readiness = "pending"
    elif card == transfers == "active" and charges is True and payouts is True:
        readiness = "ready"
    else:
        readiness = "unknown"
    return {
        "readiness_class": readiness,
        "card_payments_status": card,
        "transfers_status": transfers,
        "requirements_due_count": due_count,
        "requirements_class": requirements_class,
        "has_disabled_reason": disabled,
        # Not stored (C5A-A05): used only to pick the fine class at read time.
        "details_submitted": details_submitted,
        "pending_verification_count": len(pending_verification),
    }


def _unknown_facts() -> dict[str, Any]:
    return {"readiness_class": "unknown", "card_payments_status": "unknown", "transfers_status": "unknown",
            "requirements_due_count": 0, "requirements_class": "unknown", "has_disabled_reason": False,
            "details_submitted": None, "pending_verification_count": 0}


def step_class(facts: dict[str, Any]) -> str:
    readiness = facts.get("readiness_class")
    if readiness not in _READINESS_CLASSES or readiness == "unknown":
        return "unknown"
    if facts.get("details_submitted") is False:
        return "onboarding_required"
    if readiness in ("ready", "restricted"):
        return readiness
    if int(facts.get("requirements_due_count") or 0) > 0:
        statuses = (facts.get("card_payments_status"), facts.get("transfers_status"))
        if any(s in ("pending", "active") for s in statuses) or facts.get("details_submitted") is True:
            return "action_required"
        return "onboarding_required"
    return "verification_pending"


def gate_term(facts: dict[str, Any]) -> str:
    return {"ready": "ready", "restricted": "restricted", "unknown": "unknown"}.get(step_class(facts), "pending")


# --- the provider boundary ----------------------------------------------------------------------

class ProviderUnavailable(RuntimeError):
    """Stripe could not be reached, answered unusably, or is not configured: no write anywhere."""


class ProviderRefused(RuntimeError):
    """A definitive provider refusal of a create or link request (retry per schedule)."""


@dataclass
class CreateOutcome:
    kind: str                      # "created" | "failed" | "unknown"
    account_id: str | None = None
    account: dict[str, Any] | None = None
    error_class: str | None = None


@dataclass
class ReadOutcome:
    kind: str                      # "found" | "absent" | "unknown"
    account: dict[str, Any] | None = None
    read_started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _context() -> stripe_mode.StripeContext:
    try:
        return stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise ProviderUnavailable(type(exc).__name__) from None


def _is_missing(exc: Exception) -> bool:
    return isinstance(exc, stripe.error.InvalidRequestError) and getattr(exc, "code", "") in ("resource_missing", "account_invalid")


class StripeAccountsProvider:
    """Accounts v1 through the account guard; a thread per call, no routing override."""

    async def create_account(self, payload: dict[str, Any], *, idempotency_key: str | None = None) -> CreateOutcome:
        assert_create_payload(payload)
        context = _context()
        options = dict(payload)
        if PROVIDER_IDEMPOTENCY_LEG.enabled and idempotency_key:
            options["idempotency_key"] = idempotency_key
        try:
            account = await run_in_threadpool(stripe_account_guard.call, context, stripe.Account.create, **options)
        except stripe_account_guard.StripeAccountVerificationError as exc:
            return CreateOutcome("failed", error_class=exc.code)
        except stripe.error.StripeError as exc:
            # Only a definitive client rejection proves the operation made no account.
            # An idempotency conflict can accompany another in-flight request.
            definitive = getattr(exc, "http_status", None) in (400, 401, 403, 404, 422)
            kind = "failed" if definitive and not isinstance(exc, stripe.error.IdempotencyError) else "unknown"
            return CreateOutcome(kind, error_class=type(exc).__name__)
        account_id = account.get("id") if isinstance(account, dict) else None
        if not isinstance(account_id, str) or not account_id.startswith("acct_"):
            return CreateOutcome("unknown", error_class="account_id_unreadable")
        return CreateOutcome("created", account_id=account_id, account=account)

    async def create_link(self, payload: dict[str, Any]) -> str:
        context = _context()
        try:
            link = await run_in_threadpool(stripe_account_guard.call, context, stripe.AccountLink.create, **payload)
        except Exception as exc:  # the address or the error never leaves this boundary
            raise ProviderUnavailable(type(exc).__name__) from None
        url = link.get("url") if isinstance(link, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ProviderUnavailable("link_unreadable")
        return url

    async def retrieve_account(self, provider_account_id: str) -> ReadOutcome:
        context = _context()
        started = datetime.now(timezone.utc)
        try:
            account = await run_in_threadpool(stripe_account_guard.call, context, stripe.Account.retrieve, provider_account_id)
        except Exception as exc:
            if _is_missing(exc):
                return ReadOutcome("absent", read_started_at=started)
            return ReadOutcome("unknown", read_started_at=started)
        return ReadOutcome("found", account=account if isinstance(account, dict) else None, read_started_at=started)

    async def find_by_creation_ref(self, metadata_ref: str) -> tuple[str, str | None]:
        """("found", account_id) | ("absent", None) | ("undetermined", None); only with the metadata leg."""
        if not METADATA_REF_LEG.enabled:
            return ("undetermined", None)
        context = _context()
        def search(page):
            match = None
            for count, account in enumerate(page.auto_paging_iter(), start=1):
                if count > MAX_SEARCH_PAGES * 100 or not isinstance(account, dict):
                    return ("undetermined", None)
                fields = account.get("metadata")
                if not isinstance(fields, dict):
                    return ("undetermined", None)
                if fields.get(METADATA_KEY) == str(metadata_ref):
                    account_id = account.get("id")
                    if match is not None or not isinstance(account_id, str) or not account_id.startswith("acct_"):
                        return ("undetermined", None)
                    match = account_id
            return ("found", match) if match else ("absent", None)

        try:
            page = await run_in_threadpool(stripe_account_guard.call, context, stripe.Account.list, limit=100)
            # Subsequent pages also perform blocking SDK calls.
            return await run_in_threadpool(search, page)
        except Exception:
            return ("undetermined", None)


PROVIDER: Any = StripeAccountsProvider()


def tax_id_status(binding_id: str | None = None) -> dict[str, Any]:
    del binding_id
    if not TAX_ID_SOURCE_LEG.enabled:
        return {"value": "unknown", "source_ref": str(TAX_SOURCE_UNVERIFIED_REF), "observed_at": datetime.now(timezone.utc)}
    raise ProviderUnavailable("tax_id_source_not_bound")


def monotonic() -> float:
    return time.monotonic()
