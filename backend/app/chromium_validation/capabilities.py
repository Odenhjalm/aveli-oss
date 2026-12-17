from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

CHROMIUM_VALIDATION_CAPABILITY_OWNED = "chromium_validation_owned"
CHROMIUM_VALIDATION_CAPABILITY_FORBIDDEN = "chromium_validation_forbidden"

OWNED_CHROMIUM_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "chromium.validation_identity": "Chromium validation identity.",
        "chromium.validation_lifecycle": "Chromium validation lifecycle.",
        "chromium.validation_orchestration": "Chromium validation orchestration.",
        "chromium.execution_validation": "Chromium execution record validation.",
        "chromium.capability_observation": "Chromium capability observation.",
        "chromium.evidence_hook": "Chromium evidence composition hook.",
        "chromium.cleanup_verification": "Chromium cleanup verification.",
        "chromium.validation_audit": "Chromium validation audit.",
        "chromium.validation_persistence": "In-memory Chromium validation persistence.",
        "pr7.acceptance_flow_reuse": "Canonical PR.7 acceptance flow reuse.",
    }
)

FORBIDDEN_CHROMIUM_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence.creation": "Acceptance Evidence generation remains Acceptance Evidence authority.",
        "acceptance.evidence.truth": "Acceptance Evidence truth remains Acceptance Evidence authority.",
        "acceptance.evidence.verification": "Evidence verification remains Acceptance Evidence authority.",
        "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
        "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
        "browser.comparison": "Browser comparison is PR8.9 authority.",
        "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
        "browser.scoring": "Browser scoring is forbidden in PR8.6.",
        "browser.ranking": "Browser ranking is forbidden in PR8.6.",
        "capability.classification": "Capability classification remains PR8.4 authority.",
        "cross_browser.evidence": "Cross-Browser Evidence remains PR8.5 authority.",
        "firefox.validation": "Firefox validation is PR8.7 authority.",
        "product.truth": "Product truth remains source-product authority.",
        "production.mutation": "Production mutation is forbidden.",
        "support.projection": "Support projection is PR8.9 authority.",
        "webkit.validation": "WebKit validation is PR8.8 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class ChromiumValidationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_chromium_validation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_chromium_validation": self.safe_for_chromium_validation,
        }


def classify_chromium_validation_capability(
    capability: str,
) -> ChromiumValidationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_CHROMIUM_VALIDATION_CAPABILITIES:
        return ChromiumValidationCapabilityDecision(
            capability=normalized,
            decision=CHROMIUM_VALIDATION_CAPABILITY_OWNED,
            reason_code="chromium_validation_owned_capability",
            owner="pr8_chromium_validation",
            safe_for_chromium_validation=True,
        )
    if normalized in FORBIDDEN_CHROMIUM_VALIDATION_CAPABILITIES:
        return ChromiumValidationCapabilityDecision(
            capability=normalized,
            decision=CHROMIUM_VALIDATION_CAPABILITY_FORBIDDEN,
            reason_code="chromium_validation_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_chromium_validation=False,
        )
    return ChromiumValidationCapabilityDecision(
        capability=normalized,
        decision=CHROMIUM_VALIDATION_CAPABILITY_FORBIDDEN,
        reason_code="chromium_validation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_chromium_validation=False,
    )
