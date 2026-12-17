from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx

from ..config import settings
from ..schemas.native_payments import (
    AppleIapPurchaseEvidence,
    NativeProviderEvidenceShape,
    NativePurchaseVerificationResult,
)
from ..schemas.purchase_event import (
    PurchaseEventType,
    PurchasePlatform,
    PurchaseProvider,
)
from .apple_storekit_purchase import (
    AppleStoreKitTransaction as AppleReceiptTransaction,
    AppleStoreKitVerificationError as NativePaymentAdapterError,
    AppleStoreKitVerifiedPurchase as AppleIapVerifiedPurchase,
)
from .product_mapping import ProductMapping


APPLE_VERIFY_RECEIPT_PRODUCTION_URL = "https://buy.itunes.apple.com/verifyReceipt"
APPLE_VERIFY_RECEIPT_SANDBOX_URL = "https://sandbox.itunes.apple.com/verifyReceipt"
_APPLE_RECEIPT_OK = 0
_APPLE_RECEIPT_EXPIRED = 21006
_APPLE_RECEIPT_SANDBOX_SENT_TO_PRODUCTION = 21007
_APPLE_RECEIPT_PRODUCTION_SENT_TO_SANDBOX = 21008


class AppleReceiptValidationClient:
    async def verify_receipt(
        self,
        *,
        receipt_data: str,
        shared_secret: str,
        prefer_sandbox: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "receipt-data": receipt_data,
            "password": shared_secret,
            "exclude-old-transactions": True,
        }
        primary_url = (
            APPLE_VERIFY_RECEIPT_SANDBOX_URL
            if prefer_sandbox
            else APPLE_VERIFY_RECEIPT_PRODUCTION_URL
        )
        response = await _post_receipt(primary_url, payload)
        status = _receipt_status(response)
        if status == _APPLE_RECEIPT_SANDBOX_SENT_TO_PRODUCTION:
            return await _post_receipt(APPLE_VERIFY_RECEIPT_SANDBOX_URL, payload)
        if status == _APPLE_RECEIPT_PRODUCTION_SENT_TO_SANDBOX:
            return await _post_receipt(APPLE_VERIFY_RECEIPT_PRODUCTION_URL, payload)
        return response


