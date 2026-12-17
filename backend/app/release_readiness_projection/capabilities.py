from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

RELEASE_READINESS_CAPABILITY_OWNED = "release_readiness_owned"
RELEASE_READINESS_CAPABILITY_FORBIDDEN = "release_readiness_forbidden"

OWNED_RELEASE_READINESS_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "release_readiness.identity": "Release readiness projection identity.",
        "release_readiness.lifecycle": "Release readiness projection lifecycle.",
        "release_readiness.metadata": "Release readiness projection metadata.",
        "release_readiness.registry": "Release readiness projection registry.",
        "release_readiness.admission": "Release readiness projection admission.",
        "release_readiness.persistence": "Release readiness projection persistence.",
        "release_readiness.projection": "Operational-confidence-derived projection.",
        "release_readiness.audit": "Release readiness projection audit.",
        "release_readiness.consumption_boundary": "Release-owner review boundary.",
        "release_readiness.operational_confidence_binding": (
            "Operational Confidence consumption binding."
        ),
    }
)

FORBIDDEN_RELEASE_READINESS_CAPABILITIES: Mapping[str, str] = MappingProxyType(
    {
        "acceptance.evidence": "Acceptance Evidence Authority owns evidence truth.",
        "acceptance.runtime": "Acceptance Runtime owns runtime execution.",
        "acceptance.truth": "Acceptance Platform owns acceptance truth.",
        "browser.behavior": "Browser behavior remains PR.8/browser-owned.",
        "browser.quality": "PR9.9 never infers browser quality.",
        "browser.ranking": "PR9.9 never ranks browsers.",
        "deployment.authority": "Deployment authority remains external.",
        "deployment.decision": "Deployment decisions are outside PR.9.",
        "feature.activation": "Product and release authorities own activation.",
        "operational_confidence.composition": (
            "Operational Confidence composition is PR9.8 authority."
        ),
        "performance.diagnosis": "PR9.9 never diagnoses performance.",
        "performance.repair": "PR9.9 never repairs performance.",
        "performance.scoring": "PR9.9 never scores performance.",
        "product.behavior": "Live Classroom owns product behavior.",
        "product.quality": "PR9.9 never infers product quality.",
        "release.authority": "Release authority owns release decisions.",
        "release.decision": "Release authority owns release decisions.",
        "rollback.authority": "Release and operations authority own rollback.",
        "runtime.mutation": "PR9.9 never mutates runtime.",
        "runtime.ownership": "PR9.9 never owns runtime.",
    }
)


@dataclass(frozen=True, slots=True)
class ReleaseReadinessCapabilityDecision:
    capability: str
    decision: str
    reason_code: str
    owner: str
    safe_for_release_readiness: bool

    def as_safe_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "decision": self.decision,
            "reason_code": self.reason_code,
            "owner": self.owner,
            "safe_for_release_readiness": self.safe_for_release_readiness,
        }


def classify_release_readiness_capability(
    capability: str,
) -> ReleaseReadinessCapabilityDecision:
    normalized = str(capability or "").strip().lower()
    if normalized in OWNED_RELEASE_READINESS_CAPABILITIES:
        return ReleaseReadinessCapabilityDecision(
            capability=normalized,
            decision=RELEASE_READINESS_CAPABILITY_OWNED,
            reason_code="release_readiness_owned_capability",
            owner="pr9_release_readiness_projection",
            safe_for_release_readiness=True,
        )
    if normalized in FORBIDDEN_RELEASE_READINESS_CAPABILITIES:
        return ReleaseReadinessCapabilityDecision(
            capability=normalized,
            decision=RELEASE_READINESS_CAPABILITY_FORBIDDEN,
            reason_code="release_readiness_forbidden_authority_boundary",
            owner="external_acceptance_operational_or_release_authority",
            safe_for_release_readiness=False,
        )
    return ReleaseReadinessCapabilityDecision(
        capability=normalized,
        decision=RELEASE_READINESS_CAPABILITY_FORBIDDEN,
        reason_code="release_readiness_unknown_capability_fail_closed",
        owner="unknown",
        safe_for_release_readiness=False,
    )


def classify_release_readiness_capabilities(
    capabilities: tuple[str, ...] | list[str] | set[str],
) -> tuple[ReleaseReadinessCapabilityDecision, ...]:
    return tuple(
        classify_release_readiness_capability(capability)
        for capability in capabilities
    )
