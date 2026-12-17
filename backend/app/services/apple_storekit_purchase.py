from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..schemas.native_payments import (
    NativeProviderEvidenceShape,
    NativePurchaseVerificationResult,
)


@dataclass(frozen=True)
class AppleStoreKitVerificationError(RuntimeError):
    detail: str
    status_code: int
    result: NativePurchaseVerificationResult
    safe_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AppleStoreKitTransaction:
    product_id: str
    transaction_id: str
    original_transaction_id: str | None
    purchase_date: datetime
    expires_at: datetime | None
    cancellation_date: datetime | None

    @property
    def revoked(self) -> bool:
        return self.cancellation_date is not None

    def active_at(self, now: datetime) -> bool:
        return self.expires_at is not None and self.expires_at > now


@dataclass(frozen=True)
class AppleStoreKitVerifiedPurchase:
    evidence_shape: NativeProviderEvidenceShape
    transaction: AppleStoreKitTransaction
    environment: str
    bundle_id: str | None
    receipt_status: int
    active: bool = True
    terminal_status: str | None = None

    @property
    def provider_event_id(self) -> str:
        return self.evidence_shape.provider_event_id

    @property
    def provider_transaction_id(self) -> str:
        return self.transaction.transaction_id

    @property
    def provider_original_transaction_id(self) -> str | None:
        return self.transaction.original_transaction_id


# Compatibility aliases for legacy receipt adapter tests and unchanged callers.
NativePaymentAdapterError = AppleStoreKitVerificationError
AppleReceiptTransaction = AppleStoreKitTransaction
AppleIapVerifiedPurchase = AppleStoreKitVerifiedPurchase


__all__ = [
    "AppleIapVerifiedPurchase",
    "AppleReceiptTransaction",
    "AppleStoreKitTransaction",
    "AppleStoreKitVerificationError",
    "AppleStoreKitVerifiedPurchase",
    "NativePaymentAdapterError",
]
