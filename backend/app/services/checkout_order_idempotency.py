from __future__ import annotations

import hashlib
from collections.abc import Sequence


def derive_checkout_order_idempotency_key(
    *,
    stripe_mode: str,
    checkout_type: str,
    order_id: object,
    logical_parts: Sequence[object],
) -> str:
    normalized_mode = _required_part(stripe_mode, "stripe_mode")
    normalized_checkout_type = _required_part(checkout_type, "checkout_type")
    normalized_order_id = _required_part(order_id, "order_id")
    authority = "|".join(_required_part(part, "logical_part") for part in logical_parts)
    authority_hash = hashlib.sha256(authority.encode("utf-8")).hexdigest()
    return (
        "aveli:checkout_order:v1:"
        f"{normalized_mode}:{normalized_checkout_type}:{normalized_order_id}:"
        f"{authority_hash[:32]}"
    )


def checkout_order_idempotency_key_hash(provider_idempotency_key: str) -> str:
    return hashlib.sha256(provider_idempotency_key.encode("utf-8")).hexdigest()


def _required_part(value: object, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{name} is required for checkout idempotency")
    return text
