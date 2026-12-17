from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

VALIDATION_SCENARIO_CAPABILITY_OWNED = "validation_scenario_owned"
VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN = "validation_scenario_forbidden"

OWNED_VALIDATION_SCENARIO_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "validation_scenario.identity": "Scenario identity.",
        "validation_scenario.lifecycle": "Scenario lifecycle.",
        "validation_scenario.metadata": "Scenario metadata.",
        "validation_scenario.grouping": "Scenario grouping.",
        "validation_scenario.registry": "Scenario registry.",
        "validation_scenario.admission": "Scenario admission.",
        "validation_scenario.composition": "Scenario composition.",
        "validation_scenario.relationships": "Scenario relationships.",
        "validation_scenario.duration_binding": "Scenario-to-duration binding.",
    }
)

FORBIDDEN_VALIDATION_SCENARIO_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.execution": "Browser execution is PR.8 runtime authority.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.measurement": "Performance measurement is not PR9.3 authority.",
        "product.behavior": "Live Classroom owns product behavior.",
        "production.mutation": "Production mutation is forbidden.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "scenario.execution": "Scenario execution is not PR9.3 authority.",
        "validation.execution": "Validation execution is not PR9.3 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class ValidationScenarioCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_validation_scenario_matrix: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_validation_scenario_matrix": (
                self.safe_for_validation_scenario_matrix
            ),
        }


def classify_validation_scenario_capability(
    capability: str,
) -> ValidationScenarioCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_VALIDATION_SCENARIO_CAPABILITIES:
        return ValidationScenarioCapabilityDecision(
            capability=normalized,
            decision=VALIDATION_SCENARIO_CAPABILITY_OWNED,
            reason_code="validation_scenario_owned_capability",
            owner="pr9_validation_scenario_matrix",
            safe_for_validation_scenario_matrix=True,
        )
    if normalized in FORBIDDEN_VALIDATION_SCENARIO_CAPABILITIES:
        return ValidationScenarioCapabilityDecision(
            capability=normalized,
            decision=VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN,
            reason_code="validation_scenario_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_validation_scenario_matrix=False,
        )
    return ValidationScenarioCapabilityDecision(
        capability=normalized,
        decision=VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN,
        reason_code="validation_scenario_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_validation_scenario_matrix=False,
    )


def classify_validation_scenario_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[ValidationScenarioCapabilityDecision, ...]:
    return tuple(
        classify_validation_scenario_capability(capability)
        for capability in capabilities
    )
