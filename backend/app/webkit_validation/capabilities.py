from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

WEBKIT_VALIDATION_CAPABILITY_OWNED = "webkit_validation_owned"
WEBKIT_VALIDATION_CAPABILITY_FORBIDDEN = "webkit_validation_forbidden"

OWNED_WEBKIT_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "webkit.validation_identity": "WebKit validation identity.",
        "webkit.validation_lifecycle": "WebKit validation lifecycle.",
        "webkit.validation_orchestration": "WebKit validation orchestration.",
        "webkit.execution_validation": "WebKit execution record validation.",
        "webkit.capability_observation": "WebKit capability observation.",
        "webkit.evidence_hook": "WebKit evidence composition hook.",
        "webkit.cleanup_verification": "WebKit cleanup verification.",
        "webkit.validation_audit": "WebKit validation audit.",
        "webkit.validation_persistence": "In-memory WebKit validation persistence.",
        "pr7.acceptance_flow_reuse": "Canonical PR.7 acceptance flow reuse.",
    }
)

FORBIDDEN_WEBKIT_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence.creation": "Acceptance Evidence generation remains Acceptance Evidence authority.",
        "acceptance.evidence.truth": "Acceptance Evidence truth remains Acceptance Evidence authority.",
        "acceptance.evidence.verification": "Evidence verification remains Acceptance Evidence authority.",
        "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
        "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
        "browser.comparison": "Browser comparison is PR8.9 authority.",
        "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
        "browser.scoring": "Browser scoring is forbidden in PR8.8.",
        "browser.ranking": "Browser ranking is forbidden in PR8.8.",
        "capability.classification": "Capability classification remains PR8.4 authority.",
        "chromium.truth": "Chromium must not become WebKit validation truth.",
        "chromium.validation": "Chromium validation is PR8.6 authority.",
        "cross_browser.evidence": "Cross-Browser Evidence remains PR8.5 authority.",
        "firefox.truth": "Firefox must not become WebKit validation truth.",
        "firefox.validation": "Firefox validation is PR8.7 authority.",
        "product.truth": "Product truth remains source-product authority.",
        "production.mutation": "Production mutation is forbidden.",
        "support.projection": "Support projection is PR8.9 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class WebKitValidationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_webkit_validation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_webkit_validation": self.safe_for_webkit_validation,
        }


def classify_webkit_validation_capability(
    capability: str,
) -> WebKitValidationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_WEBKIT_VALIDATION_CAPABILITIES:
        return WebKitValidationCapabilityDecision(
            capability=normalized,
            decision=WEBKIT_VALIDATION_CAPABILITY_OWNED,
            reason_code="webkit_validation_owned_capability",
            owner="pr8_webkit_validation",
            safe_for_webkit_validation=True,
        )
    if normalized in FORBIDDEN_WEBKIT_VALIDATION_CAPABILITIES:
        return WebKitValidationCapabilityDecision(
            capability=normalized,
            decision=WEBKIT_VALIDATION_CAPABILITY_FORBIDDEN,
            reason_code="webkit_validation_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_webkit_validation=False,
        )
    return WebKitValidationCapabilityDecision(
        capability=normalized,
        decision=WEBKIT_VALIDATION_CAPABILITY_FORBIDDEN,
        reason_code="webkit_validation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_webkit_validation=False,
    )
