from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

LONG_SESSION_MATRIX_CAPABILITY_OWNED = "long_session_matrix_owned"
LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN = "long_session_matrix_forbidden"

OWNED_LONG_SESSION_MATRIX_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "long_session.duration_identity": "Validation duration identity.",
        "long_session.duration_metadata": "Validation duration metadata.",
        "long_session.duration_lifecycle": "Validation duration lifecycle.",
        "long_session.scenario_identity": "Validation scenario identity.",
        "long_session.scenario_registry": "Validation scenario registry.",
        "long_session.validation_grouping": "Validation grouping.",
        "long_session.validation_admission": "Validation admission.",
        "long_session.scheduling_metadata": "Validation scheduling metadata.",
        "long_session.validation_registry": "Long Session Matrix registry.",
    }
)

FORBIDDEN_LONG_SESSION_MATRIX_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.execution": "Browser execution is PR.8 runtime authority.",
        "operational.confidence": "Operational Confidence is PR9.8 authority.",
        "operational.observation": "Operational Observation is PR9.4 authority.",
        "performance.measurement": "Performance measurement is not PR9.2 authority.",
        "product.behavior": "Live Classroom owns product behavior.",
        "production.mutation": "Production mutation is forbidden.",
        "recovery.validation": "Recovery Validation is PR9.7 authority.",
        "release.readiness": "Release Readiness Projection is PR9.9 authority.",
        "resource.observation": "Resource Observation is PR9.5 authority.",
        "validation.execution": "Validation execution is not PR9.2 authority.",
    }
)


@dataclass(frozen=True, slots=True)
class LongSessionMatrixCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_long_session_matrix: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_long_session_matrix": self.safe_for_long_session_matrix,
        }


def classify_long_session_matrix_capability(
    capability: str,
) -> LongSessionMatrixCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_LONG_SESSION_MATRIX_CAPABILITIES:
        return LongSessionMatrixCapabilityDecision(
            capability=normalized,
            decision=LONG_SESSION_MATRIX_CAPABILITY_OWNED,
            reason_code="long_session_matrix_owned_capability",
            owner="pr9_long_session_matrix",
            safe_for_long_session_matrix=True,
        )
    if normalized in FORBIDDEN_LONG_SESSION_MATRIX_CAPABILITIES:
        return LongSessionMatrixCapabilityDecision(
            capability=normalized,
            decision=LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN,
            reason_code="long_session_matrix_forbidden_authority_boundary",
            owner="external_acceptance_or_operational_authority",
            safe_for_long_session_matrix=False,
        )
    return LongSessionMatrixCapabilityDecision(
        capability=normalized,
        decision=LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN,
        reason_code="long_session_matrix_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_long_session_matrix=False,
    )


def classify_long_session_matrix_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[LongSessionMatrixCapabilityDecision, ...]:
    return tuple(
        classify_long_session_matrix_capability(capability)
        for capability in capabilities
    )
