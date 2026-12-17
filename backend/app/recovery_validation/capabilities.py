from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

RECOVERY_VALIDATION_CAPABILITY_OWNED = "recovery_validation_owned"
RECOVERY_VALIDATION_CAPABILITY_FORBIDDEN = "recovery_validation_forbidden"

OWNED_RECOVERY_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "recovery_validation.identity": "Recovery validation identity.",
        "recovery_validation.lifecycle": "Recovery validation lifecycle.",
        "recovery_validation.metadata": "Recovery validation metadata.",
        "recovery_validation.registry": "Recovery validation registry.",
        "recovery_validation.admission": "Recovery validation admission.",
        "recovery_validation.timestamps": "Recovery validation timestamps.",
        "recovery_validation.persistence": "Recovery validation persistence.",
        "recovery_validation.audit": "Recovery validation audit.",
        "recovery_validation.domain": "Recovery validation domain registry.",
        "recovery_validation.status": "Recovery validation status.",
        "recovery_validation.operational_binding": "Operational Observation binding.",
        "recovery_validation.resource_binding": "Resource Observation binding.",
        "recovery_validation.continuity_binding": "Continuity Validation binding.",
    }
)

FORBIDDEN_RECOVERY_VALIDATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.quality": "PR9.7 never infers browser quality.",
        "continuity.validation": "Continuity Validation is PR9.6 authority.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.diagnosis": "PR9.7 never diagnoses performance.",
        "performance.repair": "PR9.7 never repairs performance.",
        "performance.scoring": "PR9.7 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.7 never infers product quality.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "runtime.mutation": "PR9.7 never mutates runtime.",
        "runtime.ownership": "PR9.7 never owns runtime.",
    }
)


@dataclass(frozen=True, slots=True)
class RecoveryValidationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_recovery_validation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_recovery_validation": self.safe_for_recovery_validation,
        }


def classify_recovery_validation_capability(
    capability: str,
) -> RecoveryValidationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_RECOVERY_VALIDATION_CAPABILITIES:
        return RecoveryValidationCapabilityDecision(
            capability=normalized,
            decision=RECOVERY_VALIDATION_CAPABILITY_OWNED,
            reason_code="recovery_validation_owned_capability",
            owner="pr9_recovery_validation",
            safe_for_recovery_validation=True,
        )
    if normalized in FORBIDDEN_RECOVERY_VALIDATION_CAPABILITIES:
        return RecoveryValidationCapabilityDecision(
            capability=normalized,
            decision=RECOVERY_VALIDATION_CAPABILITY_FORBIDDEN,
            reason_code="recovery_validation_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_recovery_validation=False,
        )
    return RecoveryValidationCapabilityDecision(
        capability=normalized,
        decision=RECOVERY_VALIDATION_CAPABILITY_FORBIDDEN,
        reason_code="recovery_validation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_recovery_validation=False,
    )


def classify_recovery_validation_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[RecoveryValidationCapabilityDecision, ...]:
    return tuple(
        classify_recovery_validation_capability(capability)
        for capability in capabilities
    )
