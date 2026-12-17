from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

CROSS_BROWSER_ORCHESTRATION_CAPABILITY_OWNED = "cross_browser_orchestration_owned"
CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN = (
    "cross_browser_orchestration_forbidden"
)

OWNED_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "execution.identity": "Browser execution identity.",
            "execution.scheduling": "Browser execution scheduling.",
            "execution.sequencing": "Browser execution order.",
            "execution.orchestration": "Cross-browser execution orchestration.",
            "execution.coordination": "Browser execution coordination.",
            "execution.lifecycle": "Browser execution lifecycle.",
            "execution.registry": "Browser execution registry.",
            "execution.cleanup_attachment": "Cleanup attachment verification.",
            "pr7.runner.delegation": "Delegation to the canonical PR.7 runner.",
        }
    )
)

FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
            "browser.behavior": "Browser behavior is observed by later phases, not owned.",
            "browser.capability_classification": "Capability classification is PR8.4 authority.",
            "capability.classification": "Capability classification is PR8.4 authority.",
            "acceptance.evidence": "Acceptance Evidence authority remains external.",
            "acceptance.comparison": "Browser comparison is PR8.9 authority.",
            "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
            "support.decision": "Support decisions are not runtime orchestration authority.",
            "support.projection": "Support projection is PR8.9 authority.",
            "product.truth": "Product truth remains source-product authority.",
            "production.mutation": "Production mutation is forbidden.",
        }
    )
)


@dataclass(frozen=True, slots=True)
class CrossBrowserOrchestrationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_cross_browser_orchestration: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_cross_browser_orchestration": (
                self.safe_for_cross_browser_orchestration
            ),
        }


def classify_cross_browser_orchestration_capability(
    capability: str,
) -> CrossBrowserOrchestrationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES:
        return CrossBrowserOrchestrationCapabilityDecision(
            capability=normalized,
            decision=CROSS_BROWSER_ORCHESTRATION_CAPABILITY_OWNED,
            reason_code="cross_browser_orchestration_owned_capability",
            owner="pr8_cross_browser_runtime_orchestration",
            safe_for_cross_browser_orchestration=True,
        )
    if normalized in FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES:
        return CrossBrowserOrchestrationCapabilityDecision(
            capability=normalized,
            decision=CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN,
            reason_code="cross_browser_orchestration_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_cross_browser_orchestration=False,
        )
    return CrossBrowserOrchestrationCapabilityDecision(
        capability=normalized,
        decision=CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN,
        reason_code="cross_browser_orchestration_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_cross_browser_orchestration=False,
    )
