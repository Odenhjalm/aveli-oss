from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

BROWSER_MATRIX_CAPABILITY_OWNED = "browser_matrix_owned"
BROWSER_MATRIX_CAPABILITY_FORBIDDEN = "browser_matrix_forbidden"

OWNED_BROWSER_MATRIX_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "browser.identity": "Browser identity in the PR.8 matrix.",
        "browser.engine_identity": "Browser engine identity.",
        "browser.engine_family": "Engine family admission.",
        "browser.class": "Browser class admission.",
        "browser.admission": "Browser participation admission.",
        "browser.support_policy": "Support policy label for participation.",
        "browser.metadata": "Browser matrix metadata.",
        "browser.lifecycle": "Browser matrix lifecycle.",
        "browser.registry": "Browser matrix registry.",
    }
)

FORBIDDEN_BROWSER_MATRIX_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.truth": "Acceptance truth remains owned by Acceptance Platform.",
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence.",
        "acceptance.comparison": "Browser comparison is PR8.9 authority.",
        "browser.behavior": "Browser behavior is observed, not owned.",
        "browser.execution": "Browser execution is PR8.3+ orchestration authority.",
        "browser.orchestration": "Cross-browser orchestration is PR8.3 authority.",
        "capability.classification": "Capability classification is PR8.4 authority.",
        "cleanup.execution": "Cleanup remains Acceptance Trace cleanup authority.",
        "evidence.verification": "Evidence verification remains Evidence authority.",
        "product.truth": "Product truth remains source-product authority.",
        "production.mutation": "Production mutation is forbidden.",
    }
)


@dataclass(frozen=True, slots=True)
class BrowserMatrixCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_browser_matrix: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_browser_matrix": self.safe_for_browser_matrix,
        }


def classify_browser_matrix_capability(
    capability: str,
) -> BrowserMatrixCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_BROWSER_MATRIX_CAPABILITIES:
        return BrowserMatrixCapabilityDecision(
            capability=normalized,
            decision=BROWSER_MATRIX_CAPABILITY_OWNED,
            reason_code="browser_matrix_owned_capability",
            owner="pr8_browser_matrix",
            safe_for_browser_matrix=True,
        )
    if normalized in FORBIDDEN_BROWSER_MATRIX_CAPABILITIES:
        return BrowserMatrixCapabilityDecision(
            capability=normalized,
            decision=BROWSER_MATRIX_CAPABILITY_FORBIDDEN,
            reason_code="browser_matrix_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_browser_matrix=False,
        )
    return BrowserMatrixCapabilityDecision(
        capability=normalized,
        decision=BROWSER_MATRIX_CAPABILITY_FORBIDDEN,
        reason_code="browser_matrix_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_browser_matrix=False,
    )


def classify_browser_matrix_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[BrowserMatrixCapabilityDecision, ...]:
    return tuple(
        classify_browser_matrix_capability(capability)
        for capability in capabilities
    )