class AppleIapAdapter:
    provider = PurchaseProvider.apple_iap
    platform = PurchasePlatform.ios

    def __init__(
        self,
        *,
        receipt_client: AppleReceiptValidationClient | None = None,
        now: datetime | None = None,
    ) -> None:
        self._receipt_client = receipt_client or AppleReceiptValidationClient()
        self._now = now

    async def verify_evidence(
        self,
        evidence: AppleIapPurchaseEvidence,
        *,
        user_id: str,
        mapping: ProductMapping,
    ) -> AppleIapVerifiedPurchase:
        if not settings.apple_iap_enabled:
            raise self._error("disabled", "native_provider_disabled", 503)

        shape = self.represent_evidence_shape(
            evidence,
            user_id=user_id,
            mapping=mapping,
        )
        if evidence.app_account_token != _native_user_binding_token(user_id):
            raise self._error(
                "invalid",
                "apple_user_binding_mismatch",
                409,
                evidence_shape=shape,
            )

        shared_secret = str(settings.apple_iap_shared_secret or "").strip()
        if not shared_secret:
            raise self._error(
                "configuration_missing",
                "native_provider_configuration_missing",
                503,
                evidence_shape=shape,
            )

        receipt_data = _storekit_verification_payload(evidence)
        prefer_sandbox = str(settings.apple_iap_environment or "").lower() == "sandbox"
        try:
            receipt = await self._receipt_client.verify_receipt(
                receipt_data=receipt_data,
                shared_secret=shared_secret,
                prefer_sandbox=prefer_sandbox,
            )
        except httpx.HTTPError as exc:
            raise self._error(
                "verification_failed",
                "apple_receipt_api_unavailable",
                503,
                evidence_shape=shape,
            ) from exc

        status = _receipt_status(receipt)
        if status not in {_APPLE_RECEIPT_OK, _APPLE_RECEIPT_EXPIRED}:
            raise self._error(
                "verification_failed",
                "apple_receipt_invalid",
                422,
                evidence_shape=shape,
            )

        bundle_id = _receipt_bundle_id(receipt)
        expected_bundle_id = str(settings.apple_iap_bundle_id or "").strip()
        if expected_bundle_id and bundle_id != expected_bundle_id:
            raise self._error(
                "invalid",
                "apple_bundle_id_mismatch",
                409,
                evidence_shape=shape,
            )

        transaction = _select_matching_transaction(receipt, evidence)
        if transaction is None:
            raise self._error(
                "invalid",
                "apple_transaction_not_found",
                409,
                evidence_shape=shape,
            )
        if transaction.product_id != mapping.apple_product_id:
            raise self._error(
                "invalid",
                "apple_product_mismatch",
                409,
                evidence_shape=shape,
            )

        now = self._now or datetime.now(timezone.utc)
        if (
            evidence.event_type
            in {
                PurchaseEventType.cancellation,
                PurchaseEventType.refund,
                PurchaseEventType.revoke,
            }
            or transaction.revoked
        ):
            return AppleIapVerifiedPurchase(
                evidence_shape=shape,
                transaction=transaction,
                environment=_receipt_environment(receipt),
                bundle_id=bundle_id,
                receipt_status=status,
                active=False,
                terminal_status="revoked",
            )
        if _is_non_consumable_mapping(mapping):
            return AppleIapVerifiedPurchase(
                evidence_shape=shape.model_copy(update={"settleable": True}),
                transaction=transaction,
                environment=_receipt_environment(receipt),
                bundle_id=bundle_id,
                receipt_status=status,
            )
        if not transaction.active_at(now):
            return AppleIapVerifiedPurchase(
                evidence_shape=shape,
                transaction=transaction,
                environment=_receipt_environment(receipt),
                bundle_id=bundle_id,
                receipt_status=status,
                active=False,
                terminal_status="expired",
            )

        return AppleIapVerifiedPurchase(
            evidence_shape=shape.model_copy(update={"settleable": True}),
            transaction=transaction,
            environment=_receipt_environment(receipt),
            bundle_id=bundle_id,
            receipt_status=status,
        )

    def represent_evidence_shape(
        self,
        evidence: AppleIapPurchaseEvidence,
        *,
        user_id: str,
        mapping: ProductMapping,
    ) -> NativeProviderEvidenceShape:
        normalized_user_id = str(user_id or "").strip()
        if not normalized_user_id:
            raise ValueError("user_id is required")
        UUID(normalized_user_id)

        if (
            mapping.apple_product_id is None
            or mapping.apple_product_id != evidence.product_id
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
            provider_event_id=evidence.transaction_id,
            provider_transaction_id=evidence.transaction_id,
            provider_original_transaction_id=evidence.original_transaction_id,
            event_type=evidence.event_type,
            raw_payload_reference=evidence.raw_payload_reference,
            settleable=False,
        )

    def _error(
        self,
        result_status: str,
        detail: str,
        status_code: int,
        *,
        evidence_shape: NativeProviderEvidenceShape | None = None,
    ) -> NativePaymentAdapterError:
        result = NativePurchaseVerificationResult(
            provider=self.provider,
            status=result_status,
            detail=detail,
            settleable=False,
            evidence_shape=evidence_shape,
        )
        return NativePaymentAdapterError(
            detail=detail,
            status_code=status_code,
            result=result,
        )


