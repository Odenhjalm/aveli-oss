from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PurchaseProvider(str, Enum):
    stripe = "stripe"
    apple_iap = "apple_iap"
    google_play_billing = "google_play_billing"


class PurchasePlatform(str, Enum):
    web = "web"
    ios = "ios"
    android = "android"


class PurchaseEventType(str, Enum):
    purchase = "purchase"
    restore = "restore"
    renewal = "renewal"
    cancellation = "cancellation"
    refund = "refund"
    revoke = "revoke"


class CanonicalPurchaseEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: PurchaseProvider
    provider_event_id: str = Field(min_length=1)
    provider_transaction_id: str = Field(min_length=1)
    provider_original_transaction_id: str | None = Field(default=None, min_length=1)
    product_key: str = Field(min_length=1)
    user_id: UUID
    platform: PurchasePlatform
    event_type: PurchaseEventType
    event_timestamp: datetime
    raw_payload_reference: str = Field(min_length=1)

    @field_validator(
        "provider_event_id",
        "provider_transaction_id",
        "provider_original_transaction_id",
        "product_key",
        "raw_payload_reference",
    )
    @classmethod
    def _strip_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be blank")
        return stripped

    @field_validator("event_timestamp")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("event_timestamp must include timezone")
        return value


__all__ = [
    "CanonicalPurchaseEvent",
    "PurchaseEventType",
    "PurchasePlatform",
    "PurchaseProvider",
]
