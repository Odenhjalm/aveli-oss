from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

FIREFOX_VALIDATION_CAPABILITY_OWNED = "firefox_validation_owned"
FIREFOX_VALIDATION_CAPABILITY_FORBIDDEN = "firefox_validation_forbidden"

OWNED_FIREFOX_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "firefox.validation_identity": "Firefox validation identity.",
        "firefox.validation_lifecycle": "Firefox validation lifecycle.",
        "firefox.validation_orchestration": "Firefox validation orchestration.",
        "firefox.execution_validation": "Firefox execution record validation.",
        "firefox.capability_observation": "Firefox capability observation.",
        "firefox.evidence_hook": "Firefox evidence composition hook.",
        "firefox.cleanup_verification": "Firefox cleanup verification.",
        "firefox.validation_audit": "Firefox validation audit.",
        "firefox.validation_persistence": "In-memory Firefox validation persistence.",
        "pr7.acceptance_flow_reuse": "Canonical PR.7 acceptance flow reuse.",
    }
)

FORBIDDEN_FIREFOX_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence.creation": "Acceptance Evidence generation remains Acceptance Evidence authority.",
        "acceptance.evidence.truth": "Acceptance Evidence truth remains Acceptance Evidence authority.",
        "acceptance.evidence.verification": "Evidence verification remains Acceptance Evidence authority.",
        "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
        "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
        "browser.comparison": "Browser comparison is PR8.9 authority.",
        "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
        "browser.scoring": "Browser scoring is forbidden in PR8.7.",
        "browser.ranking": "Browser ranking is forbidden in PR8.7.",
        "capability.classification": "Capability classification remains PR8.4 authority.",
        "chromium.truth": "Chromium must not become Firefox validation truth.",
        "chromium.validation": "Chromium validation is PR8.6 authority.",
        "cross_browser.evidence": "Cross-Browser Evidence remains PR8.5 authority.",
        "product.truth": "Product truth remains source-product authority.",
        "production.mutation": "Production mutation is forbidden.",
        "support.projection": "Support projection is PR8.9 authority.",
        "webkit.validation": "WebKit validation is PR8.8 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class FirefoxValidationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_firefox_validation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_firefox_validation": self.safe_for_firefox_validation,
        }


def classify_firefox_validation_capability(
    capability: str,
) -> FirefoxValidationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_FIREFOX_VALIDATION_CAPABILITIES:
        return FirefoxValidationCapabilityDecision(
            capability=normalized,
            decision=FIREFOX_VALIDATION_CAPABILITY_OWNED,
            reason_code="firefox_validation_owned_capability",
            owner="pr8_firefox_validation",
            safe_for_firefox_validation=True,
        )
    if normalized in FORBIDDEN_FIREFOX_VALIDATION_CAPABILITIES:
        return FirefoxValidationCapabilityDecision(
            capability=normalized,
            decision=FIREFOX_VALIDATION_CAPABILITY_FORBIDDEN,
            reason_code="firefox_validation_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_firefox_validation=False,
        )
    return FirefoxValidationCapabilityDecision(
        capability=normalized,
        decision=FIREFOX_VALIDATION_CAPABILITY_FORBIDDEN,
        reason_code="firefox_validation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_firefox_validation=False,
    )
