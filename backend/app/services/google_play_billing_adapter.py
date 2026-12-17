from __future__ import annotations

from dataclasses import dataclass

from ..config import settings
from ..schemas.native_payments import (
    GooglePlayBillingPurchaseEvidence,
    NativeProviderEvidenceShape,
    NativePurchaseVerificationResult,
)
from ..schemas.purchase_event import (
    PurchasePlatform,
    PurchaseProvider,
)
from .product_mapping import ProductMapping


@dataclass(frozen=True)
class NativePaymentAdapterError(RuntimeError):
    detail: str
    status_code: int
    result: NativePurchaseVerificationResult


class GooglePlayBillingAdapter:
    provider = PurchaseProvider.google_play_billing
    platform = PurchasePlatform.android

    def verify_evidence(
        self,
        evidence: GooglePlayBillingPurchaseEvidence,
        *,
        user_id: str,
        mapping: ProductMapping,
    ) -> NativePurchaseVerificationResult:
        if not settings.google_play_billing_enabled:
            raise self._error("disabled", "native_provider_disabled", 503)

        shape = self.represent_evidence_shape(
            evidence,
            user_id=user_id,
            mapping=mapping,
        )
        raise self._error(
            "not_implemented",
            "native_verification_not_implemented",
            503,
            evidence_shape=shape,
        )

    def represent_evidence_shape(
        self,
        evidence: GooglePlayBillingPurchaseEvidence,
        *,
        user_id: str,
        mapping: ProductMapping,
    ) -> NativeProviderEvidenceShape:
        normalized_user_id = str(user_id or "").strip()
        if not normalized_user_id:
            raise ValueError("user_id is required")

        if (
            mapping.google_product_id is None
            or mapping.google_product_id != evidence.product_id
        ):
            raise self._error(
                "mapping_missing",
                "native_product_mapping_missing",
                409,
            )

        return NativeProviderEvidenceShape(
            provider=self.provider,
            platform=self.platform,
            product_id=evidence.product_id,
            product_key=mapping.product_key,
            provider_event_id=evidence.purchase_token,
            provider_transaction_id=evidence.order_id or evidence.purchase_token,
            provider_original_transaction_id=evidence.linked_purchase_token,
            event_type=evidence.event_type,
            raw_payload_reference=evidence.raw_payload_reference,
            settleable=False,
        )

    def _error(
        self,
        status: str,
        detail: str,
        status_code: int,
        *,
        evidence_shape: NativeProviderEvidenceShape | None = None,
    ) -> NativePaymentAdapterError:
        result = NativePurchaseVerificationResult(
            provider=self.provider,
            status=status,
            detail=detail,
            settleable=False,
            evidence_shape=evidence_shape,
        )
        return NativePaymentAdapterError(
            detail=detail,
            status_code=status_code,
            result=result,
        )


__all__ = [
    "GooglePlayBillingAdapter",
    "NativePaymentAdapterError",
]
