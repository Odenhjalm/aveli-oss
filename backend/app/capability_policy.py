from __future__ import annotations

from dataclasses import dataclass
from typing import Any


DENY = "deny"
PASS_THROUGH_NO_DECISION = "pass_through_no_decision"
APPROVED_CAPABILITY_POLICY_DECISIONS = frozenset(
    {
        DENY,
        PASS_THROUGH_NO_DECISION,
    }
)
FORBIDDEN_CAPABILITY_POLICY_DECISIONS = frozenset(
    {
        "allow",
        "grant",
        "authorize",
        "authenticate",
        "trusted",
        "verified",
        "entitled",
        "settled",
    }
)

APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES = frozenset(
    {
        "canonical_production_web",
        "ios_external_beta_readonly",
        "untrusted",
    }
)

SAFE_OBSERVABILITY_FIELDS = frozenset(
    {
        "request_id",
        "method",
        "path_observed",
        "route_template",
        "route_group",
        "contract_owner",
        "capabilities",
        "risk_categories",
        "runtime_posture",
        "decision",
        "deny_category",
        "reason_code",
        "safe_response_category",
        "pre_body_denied",
        "registry_version",
    }
)


@dataclass(frozen=True, slots=True)
class CapabilityPolicyRecordView:
    route_group: str
    contract_owner: str
    capabilities: tuple[str, ...]
    risk_categories: tuple[str, ...]
    middleware_consumption_status: str
    enforcement_scope: str
    pre_body_hard_deny: bool
    deny_categories: tuple[str, ...]
    runtime_posture_decisions: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", tuple(self.capabilities))
        object.__setattr__(self, "risk_categories", tuple(self.risk_categories))
        object.__setattr__(self, "deny_categories", tuple(self.deny_categories))
        object.__setattr__(
            self,
            "runtime_posture_decisions",
            tuple(self.runtime_posture_decisions),
        )
        posture_names = {
            posture for posture, _decision in self.runtime_posture_decisions
        }
        unknown_postures = posture_names - APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES
        if unknown_postures:
            raise ValueError("capability policy record view contains unknown posture")
        if "deny_unknown_route" in self.deny_categories:
            raise ValueError("unknown-route denial is not available to evaluator")
        if any(
            decision == "deny_unknown_route"
            for _posture, decision in self.runtime_posture_decisions
        ):
            raise ValueError("unknown-route denial is not available to evaluator")
        if any(
            decision != "no_reduction" and not decision.startswith("deny_")
            for _posture, decision in self.runtime_posture_decisions
        ):
            raise ValueError("capability policy decisions must be reductive only")


@dataclass(frozen=True, slots=True)
class CapabilityPolicyEvaluationInput:
    method: str
    path_observed: str
    route_template: str | None
    record_view: CapabilityPolicyRecordView | None
    runtime_posture: str
    registry_version: str
    request_id: str | None = None

    def __post_init__(self) -> None:
        if self.record_view is not None and not isinstance(
            self.record_view,
            CapabilityPolicyRecordView,
        ):
            raise TypeError(
                "capability policy evaluator accepts only CapabilityPolicyRecordView"
            )


@dataclass(frozen=True, slots=True)
class CapabilityPolicyEvaluationResult:
    decision: str
    deny_category: str | None
    reason_code: str
    safe_response_category: str
    pre_body_denied: bool
    observability_event: dict[str, Any]

    def __post_init__(self) -> None:
        if self.decision not in APPROVED_CAPABILITY_POLICY_DECISIONS:
            raise ValueError("capability policy decision is not deny-only")
        if self.decision in FORBIDDEN_CAPABILITY_POLICY_DECISIONS:
            raise ValueError("capability policy decision grants authority")
        if self.decision == PASS_THROUGH_NO_DECISION and self.pre_body_denied:
            raise ValueError("pass-through cannot be represented as denial")
        if self.decision == DENY and not self.pre_body_denied:
            raise ValueError("deny decision must be pre-body denied")


