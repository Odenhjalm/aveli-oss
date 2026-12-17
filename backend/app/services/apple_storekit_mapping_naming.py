from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from uuid import UUID


APPLE_PRODUCT_ID_MAX_LENGTH = 100
_APPLE_PRODUCT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_VERSION_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def apple_course_product_id(course_id: UUID | str) -> str:
    return _validate_generated_product_id(
        f"org.example.course.{_uuid_hex(course_id, label='course_id')}"
    )


def apple_special_offer_product_id(
    special_offer_id: UUID | str,
    prepared_state_hash: str,
) -> str:
    state_hash = _version_hash(prepared_state_hash, label="prepared_state_hash")
    return _validate_generated_product_id(
        "org.example.offer."
        f"{_uuid_hex(special_offer_id, label='special_offer_id')}.{state_hash[:12]}"
    )


def apple_bundle_product_id(bundle_id: UUID | str, bundle_version_hash: str) -> str:
    version_hash = _version_hash(bundle_version_hash, label="bundle_version_hash")
    return _validate_generated_product_id(
        f"org.example.bundle.{_uuid_hex(bundle_id, label='bundle_id')}.{version_hash[:12]}"
    )


def bundle_version_hash(
    *,
    bundle_id: UUID | str,
    title: object,
    price_amount_cents: object,
    currency: object,
    course_ids: Sequence[UUID | str],
) -> str:
    normalized_course_ids = [
        _uuid_hex(course_id, label="course_id") for course_id in course_ids
    ]
    if not normalized_course_ids:
        raise ValueError("course_ids are required")
    payload = {
        "strategy": "aveli.apple_bundle_iap.v1",
        "bundle_id": _uuid_hex(bundle_id, label="bundle_id"),
        "title": _required_text(title, label="title"),
        "price_amount_cents": _positive_int(
            price_amount_cents,
            label="price_amount_cents",
        ),
        "currency": _currency(currency),
        "course_ids": normalized_course_ids,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def is_valid_apple_product_id(value: object) -> bool:
    normalized = str(value or "").strip()
    return bool(_APPLE_PRODUCT_ID_RE.fullmatch(normalized))


def _validate_generated_product_id(product_id: str) -> str:
    if not is_valid_apple_product_id(product_id):
        raise ValueError("generated Apple product id is invalid")
    if len(product_id) > APPLE_PRODUCT_ID_MAX_LENGTH:
        raise ValueError("generated Apple product id is too long")
    return product_id


def _uuid_hex(value: UUID | str, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required")
    try:
        return UUID(normalized).hex
    except ValueError as exc:
        raise ValueError(f"{label} must be a UUID") from exc


def _version_hash(value: object, *, label: str) -> str:
    normalized = str(value or "").strip().lower()
    if not _VERSION_HASH_RE.fullmatch(normalized):
        raise ValueError(f"{label} must be a 64-character lowercase hex hash")
    return normalized


def _required_text(value: object, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required")
    return normalized


def _positive_int(value: object, *, label: str) -> int:
    try:
        normalized = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be an integer") from exc
    if normalized <= 0:
        raise ValueError(f"{label} must be positive")
    return normalized


def _currency(value: object) -> str:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 3 or not normalized.isalpha():
        raise ValueError("currency must be a three-letter code")
    return normalized


__all__ = [
    "APPLE_PRODUCT_ID_MAX_LENGTH",
    "apple_bundle_product_id",
    "apple_course_product_id",
    "apple_special_offer_product_id",
    "bundle_version_hash",
    "is_valid_apple_product_id",
]
