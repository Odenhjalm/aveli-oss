from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

RUNTIME_CAPABILITY_SUPPORTED = "runtime_harness_supported"
RUNTIME_CAPABILITY_FORBIDDEN = "runtime_harness_forbidden"

OWNED_RUNTIME_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "runtime.execution_session": "Execution session representation.",
        "runtime.execution_context": "Execution context binding.",
        "runtime.lifecycle": "Runtime lifecycle transitions.",
        "runtime.coordination": "Execution coordination substrate.",
        "runtime.capability_check": "Runtime capability classification.",
        "runtime.audit": "Runtime audit event append.",
        "runtime.orchestration_metadata": "Runtime orchestration metadata.",
    }
)

FORBIDDEN_RUNTIME_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "trace.identity": "Trace identity remains owned by Acceptance Trace Authority.",
        "trace.execution": "Acceptance trace execution is not SAF.6 harness authority.",
        "environment.provisioning": "Environment provisioning is not runtime harness authority.",
        "resource.provisioning": "Resource provisioning is not runtime harness authority.",
        "resource.creation": "Resource creation is not runtime harness authority.",
        "identity.creation": "Synthetic identity creation is not runtime harness authority.",
        "provider_room.creation": "Provider room creation is not runtime harness authority.",
        "payment.runtime": "Payment runtime is outside SAF.6.",
        "cleanup.runtime": "Cleanup runtime remains outside SAF.6.",
        "evidence.runtime": "Evidence runtime remains SAF.7 or later.",
        "retention": "Retention is not runtime harness authority.",
        "visibility": "Visibility is not runtime harness authority.",
        "production.interaction": "Production interaction is forbidden.",
        "staging.execution": "Staging execution is forbidden in SAF.6.",
    }
)


@dataclass(frozen=True, slots=True)
class RuntimeCapabilityClassification:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_runtime_harness: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_runtime_harness": self.safe_for_runtime_harness,
        }


def classify_runtime_capability(capability: str) -> RuntimeCapabilityClassification:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_RUNTIME_CAPABILITIES:
        return RuntimeCapabilityClassification(
            capability=normalized,
            decision=RUNTIME_CAPABILITY_SUPPORTED,
            reason_code="runtime_harness_owned_capability",
            owner="acceptance_runtime_harness",
            safe_for_runtime_harness=True,
        )
    if normalized in FORBIDDEN_RUNTIME_CAPABILITIES:
        return RuntimeCapabilityClassification(
            capability=normalized,
            decision=RUNTIME_CAPABILITY_FORBIDDEN,
            reason_code="runtime_harness_forbidden_authority_boundary",
            owner="external_acceptance_authority",
            safe_for_runtime_harness=False,
        )
    return RuntimeCapabilityClassification(
        capability=normalized,
        decision=RUNTIME_CAPABILITY_FORBIDDEN,
        reason_code="runtime_harness_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_runtime_harness=False,
    )


def classify_runtime_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[RuntimeCapabilityClassification, ...]:
    return tuple(classify_runtime_capability(capability) for capability in capabilities)
