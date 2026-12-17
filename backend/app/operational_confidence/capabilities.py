from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

OPERATIONAL_CONFIDENCE_CAPABILITY_OWNED = "operational_confidence_owned"
OPERATIONAL_CONFIDENCE_CAPABILITY_FORBIDDEN = "operational_confidence_forbidden"

OWNED_OPERATIONAL_CONFIDENCE_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "operational_confidence.identity": "Operational confidence identity.",
        "operational_confidence.lifecycle": "Operational confidence lifecycle.",
        "operational_confidence.metadata": "Operational confidence metadata.",
        "operational_confidence.registry": "Operational confidence registry.",
        "operational_confidence.admission": "Operational confidence admission.",
        "operational_confidence.persistence": "Operational confidence persistence.",
        "operational_confidence.composition": "Evidence-derived composition.",
        "operational_confidence.audit": "Operational confidence audit.",
        "operational_confidence.history": "Operational confidence history.",
        "operational_confidence.projection_input": (
            "Release readiness projection input."
        ),
    }
)

FORBIDDEN_OPERATIONAL_CONFIDENCE_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.ranking": "PR9.8 never ranks browsers.",
        "browser.quality": "PR9.8 never infers browser quality.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "manual.confidence": "PR9.8 never accepts manual confidence.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.diagnosis": "PR9.8 never diagnoses performance.",
        "performance.repair": "PR9.8 never repairs performance.",
        "performance.scoring": "PR9.8 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.8 never infers product quality.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.decision": "Release authority owns release decisions.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "runtime.mutation": "PR9.8 never mutates runtime.",
        "runtime.ownership": "PR9.8 never owns runtime.",
        "validation.continuity": "Continuity Validation is PR9.6 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class OperationalConfidenceCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_operational_confidence: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_operational_confidence": (
                self.safe_for_operational_confidence
            ),
        }


def classify_operational_confidence_capability(
    capability: str,
) -> OperationalConfidenceCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_OPERATIONAL_CONFIDENCE_CAPABILITIES:
        return OperationalConfidenceCapabilityDecision(
            capability=normalized,
            decision=OPERATIONAL_CONFIDENCE_CAPABILITY_OWNED,
            reason_code="operational_confidence_owned_capability",
            owner="pr9_operational_confidence",
            safe_for_operational_confidence=True,
        )
    if normalized in FORBIDDEN_OPERATIONAL_CONFIDENCE_CAPABILITIES:
        return OperationalConfidenceCapabilityDecision(
            capability=normalized,
            decision=OPERATIONAL_CONFIDENCE_CAPABILITY_FORBIDDEN,
            reason_code="operational_confidence_forbidden_authority_boundary",
            owner="external_acceptance_operational_or_release_authority",
            safe_for_operational_confidence=False,
        )
    return OperationalConfidenceCapabilityDecision(
        capability=normalized,
        decision=OPERATIONAL_CONFIDENCE_CAPABILITY_FORBIDDEN,
        reason_code="operational_confidence_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_operational_confidence=False,
    )


def classify_operational_confidence_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[OperationalConfidenceCapabilityDecision, ...]:
    return tuple(
        classify_operational_confidence_capability(capability)
        for capability in capabilities
    )
