from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_OWNED = (
    "browser_capability_classification_owned"
)
BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN = (
    "browser_capability_classification_forbidden"
)

OWNED_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "capability.identity": "Capability classification identity.",
            "capability.category": "Capability classification category.",
            "capability.registry": "Capability classification registry.",
            "capability.lifecycle": "Capability classification lifecycle.",
            "capability.metadata": "Capability classification metadata.",
            "capability.audit": "Capability classification audit.",
            "capability.persistence": "Capability classification persistence.",
            "capability.neutral_interpretation": "Browser-neutral capability interpretation.",
        }
    )
)

FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "acceptance.evidence": "Acceptance Evidence authority owns evidence.",
            "acceptance.evidence.creation": "Evidence generation is PR8.5+ authority.",
            "acceptance.comparison": "Browser comparison is PR8.9 authority.",
            "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
            "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
            "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
            "browser.behavior": "Browser behavior is observed, not owned.",
            "browser.scoring": "Browser scoring is forbidden in PR8.4.",
            "support.projection": "Support projection is PR8.9 authority.",
            "support.decision": "Support decisions are not PR8.4 authority.",
            "product.quality": "Product quality evaluation is not classification authority.",
            "product.truth": "Product truth remains source-product authority.",
            "production.mutation": "Production mutation is forbidden.",
        }
    )
)


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_browser_capability_classification: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_browser_capability_classification": (
                self.safe_for_browser_capability_classification
            ),
        }


def classify_browser_capability_classification_capability(
    capability: str,
) -> BrowserCapabilityClassificationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES:
        return BrowserCapabilityClassificationCapabilityDecision(
            capability=normalized,
            decision=BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_OWNED,
            reason_code="browser_capability_classification_owned_capability",
            owner="pr8_browser_capability_classification",
            safe_for_browser_capability_classification=True,
        )
    if normalized in FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES:
        return BrowserCapabilityClassificationCapabilityDecision(
            capability=normalized,
            decision=BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN,
            reason_code=(
                "browser_capability_classification_forbidden_authority_boundary"
            ),
            owner="external_acceptance_authority",
            safe_for_browser_capability_classification=False,
        )
    return BrowserCapabilityClassificationCapabilityDecision(
        capability=normalized,
        decision=BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN,
        reason_code="browser_capability_classification_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_browser_capability_classification=False,
    )
