
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


ORDINARY_CHECKOUT_STRIPE_REQUEST_API_VERSION = "2025-08-27.basil"
# Interpreter support is independent of the version selected for a later request.
_BASIL_CREATION_EVIDENCE_API_VERSION = "2025-08-27.basil"


class Compatibility(str, Enum):
    COMPATIBLE = "COMPATIBLE"
    INCOMPATIBLE = "INCOMPATIBLE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Comparison:
    result: Compatibility
    reason: str
    differences: tuple[str, ...] = ()


@dataclass(frozen=True)
class PriceComponent:
    kind: str
    price_id: str
    currency: str
    amount_minor: int
    quantity: int
    interval: str
    interval_count: int


@dataclass(frozen=True)
class Timing:
    kind: str
    reference: str
    duration_days: int
    at: str | None


@dataclass(frozen=True)
class Trial:
    kind: str
    reference: str
    duration_days: int
    ends_at: str | None


@dataclass(frozen=True)
class PaidTime:
    kind: str
    ends_at: str | None
    evidence_reference: str | None


@dataclass(frozen=True)
class CommercialTerms:
    product_key: str
    runtime_channel: str
    provider: str
    provider_mode: str
    components: tuple[PriceComponent, ...]
    payment_mode: str
    payment_method_collection: str
    payment_start: Timing
    trial: Trial
    already_paid_time: PaidTime
    adjustments: tuple[str, ...]


@dataclass(frozen=True)
class CreationBinding:
    subject_id: str
    attempt_id: str
    order_id: str
    customer_id: str
    session_id: str | None
    request_id: str
    idempotency_key_hash: str


@dataclass(frozen=True)
class ConfirmedCreation:
    binding: CreationBinding
    terms: CommercialTerms
    requested_at: str
    confirmed_at: str
    provider_created_at: str
    provenance: str
    request_digest: str


@dataclass(frozen=True)
class NonPayableObservation:
    observation_id: str
    operation_id: str
    subject_id: str
    attempt_id: str
    order_id: str
    session_id: str
    customer_id: str
    provider: str
    provider_mode: str
    observed_at: str
    provenance: str
    guarantee_reference: str
    terminal_state: str
    unpaid_verified: bool
    non_payable_verified: bool
    payment_conflict: bool


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing text evidence")
    return value.strip()


