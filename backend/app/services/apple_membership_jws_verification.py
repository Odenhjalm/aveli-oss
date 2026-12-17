from __future__ import annotations

from ..schemas.native_payments import AppleIapPurchaseEvidence
from .apple_jws_verifier import AppleJWSVerifier
from .apple_storekit2_verification import (
    APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT,
    APPLE_STOREKIT_RECEIPT_STATUS_OK,
    verify_apple_storekit2_purchase,
)
from .apple_storekit_purchase import AppleStoreKitVerifiedPurchase
from .product_mapping import ProductMapping


APPLE_JWS_RECEIPT_STATUS_OK = APPLE_STOREKIT_RECEIPT_STATUS_OK
APPLE_JWS_RECEIPT_STATUS_EXPIRED_COMPAT = (
    APPLE_STOREKIT_RECEIPT_STATUS_EXPIRED_COMPAT
)


async def verify_apple_membership_purchase_with_jws(
    evidence: AppleIapPurchaseEvidence,
    *,
    user_id: str,
    mapping: ProductMapping,
    verifier: AppleJWSVerifier | None = None,
) -> AppleStoreKitVerifiedPurchase:
    return await verify_apple_storekit2_purchase(
        evidence,
        user_id=user_id,
        mapping=mapping,
        product_type="membership_subscription",
        verifier=verifier,
    )


__all__ = [
    "APPLE_JWS_RECEIPT_STATUS_EXPIRED_COMPAT",
    "APPLE_JWS_RECEIPT_STATUS_OK",
    "verify_apple_membership_purchase_with_jws",
]
