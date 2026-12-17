from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

OPERATIONAL_OBSERVATION_CAPABILITY_OWNED = "operational_observation_owned"
OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN = "operational_observation_forbidden"

OWNED_OPERATIONAL_OBSERVATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "operational_observation.identity": "Observation identity.",
        "operational_observation.lifecycle": "Observation lifecycle.",
        "operational_observation.metadata": "Observation metadata.",
        "operational_observation.registry": "Observation registry.",
        "operational_observation.admission": "Observation admission.",
        "operational_observation.timestamps": "Observation timestamps.",
        "operational_observation.persistence": "Observation persistence.",
        "operational_observation.audit": "Observation audit.",
        "operational_observation.scenario_binding": "Scenario binding.",
        "operational_observation.trace_binding": "Acceptance Trace binding.",
    }
)

FORBIDDEN_OPERATIONAL_OBSERVATION_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.execution": "Browser execution is PR.8 runtime authority.",
        "continuity.validation": "Continuity Validation is PR9.6 authority.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "performance.diagnosis": "PR9.4 never diagnoses performance.",
        "performance.repair": "PR9.4 never repairs performance.",
        "performance.scoring": "PR9.4 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.4 never infers product quality.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "runtime.mutation": "PR9.4 never mutates runtime.",
        "runtime.ownership": "PR9.4 never owns runtime.",
    }
)


@dataclass(frozen=True, slots=True)
class OperationalObservationCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_operational_observation: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_operational_observation": (
                self.safe_for_operational_observation
            ),
        }


def classify_operational_observation_capability(
    capability: str,
) -> OperationalObservationCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_OPERATIONAL_OBSERVATION_CAPABILITIES:
        return OperationalObservationCapabilityDecision(
            capability=normalized,
            decision=OPERATIONAL_OBSERVATION_CAPABILITY_OWNED,
            reason_code="operational_observation_owned_capability",
            owner="pr9_operational_observation_runtime",
            safe_for_operational_observation=True,
        )
    if normalized in FORBIDDEN_OPERATIONAL_OBSERVATION_CAPABILITIES:
        return OperationalObservationCapabilityDecision(
            capability=normalized,
            decision=OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN,
            reason_code="operational_observation_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_operational_observation=False,
        )
    return OperationalObservationCapabilityDecision(
        capability=normalized,
        decision=OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN,
        reason_code="operational_observation_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_operational_observation=False,
    )


def classify_operational_observation_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[OperationalObservationCapabilityDecision, ...]:
    return tuple(
        classify_operational_observation_capability(capability)
        for capability in capabilities
    )