def _integer(value: Any, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError("invalid integer evidence")
    return value


def utc_timestamp(value: Any) -> str:
    value = _text(value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp requires timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _optional_time(value: Any) -> str | None:
    return None if value is None else utc_timestamp(value)


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("missing structured evidence")
    return value


def normalize_terms(value: Any) -> CommercialTerms:
    data = _mapping(value)
    components = data["components"]
    if not isinstance(components, (list, tuple)) or not components:
        raise ValueError("missing price components")
    prices: list[PriceComponent] = []
    for raw in components:
        item = _mapping(raw)
        kind = _text(item["kind"])
        interval = _text(item["interval"])
        count = _integer(item["interval_count"])
        if kind == "recurring":
            if interval not in {"month", "year"} or count < 1:
                raise ValueError("unsupported recurring period")
        elif kind != "one_time" or interval != "not_applicable" or count != 0:
            raise ValueError("unsupported component")
        currency = _text(item["currency"]).lower()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("invalid currency")
        prices.append(
            PriceComponent(
                kind,
                _text(item["price_id"]),
                currency,
                _integer(item["amount_minor"]),
                _integer(item["quantity"], 1),
                interval,
                count,
            )
        )
    start = _mapping(data["payment_start"])
    timing = Timing(
        _text(start["kind"]),
        _text(start["reference"]),
        _integer(start["duration_days"]),
        _optional_time(start["at"]),
    )
    if timing.kind not in {"immediate", "deferred"}:
        raise ValueError("unknown payment timing")
    if timing.kind == "immediate" and (timing.duration_days or timing.at is not None):
        raise ValueError("contradictory immediate timing")
    if timing.reference not in {
        "checkout_completion",
        "subscription_created",
        "already_paid_time_end",
        "absolute_boundary",
    }:
        raise ValueError("unknown timing reference")
    if timing.kind == "deferred" and not timing.duration_days and timing.at is None:
        raise ValueError("unresolved deferred timing")
    raw_trial = _mapping(data["trial"])
    trial = Trial(
        _text(raw_trial["kind"]),
        _text(raw_trial["reference"]),
        _integer(raw_trial["duration_days"]),
        _optional_time(raw_trial["ends_at"]),
    )
    if trial.kind == "none":
        if trial.reference != "not_applicable" or trial.duration_days or trial.ends_at:
            raise ValueError("contradictory no-trial evidence")
    elif trial.kind == "duration":
        if (
            trial.duration_days < 1
            or trial.reference != "subscription_created"
            or trial.ends_at is not None
        ):
            raise ValueError("invalid trial duration")
    elif trial.kind != "absolute" or trial.ends_at is None:
        raise ValueError("unknown trial semantics")
    elif (
        trial.reference != "absolute_boundary"
        or trial.duration_days != 0
        or timing.reference != "absolute_boundary"
        or timing.duration_days != 0
        or timing.at != trial.ends_at
    ):
        raise ValueError("contradictory absolute trial boundary")
    if trial.kind != "none" and timing.kind != "deferred":
        raise ValueError("trial contradicts immediate payment")
    if trial.kind == "duration" and (
        timing.duration_days != trial.duration_days
        or timing.reference != trial.reference
        or timing.at is not None
    ):
        raise ValueError("trial and payment start contradict each other")
    raw_paid = _mapping(data["already_paid_time"])
    paid = PaidTime(
        _text(raw_paid["kind"]),
        _optional_time(raw_paid["ends_at"]),
        raw_paid["evidence_reference"],
    )
    if paid.kind == "not_applicable":
        if paid.ends_at is not None or paid.evidence_reference is not None:
            raise ValueError("contradictory paid-time evidence")
    elif (
        paid.kind != "verified"
        or paid.ends_at is None
        or not _text(paid.evidence_reference)
    ):
        raise ValueError("unknown paid-time evidence")
    if (
        trial.kind == "none"
        and timing.kind == "deferred"
        and (
            paid.kind != "verified"
            or timing.reference != "already_paid_time_end"
            or timing.at != paid.ends_at
            or timing.duration_days != 0
        )
    ):
        raise ValueError("deferred no-trial payment requires verified paid time")
    adjustments = data["adjustments"]
    if not isinstance(adjustments, (list, tuple)):
        raise ValueError("unknown price adjustments")
    mode = _text(data["provider_mode"])
    if mode not in {"test", "live"}:
        raise ValueError("unknown provider environment")
    payment_mode = _text(data["payment_mode"])
    method_collection = _text(data["payment_method_collection"])
    if payment_mode not in {"subscription", "payment", "setup"}:
        raise ValueError("unknown payment mode")
    if method_collection not in {"always", "if_required"}:
        raise ValueError("unknown payment method collection")
    return CommercialTerms(
        _text(data["product_key"]),
        _text(data["runtime_channel"]),
        _text(data["provider"]),
        mode,
        tuple(
            sorted(
                prices, key=lambda p: (p.kind, p.price_id, p.interval, p.amount_minor)
            )
        ),
        payment_mode,
        method_collection,
        timing,
        trial,
        paid,
        tuple(sorted(_text(x) for x in adjustments)),
    )


def ordinary_membership_amount_minor(interval: str) -> int:
    if interval not in {"month", "year"}:
        raise ValueError("unsupported ordinary membership interval")
    return 13000 if interval == "month" else 130000


def ordinary_requested_terms(
    *, interval: str, price_id: str, provider_mode: str
) -> CommercialTerms:
    if interval not in {"month", "year"} or provider_mode not in {"test", "live"}:
        raise ValueError("unsupported ordinary purchase context")
    return CommercialTerms(
        "ordinary_membership",
        "ordinary_self_signup",
        "stripe",
        provider_mode,
        (
            PriceComponent(
                "recurring",
                _text(price_id),
                "sek",
                ordinary_membership_amount_minor(interval),
                1,
                interval,
                1,
            ),
        ),
        "subscription",
        "always",
        Timing("immediate", "checkout_completion", 0, None),
        Trial("none", "not_applicable", 0, None),
        PaidTime("not_applicable", None, None),
        (),
    )


def evidence_digest(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
    ).hexdigest()


def terms_payload(terms: CommercialTerms) -> dict[str, Any]:
    # JSON round trip makes the representation stable across database storage.
    return json.loads(json.dumps(asdict(terms)))


def basil_creation_profile(request: Mapping[str, Any], session: Mapping[str, Any]) -> CommercialTerms | None:
    """Resolve created terms from a bound Basil request and its expanded response.

    Request omissions resolve only documented creation configuration. Observed
    prices, discounts and tax are never filled from the desired purchase. Invoice
    credits and future settlement do not change this created-terms boundary.
    """
    try:
        if (
            type(request["version"]) is not int
            or request["version"] != 1
            or request["provenance"] != "backend_creation_request"
            or request["stripe_request_api_version"] != _BASIL_CREATION_EVIDENCE_API_VERSION
        ):
            return None
        binding = _mapping(request["binding"])
        for name in ("subject_id", "attempt_id", "order_id", "customer_id", "request_id", "idempotency_key_hash"):
            _text(binding[name])
        if binding["request_id"] != binding["attempt_id"] or binding["session_id"] is not None:
            return None
        params = _mapping(request["accepted_parameters"])
        if set(params) != {
            "mode",
            "customer",
            "line_items",
            "ui_mode",
            "payment_method_collection",
            "subscription_data",
            "expand",
        }:
            return None
        if (
            params["mode"] != "subscription"
            or params["ui_mode"] != "embedded"
            or params["customer"] != binding["customer_id"]
            or params["payment_method_collection"] != "always"
            or params["expand"] not in (
                ["line_items", "customer"],
                [
                    "line_items",
                    "customer",
                    "line_items.data.discounts",
                    "line_items.data.taxes",
                ],
            )
        ):
            return None
        intended = normalize_terms(request["terms"])
        if (
            intended.product_key != "ordinary_membership"
            or intended.runtime_channel != "ordinary_self_signup"
            or intended.provider != "stripe"
        ):
            return None
        subscription = _mapping(params["subscription_data"])
        if set(subscription) - {"metadata", "trial_period_days", "trial_settings"}:
            return None
        if "metadata" in subscription and not isinstance(subscription["metadata"], Mapping):
            return None
        if "trial_period_days" in subscription:
            days = _integer(subscription["trial_period_days"], 1)
            if days != 30 or subscription.get("trial_settings") != {
                "end_behavior": {"missing_payment_method": "cancel"}
            }:
                return None
            trial = Trial("duration", "subscription_created", days, None)
            start = Timing("deferred", "subscription_created", days, None)
        else:
            if "trial_settings" in subscription:
                return None
            trial = Trial("none", "not_applicable", 0, None)
            start = Timing("immediate", "checkout_completion", 0, None)
        customer = _mapping(session["customer"])
        expected_live = intended.provider_mode == "live"
        if (
            session["object"] != "checkout.session"
            or not _text(session["id"])
            or session["mode"] != "subscription"
            or session["livemode"] is not expected_live
            or session["payment_method_collection"] != "always"
            or customer["object"] != "customer"
            or customer["id"] != binding["customer_id"]
            or customer["livemode"] is not expected_live
            or customer.get("deleted") is True
            or customer["discount"] is not None
        ):
            return None
        metadata = _mapping(session["metadata"])
        if any(
            metadata[key] != binding[field]
            for key, field in (
                ("user_id", "subject_id"),
                ("checkout_attempt_id", "attempt_id"),
                ("order_id", "order_id"),
            )
        ):
            return None
        if session["discounts"] not in (None, []) or (
            session["allow_promotion_codes"] is not None and session["allow_promotion_codes"] is not False
        ):
            return None
        tax = _mapping(session["automatic_tax"])
        if tax["enabled"] is not False or tax["status"] is not None:
            return None
        rows = _mapping(session["line_items"])
        if (
            rows["object"] != "list"
            or rows["has_more"] is not False
            or not isinstance(rows["data"], list)
            or len(rows["data"]) != 1
        ):
            return None
        line = _mapping(rows["data"][0])
        price = _mapping(line["price"])
        recurring = _mapping(price["recurring"])
        if (
            price["object"] != "price"
            or price["type"] != "recurring"
            or price["billing_scheme"] != "per_unit"
            or recurring["usage_type"] != "licensed"
            or price["custom_unit_amount"] is not None
            or price["transform_quantity"] is not None
            or price["tiers_mode"] is not None
            or price["livemode"] is not expected_live
            or price["tax_behavior"] not in {"inclusive", "exclusive", "unspecified"}
        ):
            return None
        amount = _integer(price["unit_amount"])
        if "unit_amount_decimal" in price and price["unit_amount_decimal"] != str(amount):
            return None
        currency = _text(price["currency"])
        interval = _text(recurring["interval"])
        count = _integer(recurring["interval_count"], 1)
        quantity = _integer(line["quantity"], 1)
        if quantity != 1 or interval not in {"month", "year"} or count != 1:
            return None
        requested_lines = params["line_items"]
        if (
            not isinstance(requested_lines, list)
            or len(requested_lines) != 1
            or not isinstance(requested_lines[0], Mapping)
            or type(requested_lines[0].get("quantity")) is not int
            or requested_lines != [{"price": price["id"], "quantity": quantity}]
        ):
            return None
        if line["currency"] != currency or session["currency"] != currency:
            return None
        if line["discounts"] != [] or line["taxes"] != []:
            return None
        if _integer(line["amount_discount"]) != 0 or _integer(line["amount_tax"]) != 0:
            return None
        totals = _mapping(session["total_details"])
        if any(_integer(totals[field]) != 0 for field in ("amount_discount", "amount_tax", "amount_shipping")):
            return None
        if "breakdown" in totals and totals["breakdown"] != {"discounts": [], "taxes": []}:
            return None
        # These are already represented creation adjustments, not hypothetical
        # future invoice credits. The ordinary interpreter does not model them.
        if any(
            session.get(field) is not None for field in ("shipping_cost", "currency_conversion", "presentment_details")
        ):
            return None
        if session.get("optional_items") not in (None, []):
            return None
        subtotal, total = _integer(line["amount_subtotal"]), _integer(line["amount_total"])
        if (
            subtotal != total
            or _integer(session["amount_subtotal"]) != subtotal
            or _integer(session["amount_total"]) != total
        ):
            return None
        # A trial can show no amount due at Checkout; the recurring Price is
        # still its full contractual amount. Neither form proves settlement.
        supported_totals = {amount * quantity} if trial.kind == "none" else {0, amount * quantity}
        if subtotal not in supported_totals:
            return None
        actual = CommercialTerms(
            intended.product_key,
            intended.runtime_channel,
            intended.provider,
            intended.provider_mode,
            (PriceComponent("recurring", _text(price["id"]), currency, amount, quantity, interval, count),),
            "subscription",
            "always",
            start,
            trial,
            PaidTime("not_applicable", None, None),
            (),
        )
        if actual != intended:
            return None
        return normalize_terms(terms_payload(actual))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def basil_creation_confirmation(request: Mapping[str, Any], session: Mapping[str, Any]) -> dict[str, Any]:
    """Keep observed response and semantic derivation separate and immutable."""
    observed_fields = (
        "id",
        "object",
        "customer",
        "mode",
        "livemode",
        "metadata",
        "created",
        "currency",
        "payment_method_collection",
        "line_items",
        "discounts",
        "allow_promotion_codes",
        "automatic_tax",
        "amount_subtotal",
        "amount_total",
        "total_details",
        "adaptive_pricing",
        "shipping_cost",
        "currency_conversion",
        "presentment_details",
        "optional_items",
        "status",
        "payment_status",
        "subscription",
        "payment_intent",
    )
    observed = deepcopy({name: session[name] for name in observed_fields if name in session})
    actual = basil_creation_profile(request, observed)
    created = session.get("created")
    now = datetime.now(timezone.utc)
    provider_created_at = None
    try:
        requested_at = datetime.fromisoformat(utc_timestamp(request["recorded_at"]))
        if type(created) is int and int(requested_at.timestamp()) <= created <= int(now.timestamp()):
            provider_created_at = datetime.fromtimestamp(created, timezone.utc).isoformat()
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return {
        "version": 1,
        "provenance": "provider_creation_response",
        "stripe_request_api_version": request.get("stripe_request_api_version"),
        "binding": {**request["binding"], "session_id": session.get("id")},
        "recorded_at": now.isoformat(),
        "provider_created_at": provider_created_at,
        "evidence_reference": session.get("id"),
        "request_digest": evidence_digest(request),
        "observed": observed,
        "derivation": {
            "version": 1,
            "rule": "basil_ordinary_creation_v1",
            "trial": "accepted_subscription_parameters",
            "billing_start": "configured_not_settled",
        },
        "terms": terms_payload(actual) if actual is not None else None,
        "defaults_resolved": actual is not None and provider_created_at is not None,
    }


def interpret_creation(attempt: Mapping[str, Any], order: Mapping[str, Any]) -> ConfirmedCreation | None:
    try:
        metadata = _mapping(attempt["metadata"])
        if metadata.get("gm7_reconciliation_required"):
            return None
        request = _mapping(metadata["gm7_creation_request"])
        confirmation = _mapping(metadata["gm7_creation_confirmation"])
        if type(request["version"]) is not int or request["version"] != 1:
            return None
        if type(confirmation["version"]) is not int or confirmation["version"] != 1:
            return None
        request_api_version = request.get("stripe_request_api_version")
        confirmation_api_version = confirmation.get("stripe_request_api_version")
        if (
            type(request_api_version) is not str
            or request_api_version != _BASIL_CREATION_EVIDENCE_API_VERSION
            or type(confirmation_api_version) is not str
            or confirmation_api_version != request_api_version
        ):
            return None
        if request["provenance"] != "backend_creation_request":
            return None
        if confirmation["provenance"] not in {
            "provider_creation_response",
            "provider_creation_verification",
        }:
            return None
        if confirmation["defaults_resolved"] is not True:
            return None
        if confirmation["provenance"] == "provider_creation_response":
            observed = _mapping(confirmation["observed"])
            resolved = basil_creation_profile(request, observed)
            if resolved is None or terms_payload(resolved) != confirmation["terms"]:
                return None
            if (
                observed["id"] != confirmation["binding"]["session_id"]
                or confirmation["evidence_reference"] != observed["id"]
                or type(observed["created"]) is not int
                or datetime.fromisoformat(utc_timestamp(confirmation["provider_created_at"])).timestamp()
                != observed["created"]
            ):
                return None
        _text(confirmation["evidence_reference"])
        if confirmation["request_digest"] != evidence_digest(request):
            return None
        rb = _mapping(request["binding"])
        cb = _mapping(confirmation["binding"])
        for key in (
            "subject_id",
            "attempt_id",
            "order_id",
            "customer_id",
            "request_id",
            "idempotency_key_hash",
        ):
            if _text(rb[key]) != _text(cb[key]):
                return None
        expected = {
            "subject_id": str(attempt["user_id"]),
            "attempt_id": str(attempt["id"]),
            "order_id": str(attempt["order_id"]),
            "customer_id": str(attempt["stripe_customer_id"]),
            "session_id": str(attempt["stripe_checkout_id"]),
            "idempotency_key_hash": str(attempt["provider_idempotency_key_hash"]),
        }
        if any(_text(cb[key]) != _text(value) for key, value in expected.items()):
            return None
        if cb["request_id"] != expected["attempt_id"]:
            return None
        if metadata.get("gm7_request_id", cb["request_id"]) != cb["request_id"]:
            return None
        if (
            str(order["id"]) != expected["order_id"]
            or str(order["user_id"]) != expected["subject_id"]
            or order.get("stripe_customer_id") != expected["customer_id"]
            or order.get("stripe_checkout_id") != expected["session_id"]
        ):
            return None
        terms = normalize_terms(confirmation["terms"])
        recurring = [p for p in terms.components if p.kind == "recurring"]
        if len(recurring) != 1 or len(terms.components) != 1:
            return None  # No ordinary adjustment/composite authority is invented.
        if (
            _integer(order["amount_cents"]) != recurring[0].amount_minor * recurring[0].quantity
            or _text(order["currency"]).lower() != recurring[0].currency
        ):
            return None
        if (
            terms.product_key != attempt["product_key"]
            or terms.runtime_channel != attempt["runtime_channel"]
            or terms.provider != attempt["provider"]
            or terms.provider_mode != metadata["stripe_mode"]
            or not any(p.kind == "recurring" and p.interval == attempt["interval"] for p in terms.components)
        ):
            return None
        # A verification can resolve unknown defaults, but cannot silently change
        # the explicitly supplied request's price or trial into desired terms.
        intended = normalize_terms(request["terms"])
        if intended != terms:
            return None
        observations = metadata.get("gm7_provider_observations")
        if observations is not None:
            observations = _mapping(observations)
            if type(observations.get("version")) is not int or observations["version"] != 1:
                return None
            if not isinstance(observations.get("items"), list):
                return None
            for observation in observations["items"]:
                observation = _mapping(observation)
                if "terms" in observation and normalize_terms(observation["terms"]) != terms:
                    return None
        requested_at = utc_timestamp(request["recorded_at"])
        confirmed_at = utc_timestamp(confirmation["recorded_at"])
        created_at = utc_timestamp(confirmation["provider_created_at"])
        if (
            datetime.fromisoformat(confirmed_at) < datetime.fromisoformat(requested_at)
            or datetime.fromisoformat(confirmed_at) < datetime.fromisoformat(created_at)
            or int(datetime.fromisoformat(created_at).timestamp())
            < int(datetime.fromisoformat(requested_at).timestamp())
        ):
            return None
        binding = CreationBinding(**{key: cb[key] for key in CreationBinding.__dataclass_fields__})
        return ConfirmedCreation(
            binding,
            terms,
            requested_at,
            confirmed_at,
            created_at,
            confirmation["provenance"],
            confirmation["request_digest"],
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def compare_checkout(
    *,
    requested: CommercialTerms | None,
    attempt: Mapping[str, Any],
    order: Mapping[str, Any] | None,
) -> Comparison:
    if requested is None:
        return Comparison(Compatibility.UNKNOWN, "requested_commercial_semantics_unknown")
    try:
        requested = normalize_terms(terms_payload(requested))
    except (TypeError, ValueError, KeyError, AttributeError):
        return Comparison(Compatibility.UNKNOWN, "requested_commercial_semantics_unknown")
    actual = interpret_creation(attempt, order or {})
    if actual is None:
        return Comparison(Compatibility.UNKNOWN, "commercial_profile_unknown")
    differences = tuple(
        name for name in CommercialTerms.__dataclass_fields__ if getattr(requested, name) != getattr(actual.terms, name)
    )
    if differences:
        return Comparison(Compatibility.INCOMPATIBLE, "commercial_terms_incompatible", differences)
    return Comparison(Compatibility.COMPATIBLE, "commercial_terms_compatible")


def parse_non_payable_observation(value: Any) -> NonPayableObservation | None:
    """Validate evidence shape, never provider-operation admission."""
    try:
        data = _mapping(value)
        if type(data["version"]) is not int or data["version"] != 1:
            return None
        values = {key: data[key] for key in NonPayableObservation.__dataclass_fields__}
        for key, item in values.items():
            if key in {"unpaid_verified", "non_payable_verified", "payment_conflict"}:
                if type(item) is not bool:
                    return None
            elif key == "observed_at":
                values[key] = utc_timestamp(item)
            else:
                values[key] = _text(item)
        result = NonPayableObservation(**values)
        if (
            not result.unpaid_verified
            or not result.non_payable_verified
            or result.payment_conflict
            or result.terminal_state not in {"expired", "canceled"}
            or result.provider_mode not in {"test", "live"}
        ):
            return None
        return result
    except (KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class TerminalCheckoutEvidence:
    """Terminal facts re-derived from a retained, completed Stripe ingress row."""

    event_id: str
    subject_id: str
    attempt_id: str
    order_id: str
    session_id: str
    customer_id: str
    provider_mode: str
    interval: str
    event_created_at: str
    retained_at: str
    payload_digest: str
    evidence_fingerprint: str

    def receipt(self) -> dict[str, Any]:
        return {
            "version": 1,
            "observation_id": f"checkout-terminal:{self.event_id}",
            "provenance": "retained_stripe_checkout_terminal_v1",
            "event_type": "checkout.session.expired",
            "provider": "stripe",
            "terminal_state": "expired",
            "payment_status": "unpaid",
            **asdict(self),
        }


def interpret_terminal_checkout_evidence(
    attempt: Mapping[str, Any],
    order: Mapping[str, Any],
    event_row: Mapping[str, Any],
    *,
    subject_id: str,
    email: str,
    customer_id: str | None,
    provider_mode: str,
) -> TerminalCheckoutEvidence | None:
    """No local lifecycle label or arbitrary verification boolean proves expiry.

    The caller owns economic-conflict and lineage decisions. This function only
    interprets exact identity-bound facts from the immutable ingress payload.
    Expiry cause is not inferred: no active provider operation is authorized.
    """
    try:
        if provider_mode not in {"test", "live"}:
            return None
        aid, oid = _text(str(attempt["id"])), _text(str(order["id"]))
        sid, cid = _text(attempt["stripe_checkout_id"]), _text(customer_id)
        interval = _text(attempt["interval"])
        metadata = _mapping(attempt["metadata"])
        if (
            interval not in {"month", "year"}
            or str(attempt["user_id"]) != subject_id
            or str(order["user_id"]) != subject_id
            or str(attempt["order_id"]) != oid
            or _text(attempt["email"]).lower() != _text(email).lower()
            or attempt["provider"] != "stripe"
            or metadata["stripe_mode"] != provider_mode
            or attempt["product_key"] != "ordinary_membership"
            or attempt["runtime_channel"] != "ordinary_self_signup"
            or order["order_type"] != "subscription"
            or order.get("course_id")
            or order.get("bundle_id")
            or order["stripe_checkout_id"] != sid
            or attempt["stripe_customer_id"] != cid
            or order["stripe_customer_id"] != cid
        ):
            return None
        event = _mapping(event_row["payload"])
        event_id = _text(event_row["event_id"])
        expected_live = provider_mode == "live"
        if (
            event_row["source"] != "stripe"
            or event_row["event_type"] != "checkout.session.expired"
            or _mapping(event_row["metadata"])["status"] != "completed"
            or event["object"] != "event"
            or event["id"] != event_id
            or event["type"] != event_row["event_type"]
            or event["livemode"] is not expected_live
        ):
            return None
        payload = _mapping(_mapping(event["data"])["object"])
        carried = _mapping(payload["metadata"])
        if (
            payload["object"] != "checkout.session"
            or payload["id"] != sid
            or payload["customer"] != cid
            or payload["mode"] != "subscription"
            or payload["livemode"] is not expected_live
            or payload["status"] != "expired"
            or payload["payment_status"] != "unpaid"
            or payload["subscription"] is not None
            or payload["payment_intent"] is not None
        ):
            return None
        expected_metadata = {
            "user_id": subject_id,
            "order_id": oid,
            "checkout_attempt_id": aid,
            "product_key": "ordinary_membership",
            "runtime_channel": "ordinary_self_signup",
            "interval": interval,
            "checkout_type": "membership",
            "source": "purchase",
        }
        if any(carried[key] != value for key, value in expected_metadata.items()):
            return None
        # Extra identity/context fields may not contradict the canonical chain.
        if (
            "stripe_mode" in carried
            and carried["stripe_mode"] != provider_mode
            or "email" in carried
            and _text(carried["email"]).lower() != email.lower()
        ):
            return None
        if payload.get("invoice") is not None:
            return None
        for key in ("gm7_creation_request", "gm7_creation_confirmation"):
            historical = metadata.get(key)
            if not isinstance(historical, Mapping):
                continue
            historical_binding = historical.get("binding")
            if isinstance(historical_binding, Mapping):
                for name, expected in (
                    ("subject_id", subject_id),
                    ("attempt_id", aid),
                    ("order_id", oid),
                    ("customer_id", cid),
                ):
                    if name in historical_binding and historical_binding[name] != expected:
                        return None
                if historical_binding.get("session_id") not in (None, sid):
                    return None
            historical_terms = historical.get("terms")
            if isinstance(historical_terms, Mapping) and any(
                name in historical_terms and historical_terms[name] != expected
                for name, expected in (
                    ("provider", "stripe"),
                    ("provider_mode", provider_mode),
                    ("product_key", "ordinary_membership"),
                    ("runtime_channel", "ordinary_self_signup"),
                )
            ):
                return None
        event_created = _integer(event["created"])
        retained = event_row["created_at"]
        if not isinstance(retained, datetime) or retained.tzinfo is None:
            return None
        provider_created = attempt.get("provider_created_at")
        if (
            not isinstance(provider_created, datetime)
            or provider_created.tzinfo is None
            or event_created < int(provider_created.timestamp())
        ):
            return None
        return TerminalCheckoutEvidence(
            event_id,
            subject_id,
            aid,
            oid,
            sid,
            cid,
            provider_mode,
            interval,
            datetime.fromtimestamp(event_created, timezone.utc).isoformat(),
            retained.astimezone(timezone.utc).isoformat(),
            evidence_digest(event),
            hashlib.sha256(
                json.dumps(
                    {"type": event["type"], "object": dict(payload)}, sort_keys=True, separators=(",", ":"), default=str
                ).encode()
            ).hexdigest(),
        )
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return None
