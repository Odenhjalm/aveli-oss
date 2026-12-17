from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .apple_jws_verifier import (
    AppleJWSVerificationError,
    AppleJWSVerifier,
    AppleVerifiedTransactionJWS,
    hash_signed_payload,
    normalize_apple_environment,
)


class AppStoreServerNotificationVerificationError(RuntimeError):
    """Raised when an App Store Server Notification V2 payload fails closed."""


@dataclass(frozen=True)
class VerifiedAppStoreServerNotification:
    provider_environment: str
    notification_uuid: str
    notification_type: str
    subtype: str | None
    version: str | None
    signed_date: datetime | None
    bundle_id: str
    app_apple_id: str | None
    bundle_version: str | None
    transaction_id: str | None
    original_transaction_id: str | None
    product_id: str | None
    signed_payload_hash: str
    signed_transaction_jws_hash: str | None
    signed_renewal_info_jws_hash: str | None
    decoded_payload: dict[str, Any]
    transaction: AppleVerifiedTransactionJWS | None


def _required_text(payload: Mapping[str, Any], key: str, detail: str) -> str:
    value = str(payload.get(key) or "").strip()
    if not value:
        raise AppStoreServerNotificationVerificationError(detail)
    return value


def _optional_text(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _apple_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc)
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        raise AppStoreServerNotificationVerificationError(
            "app_store_notification_signed_date_invalid"
        ) from None


class AppStoreServerNotificationVerifier:
    def __init__(self, *, jws_verifier: AppleJWSVerifier | None = None) -> None:
        self._jws_verifier = jws_verifier or AppleJWSVerifier()

    def verify_notification(
        self,
        signed_payload: str,
        *,
        expected_bundle_id: str,
        expected_environment: str,
    ) -> VerifiedAppStoreServerNotification:
        try:
            payload = self._jws_verifier.decode_apple_signed_jws(signed_payload)
        except AppleJWSVerificationError as exc:
            raise AppStoreServerNotificationVerificationError(str(exc)) from exc

        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise AppStoreServerNotificationVerificationError(
                "app_store_notification_data_missing"
            )

        bundle_id = _required_text(data, "bundleId", "app_store_bundle_id_missing")
        if bundle_id != expected_bundle_id:
            raise AppStoreServerNotificationVerificationError(
                "app_store_bundle_id_mismatch"
            )

        environment = normalize_apple_environment(
            _required_text(data, "environment", "app_store_environment_missing")
        )
        if environment != normalize_apple_environment(expected_environment):
            raise AppStoreServerNotificationVerificationError(
                "app_store_environment_mismatch"
            )

        signed_transaction_info = _optional_text(data, "signedTransactionInfo")
        transaction: AppleVerifiedTransactionJWS | None = None
        transaction_hash: str | None = None
        if signed_transaction_info is not None:
            try:
                transaction = self._jws_verifier.verify_signed_transaction(
                    signed_transaction_info,
                    expected_bundle_id=expected_bundle_id,
                    expected_environment=expected_environment,
                )
            except AppleJWSVerificationError as exc:
                raise AppStoreServerNotificationVerificationError(str(exc)) from exc
            transaction_hash = transaction.signed_transaction_jws_hash

        signed_renewal_info = _optional_text(data, "signedRenewalInfo")
        renewal_hash = (
            hash_signed_payload(signed_renewal_info)
            if signed_renewal_info is not None
            else None
        )

        notification_uuid = _required_text(
            payload,
            "notificationUUID",
            "app_store_notification_uuid_missing",
        )
        notification_type = _required_text(
            payload,
            "notificationType",
            "app_store_notification_type_missing",
        )

        return VerifiedAppStoreServerNotification(
            provider_environment=environment,
            notification_uuid=notification_uuid,
            notification_type=notification_type,
            subtype=_optional_text(payload, "subtype"),
            version=_optional_text(payload, "version"),
            signed_date=_apple_datetime(payload.get("signedDate")),
            bundle_id=bundle_id,
            app_apple_id=_optional_text(data, "appAppleId"),
            bundle_version=_optional_text(data, "bundleVersion"),
            transaction_id=(
                transaction.transaction_id if transaction is not None else None
            ),
            original_transaction_id=(
                transaction.original_transaction_id if transaction is not None else None
            ),
            product_id=transaction.product_id if transaction is not None else None,
            signed_payload_hash=hash_signed_payload(signed_payload),
            signed_transaction_jws_hash=transaction_hash,
            signed_renewal_info_jws_hash=renewal_hash,
            decoded_payload=dict(payload),
            transaction=transaction,
        )


__all__ = [
    "AppStoreServerNotificationVerificationError",
    "AppStoreServerNotificationVerifier",
    "VerifiedAppStoreServerNotification",
]
