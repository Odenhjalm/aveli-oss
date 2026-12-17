from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from .special_offer_package_description_input_service import (
    SpecialOfferPackageDescriptionInput,
)
from .special_offer_package_description_prompt_service import (
    SpecialOfferPackageDescriptionPromptBundle,
)
from .special_offer_package_description_provider import (
    SpecialOfferPackageDescriptionProviderResult,
)


MODERATION_PROVIDER = "fake_aveli_package_description_moderation"
MODERATION_PROVIDER_VERSION = "v1"
DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION = (
    "special_offer_direct_product_description_moderation_v1"
)

_BLOCKED_TEXT_PHRASES = (
    "garanterad bot",
    "botar sjukdom",
    "mirakelkur",
    "guaranteed cure",
    "cures disease",
    "medical cure",
)


@dataclass(frozen=True, slots=True)
class SpecialOfferPackageDescriptionModerationResult:
    moderation_status: str
    reason_code: str | None
    moderation_provider: str | None = MODERATION_PROVIDER
    moderation_provider_version: str | None = MODERATION_PROVIDER_VERSION
    moderation_payload_hash: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return self.moderation_status == "approved"


class FakeSpecialOfferPackageDescriptionModerationService:
    def __init__(
        self,
        *,
        text_status: str = "approved",
        text_reason_code: str | None = None,
    ) -> None:
        self.text_status = text_status
        self.text_reason_code = text_reason_code

    def moderate_text(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferPackageDescriptionPromptBundle,
        provider_result: SpecialOfferPackageDescriptionProviderResult,
        generated_text_hash: str,
    ) -> SpecialOfferPackageDescriptionModerationResult:
        status = str(self.text_status or "").strip().lower()
        reason_code = self.text_reason_code
        normalized_text = " ".join(provider_result.generated_text.lower().split())
        if any(phrase in normalized_text for phrase in _BLOCKED_TEXT_PHRASES):
            status = "blocked"
            reason_code = reason_code or "package_description_blocked_claim"
        if status not in {"approved", "rejected", "blocked", "error"}:
            status = "error"
        if status != "approved" and not reason_code:
            reason_code = f"package_description_moderation_{status}"
        return SpecialOfferPackageDescriptionModerationResult(
            moderation_status=status,
            reason_code=reason_code,
            moderation_payload_hash=_hash_moderation_payload(
                package_input.input_hash,
                prompt_bundle.template_hash,
                generated_text_hash,
                status,
                reason_code,
            ),
            metadata={
                "stage": "text_moderation",
                "fake_moderation": True,
                "provider_name": provider_result.provider_name,
                "provider_model": provider_result.provider_model,
                "provider_model_version": provider_result.provider_model_version,
                "provider_generation_id": provider_result.provider_generation_id,
            },
        )

    def moderate_direct_text(
        self,
        *,
        normalized_text: str,
        normalized_text_hash: str,
    ) -> SpecialOfferPackageDescriptionModerationResult:
        """Moderate exact direct text without invoking a content generator."""

        status = str(self.text_status or "").strip().lower()
        reason_code = self.text_reason_code
        comparison_text = " ".join(normalized_text.lower().split())
        if any(phrase in comparison_text for phrase in _BLOCKED_TEXT_PHRASES):
            status = "blocked"
            reason_code = reason_code or "package_description_blocked_claim"
        if status not in {"approved", "rejected", "blocked", "error"}:
            status = "error"
        if status != "approved" and not reason_code:
            reason_code = f"package_description_moderation_{status}"
        return SpecialOfferPackageDescriptionModerationResult(
            moderation_status=status,
            reason_code=reason_code,
            moderation_payload_hash=_hash_moderation_payload(
                DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION,
                normalized_text_hash,
                status,
                reason_code,
            ),
            metadata={
                "stage": "direct_text_moderation",
                "fake_moderation": True,
                "content_generator_called": False,
            },
        )


def _hash_moderation_payload(*values: Any) -> str:
    encoded = json.dumps(
        [str(value or "") for value in values],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION",
    "FakeSpecialOfferPackageDescriptionModerationService",
    "MODERATION_PROVIDER",
    "MODERATION_PROVIDER_VERSION",
    "SpecialOfferPackageDescriptionModerationResult",
]
