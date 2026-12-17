from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

CROSS_BROWSER_EVIDENCE_CAPABILITY_OWNED = "cross_browser_evidence_owned"
CROSS_BROWSER_EVIDENCE_CAPABILITY_FORBIDDEN = "cross_browser_evidence_forbidden"

OWNED_CROSS_BROWSER_EVIDENCE_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "evidence.composition_identity": "Browser-aware evidence composition identity.",
        "evidence.browser_metadata": "Browser-aware evidence metadata.",
        "evidence.lifecycle": "Cross-browser evidence composition lifecycle.",
        "evidence.correlation": "Evidence correlation across browser engines.",
        "evidence.composition": "Evidence composition without evidence creation.",
        "evidence.audit": "Cross-browser evidence composition audit.",
        "evidence.persistence": "In-memory cross-browser evidence persistence.",
        "evidence.classification_link": "Link to PR8.4 capability classification.",
    }
)

FORBIDDEN_CROSS_BROWSER_EVIDENCE_CAPABILITIES: Mapping[str, str] = (
    MappingProxyType(
        {
            "acceptance.evidence.identity": "Acceptance Evidence authority owns evidence identity.",
            "acceptance.evidence.creation": "Evidence generation remains Acceptance Evidence authority.",
            "acceptance.evidence.verification": "Evidence verification remains Acceptance Evidence authority.",
            "acceptance.evidence.retention": "Evidence retention remains Acceptance Evidence authority.",
            "acceptance.evidence.redaction": "Evidence redaction remains Acceptance Evidence authority.",
            "acceptance.truth": "Acceptance truth remains Acceptance Platform authority.",
            "browser.admission": "Browser admission remains PR8.2 Browser Matrix authority.",
            "browser.execution": "Browser execution remains PR8.3 Runtime Orchestration authority.",
            "browser.comparison": "Browser comparison is PR8.9 authority.",
            "browser.scoring": "Browser scoring is forbidden in PR8.5.",
            "browser.ranking": "Browser ranking is forbidden in PR8.5.",
            "capability.classification": "Capability classification remains PR8.4 authority.",
            "product.truth": "Product truth remains source-product authority.",
            "production.mutation": "Production mutation is forbidden.",
            "support.projection": "Support projection is PR8.9 authority.",
        }
    )
)


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_cross_browser_evidence: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_cross_browser_evidence": (
                self.safe_for_cross_browser_evidence
            ),
        }


def classify_cross_browser_evidence_capability(
    capability: str,
) -> CrossBrowserEvidenceCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_CROSS_BROWSER_EVIDENCE_CAPABILITIES:
        return CrossBrowserEvidenceCapabilityDecision(
            capability=normalized,
            decision=CROSS_BROWSER_EVIDENCE_CAPABILITY_OWNED,
            reason_code="cross_browser_evidence_owned_capability",
            owner="pr8_cross_browser_evidence_model",
            safe_for_cross_browser_evidence=True,
        )
    if normalized in FORBIDDEN_CROSS_BROWSER_EVIDENCE_CAPABILITIES:
        return CrossBrowserEvidenceCapabilityDecision(
            capability=normalized,
            decision=CROSS_BROWSER_EVIDENCE_CAPABILITY_FORBIDDEN,
            reason_code="cross_browser_evidence_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_cross_browser_evidence=False,
        )
    return CrossBrowserEvidenceCapabilityDecision(
        capability=normalized,
        decision=CROSS_BROWSER_EVIDENCE_CAPABILITY_FORBIDDEN,
        reason_code="cross_browser_evidence_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_cross_browser_evidence=False,
    )
