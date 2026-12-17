from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

CONTINUITY_VALIDATION_CAPABILITY_OWNED = "continuity_validation_owned"
CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN = "continuity_validation_forbidden"

OWNED_CONTINUITY_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "continuity_validation.identity": "Continuity validation identity.",
        "continuity_validation.lifecycle": "Continuity validation lifecycle.",
        "continuity_validation.metadata": "Continuity validation metadata.",
        "continuity_validation.registry": "Continuity validation registry.",
        "continuity_validation.admission": "Continuity validation admission.",
        "continuity_validation.timestamps": "Continuity validation timestamps.",
        "continuity_validation.persistence": "Continuity validation persistence.",
        "continuity_validation.audit": "Continuity validation audit.",
        "continuity_validation.domain": "Continuity validation domain registry.",
        "continuity_validation.status": "Continuity preservation status.",
        "continuity_validation.operational_binding": (
            "Operational Observation binding."
        ),
        "continuity_validation.resource_binding": "Resource Observation binding.",
    }
)

FORBIDDEN_CONTINUITY_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.quality": "PR9.6 never infers browser quality.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.diagnosis": "PR9.6 never diagnoses performance.",
        "performance.repair": "PR9.6 never repairs performance.",
        "performance.scoring": "PR9.6 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.6 never infers product quality.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "runtime.mutation": "PR9.6 never mutates runtime.",
        "runtime.ownership": "PR9.6 never owns runtime.",
    }
)


@dataclass(frozen=True, slots=True)
class ContinuityValidationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_continuity_validation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_continuity_validation": self.safe_for_continuity_validation,
        }


def classify_continuity_validation_capability(
    capability: str,
) -> ContinuityValidationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_CONTINUITY_VALIDATION_CAPABILITIES:
        return ContinuityValidationCapabilityDecision(
            capability=normalized,
            decision=CONTINUITY_VALIDATION_CAPABILITY_OWNED,
            reason_code="continuity_validation_owned_capability",
            owner="pr9_continuity_validation",
            safe_for_continuity_validation=True,
        )
    if normalized in FORBIDDEN_CONTINUITY_VALIDATION_CAPABILITIES:
        return ContinuityValidationCapabilityDecision(
            capability=normalized,
            decision=CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN,
            reason_code="continuity_validation_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_continuity_validation=False,
        )
    return ContinuityValidationCapabilityDecision(
        capability=normalized,
        decision=CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN,
        reason_code="continuity_validation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_continuity_validation=False,
    )


def classify_continuity_validation_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[ContinuityValidationCapabilityDecision, ...]:
    return tuple(
        classify_continuity_validation_capability(capability)
        for capability in capabilities
    )
