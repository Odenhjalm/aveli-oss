from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

BROWSER_COMPARISON_PROJECTION_CAPABILITY_OWNED = (
    "browser_comparison_projection_owned"
)
BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN = (
    "browser_comparison_projection_forbidden"
)

OWNED_BROWSER_COMPARISON_PROJECTION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "browser.comparison": "Browser validation evidence comparison.",
            "browser_comparison.identity": "Browser comparison identity.",
            "browser_comparison.lifecycle": "Browser comparison lifecycle.",
            "browser_comparison.composition": "Browser comparison composition.",
            "browser_comparison.metadata": "Browser comparison metadata.",
            "browser_comparison.audit": "Browser comparison audit.",
            "browser_comparison.persistence": "In-memory browser comparison persistence.",
            "browser_comparison.difference_recording": "Deterministic browser difference recording.",
            "support.projection": "Support posture projection.",
            "support_projection.identity": "Support projection identity.",
            "support_projection.lifecycle": "Support projection lifecycle.",
            "support_projection.composition": "Support projection composition.",
            "support_projection.metadata": "Support projection metadata.",
            "support_projection.audit": "Support projection audit.",
            "support_projection.persistence": "In-memory support projection persistence.",
            "support_projection.summary": "Deterministic support posture summary.",
        }
    )
)

FORBIDDEN_BROWSER_COMPARISON_PROJECTION_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "acceptance.evidence.creation": "Acceptance Evidence generation remains Acceptance Evidence authority.",
            "acceptance.evidence.truth": "Acceptance Evidence truth remains Acceptance Evidence authority.",
            "acceptance.evidence.verification": "Evidence verification remains Acceptance Evidence authority.",
            "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
            "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
            "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
            "browser.preference": "Browser preference is forbidden by Browser Neutrality.",
            "browser.ranking": "Browser ranking is forbidden.",
            "browser.scoring": "Browser scoring is forbidden.",
            "capability.classification": "Capability classification remains PR8.4 authority.",
            "chromium.truth": "Chromium must not become product truth.",
            "chromium.validation": "Chromium validation remains PR8.6 authority.",
            "cross_browser.evidence.truth": "Cross-Browser Evidence truth remains PR8.5 authority.",
            "firefox.truth": "Firefox must not become product truth.",
            "firefox.validation": "Firefox validation remains PR8.7 authority.",
            "frontend.truth": "Frontend truth remains source-product authority.",
            "product.support.activation": "Product support activation is outside PR8.9.",
            "product.truth": "Product truth remains source-product authority.",
            "production.mutation": "Production mutation is forbidden.",
            "production.readiness": "Production readiness is PR8.10 authority.",
            "source_product.truth": "Source-product truth remains source-product authority.",
            "webkit.truth": "WebKit must not become product truth.",
            "webkit.validation": "WebKit validation remains PR8.8 authority.",
        }
    )
)


@dataclass(frozen=True, slots=True)
class BrowserComparisonProjectionCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_browser_comparison_projection: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_browser_comparison_projection": (
                self.safe_for_browser_comparison_projection
            ),
        }


def classify_browser_comparison_projection_capability(
    capability: str,
) -> BrowserComparisonProjectionCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_BROWSER_COMPARISON_PROJECTION_CAPABILITIES:
        return BrowserComparisonProjectionCapabilityDecision(
            capability=normalized,
            decision=BROWSER_COMPARISON_PROJECTION_CAPABILITY_OWNED,
            reason_code="browser_comparison_projection_owned_capability",
            owner="pr8_browser_comparison_support_projection",
            safe_for_browser_comparison_projection=True,
        )
    if normalized in FORBIDDEN_BROWSER_COMPARISON_PROJECTION_CAPABILITIES:
        return BrowserComparisonProjectionCapabilityDecision(
            capability=normalized,
            decision=BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN,
            reason_code=(
                "browser_comparison_projection_forbidden_authority_boundary"
            ),
            owner="external_acceptance_authority",
            safe_for_browser_comparison_projection=False,
        )
    return BrowserComparisonProjectionCapabilityDecision(
        capability=normalized,
        decision=BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN,
        reason_code="browser_comparison_projection_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_browser_comparison_projection=False,
    )