def evaluate_capability_policy(
    evaluation_input: CapabilityPolicyEvaluationInput,
) -> CapabilityPolicyEvaluationResult:
    if not isinstance(evaluation_input, CapabilityPolicyEvaluationInput):
        raise TypeError(
            "capability policy evaluator accepts only CapabilityPolicyEvaluationInput"
        )

    method = evaluation_input.method.strip().upper()
    record_view = evaluation_input.record_view
    if record_view is None:
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_unknown_route_no_decision",
            record_view=None,
        )

    if record_view.middleware_consumption_status != "future_deny_only_candidate":
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_not_middleware_ready",
            record_view=record_view,
        )

    if record_view.enforcement_scope != "future_pre_body_deny_only":
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_classification_only",
            record_view=record_view,
        )

    if (
        evaluation_input.runtime_posture
        not in APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES
    ):
        if _is_quarantined_legacy_default_deny(record_view):
            return _deny(
                evaluation_input,
                method=method,
                record_view=record_view,
                deny_category="deny_legacy_surface",
                reason_code="capability_policy_unknown_posture_legacy_deny",
            )
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_unknown_runtime_posture_no_decision",
            record_view=record_view,
        )

    if not record_view.pre_body_hard_deny:
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_pre_body_hard_deny_disabled",
            record_view=record_view,
        )

    posture_decision = dict(record_view.runtime_posture_decisions).get(
        evaluation_input.runtime_posture
    )
    if not posture_decision or not posture_decision.startswith("deny_"):
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_no_matching_posture_deny",
            record_view=record_view,
        )

    if posture_decision not in record_view.deny_categories:
        return _pass_through(
            evaluation_input,
            method=method,
            reason_code="capability_policy_posture_deny_category_unlisted",
            record_view=record_view,
        )

    return _deny(
        evaluation_input,
        method=method,
        record_view=record_view,
        deny_category=posture_decision,
        reason_code="capability_policy_posture_deny",
    )


def _is_quarantined_legacy_default_deny(
    record_view: CapabilityPolicyRecordView,
) -> bool:
    return (
        record_view.pre_body_hard_deny
        and record_view.capabilities == ("legacy_fail_closed",)
        and "deny_legacy_surface" in record_view.deny_categories
        and {
            decision for _posture, decision in record_view.runtime_posture_decisions
        }
        == {"deny_legacy_surface"}
    )


def _pass_through(
    evaluation_input: CapabilityPolicyEvaluationInput,
    *,
    method: str,
    reason_code: str,
    record_view: CapabilityPolicyRecordView | None,
) -> CapabilityPolicyEvaluationResult:
    return CapabilityPolicyEvaluationResult(
        decision=PASS_THROUGH_NO_DECISION,
        deny_category=None,
        reason_code=reason_code,
        safe_response_category="pass_through_no_response",
        pre_body_denied=False,
        observability_event=_observability_event(
            evaluation_input,
            method=method,
            record_view=record_view,
            decision=PASS_THROUGH_NO_DECISION,
            deny_category=None,
            reason_code=reason_code,
            safe_response_category="pass_through_no_response",
            pre_body_denied=False,
        ),
    )


def _deny(
    evaluation_input: CapabilityPolicyEvaluationInput,
    *,
    method: str,
    record_view: CapabilityPolicyRecordView,
    deny_category: str,
    reason_code: str,
) -> CapabilityPolicyEvaluationResult:
    return CapabilityPolicyEvaluationResult(
        decision=DENY,
        deny_category=deny_category,
        reason_code=reason_code,
        safe_response_category="forbidden",
        pre_body_denied=True,
        observability_event=_observability_event(
            evaluation_input,
            method=method,
            record_view=record_view,
            decision=DENY,
            deny_category=deny_category,
            reason_code=reason_code,
            safe_response_category="forbidden",
            pre_body_denied=True,
        ),
    )


def _observability_event(
    evaluation_input: CapabilityPolicyEvaluationInput,
    *,
    method: str,
    record_view: CapabilityPolicyRecordView | None,
    decision: str,
    deny_category: str | None,
    reason_code: str,
    safe_response_category: str,
    pre_body_denied: bool,
) -> dict[str, Any]:
    route_template = evaluation_input.route_template
    route_group = None
    contract_owner = None
    capabilities: tuple[str, ...] = ()
    risk_categories: tuple[str, ...] = ()
    if record_view is not None:
        route_group = record_view.route_group
        contract_owner = record_view.contract_owner
        capabilities = tuple(record_view.capabilities)
        risk_categories = tuple(record_view.risk_categories)

    event = {
        "request_id": evaluation_input.request_id,
        "method": method,
        "path_observed": evaluation_input.path_observed,
        "route_template": route_template,
        "route_group": route_group,
        "contract_owner": contract_owner,
        "capabilities": capabilities,
        "risk_categories": risk_categories,
        "runtime_posture": evaluation_input.runtime_posture,
        "decision": decision,
        "deny_category": deny_category,
        "reason_code": reason_code,
        "safe_response_category": safe_response_category,
        "pre_body_denied": pre_body_denied,
        "registry_version": evaluation_input.registry_version,
    }
    if set(event) != SAFE_OBSERVABILITY_FIELDS:
        raise ValueError("capability policy observability event shape drift")
    return event