async def _post_receipt(url: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        parsed = response.json()
    if not isinstance(parsed, dict):
        raise httpx.HTTPError("Apple receipt API returned a non-object payload")
    return parsed


def _native_user_binding_token(user_id: str) -> str:
    normalized_user_id = str(user_id or "").strip()
    return str(
        uuid5(
            NAMESPACE_URL,
            f"aveli:native-purchase-binding:{normalized_user_id}",
        )
    )


def _storekit_verification_payload(evidence: AppleIapPurchaseEvidence) -> str:
    return str(evidence.receipt_data or evidence.signed_transaction_jws or "").strip()


def _is_non_consumable_mapping(mapping: ProductMapping) -> bool:
    parts = str(mapping.product_key or "").split(":")
    return len(parts) == 3 and parts[0] == "course" and parts[2] == "purchase"


def _receipt_status(receipt: Mapping[str, Any]) -> int:
    try:
        return int(receipt.get("status"))
    except (TypeError, ValueError):
        return -1


def _receipt_bundle_id(receipt: Mapping[str, Any]) -> str | None:
    receipt_payload = receipt.get("receipt")
    if not isinstance(receipt_payload, Mapping):
        return None
    bundle_id = str(receipt_payload.get("bundle_id") or "").strip()
    return bundle_id or None


def _receipt_environment(receipt: Mapping[str, Any]) -> str:
    environment = str(receipt.get("environment") or "").strip().lower()
    if environment in {"sandbox", "production"}:
        return environment
    return "unknown"


def _receipt_transactions(receipt: Mapping[str, Any]) -> list[AppleReceiptTransaction]:
    raw_rows: list[Any] = []
    latest = receipt.get("latest_receipt_info")
    if isinstance(latest, list):
        raw_rows.extend(latest)
    receipt_payload = receipt.get("receipt")
    if isinstance(receipt_payload, Mapping):
        in_app = receipt_payload.get("in_app")
        if isinstance(in_app, list):
            raw_rows.extend(in_app)

    transactions: list[AppleReceiptTransaction] = []
    seen: set[tuple[str, str | None]] = set()
    for row in raw_rows:
        if not isinstance(row, Mapping):
            continue
        product_id = str(row.get("product_id") or "").strip()
        transaction_id = str(row.get("transaction_id") or "").strip()
        if not product_id or not transaction_id:
            continue
        original_transaction_id = str(
            row.get("original_transaction_id") or ""
        ).strip() or None
        key = (transaction_id, original_transaction_id)
        if key in seen:
            continue
        seen.add(key)
        transactions.append(
            AppleReceiptTransaction(
                product_id=product_id,
                transaction_id=transaction_id,
                original_transaction_id=original_transaction_id,
                purchase_date=_parse_apple_ms(row.get("purchase_date_ms"))
                or datetime.now(timezone.utc),
                expires_at=_parse_apple_ms(row.get("expires_date_ms")),
                cancellation_date=_parse_apple_ms(row.get("cancellation_date_ms")),
            )
        )
    return transactions


def _select_matching_transaction(
    receipt: Mapping[str, Any],
    evidence: AppleIapPurchaseEvidence,
) -> AppleReceiptTransaction | None:
    transactions = [
        transaction
        for transaction in _receipt_transactions(receipt)
        if transaction.product_id == evidence.product_id
    ]
    if not transactions:
        return None

    exact = [
        transaction
        for transaction in transactions
        if transaction.transaction_id == evidence.transaction_id
    ]
    if exact:
        return _latest_transaction(exact)

    original_id = str(evidence.original_transaction_id or "").strip()
    if original_id:
        original_matches = [
            transaction
            for transaction in transactions
            if transaction.original_transaction_id == original_id
        ]
        if original_matches:
            return _latest_transaction(original_matches)
    return None


def _latest_transaction(
    transactions: list[AppleReceiptTransaction],
) -> AppleReceiptTransaction:
    return max(
        transactions,
        key=lambda transaction: transaction.expires_at
        or transaction.purchase_date,
    )


def _parse_apple_ms(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromtimestamp(int(raw) / 1000, tz=timezone.utc)
    except (OSError, ValueError):
        return None


__all__ = [
    "APPLE_VERIFY_RECEIPT_PRODUCTION_URL",
    "APPLE_VERIFY_RECEIPT_SANDBOX_URL",
    "AppleIapAdapter",
    "AppleIapVerifiedPurchase",
    "AppleReceiptValidationClient",
    "AppleReceiptTransaction",
    "NativePaymentAdapterError",
]
