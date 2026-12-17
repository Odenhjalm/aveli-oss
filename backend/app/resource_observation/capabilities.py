from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

RESOURCE_OBSERVATION_CAPABILITY_OWNED = "resource_observation_owned"
RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN = "resource_observation_forbidden"

OWNED_RESOURCE_OBSERVATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "resource_observation.identity": "Resource observation identity.",
        "resource_observation.lifecycle": "Resource observation lifecycle.",
        "resource_observation.metadata": "Resource observation metadata.",
        "resource_observation.registry": "Resource observation registry.",
        "resource_observation.admission": "Resource observation admission.",
        "resource_observation.timestamps": "Resource observation timestamps.",
        "resource_observation.persistence": "Resource observation persistence.",
        "resource_observation.audit": "Resource observation audit.",
        "resource_observation.domain": "Resource observation domain registry.",
        "resource_observation.operational_binding": (
            "Operational Observation binding."
        ),
    }
)

FORBIDDEN_RESOURCE_OBSERVATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.quality": "PR9.5 never infers browser quality.",
        "continuity.validation": "Continuity Validation is PR9.6 authority.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.diagnosis": "PR9.5 never diagnoses performance.",
        "performance.repair": "PR9.5 never repairs performance.",
        "performance.scoring": "PR9.5 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.5 never infers product quality.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "runtime.mutation": "PR9.5 never mutates runtime.",
        "runtime.ownership": "PR9.5 never owns runtime.",
    }
)


@dataclass(frozen=True, slots=True)
class ResourceObservationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_resource_observation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_resource_observation": self.safe_for_resource_observation,
        }


def classify_resource_observation_capability(
    capability: str,
) -> ResourceObservationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_RESOURCE_OBSERVATION_CAPABILITIES:
        return ResourceObservationCapabilityDecision(
            capability=normalized,
            decision=RESOURCE_OBSERVATION_CAPABILITY_OWNED,
            reason_code="resource_observation_owned_capability",
            owner="pr9_resource_observation",
            safe_for_resource_observation=True,
        )
    if normalized in FORBIDDEN_RESOURCE_OBSERVATION_CAPABILITIES:
        return ResourceObservationCapabilityDecision(
            capability=normalized,
            decision=RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN,
            reason_code="resource_observation_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_resource_observation=False,
        )
    return ResourceObservationCapabilityDecision(
        capability=normalized,
        decision=RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN,
        reason_code="resource_observation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_resource_observation=False,
    )


def classify_resource_observation_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[ResourceObservationCapabilityDecision, ...]:
    return tuple(
        classify_resource_observation_capability(capability)
        for capability in capabilities
    )
