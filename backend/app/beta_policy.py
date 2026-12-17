from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class BetaPolicyDecisionValue(str, Enum):
    ALLOW_NON_BETA_RUNTIME = "allow_non_beta_runtime"
    ALLOW_PUBLIC_READ = "allow_public_read"
    ALLOW_AUTH_READ_FILTERED = "allow_auth_read_filtered"
    ALLOW_INTRO_READ_ONLY = "allow_intro_read_only"
    DENY_BETA_WRITE = "deny_beta_write"
    DENY_BETA_PURCHASE = "deny_beta_purchase"
    DENY_BETA_PREMIUM = "deny_beta_premium"
    DENY_BETA_PRIVILEGED = "deny_beta_privileged"
    DENY_BETA_UPLOAD = "deny_beta_upload"
    DENY_UNKNOWN_BETA_CONTEXT = "deny_unknown_beta_context"
    DENY_UNKNOWN_ROUTE = "deny_unknown_route"
    DENY_UNTRUSTED_SEGMENT = "deny_untrusted_segment"


class BetaRiskCategory(str, Enum):
    PUBLIC_READ = "public_read"
    AUTH_READ_FILTERED = "auth_read_filtered"
    INTRO_READ_ONLY = "intro_read_only"
    WRITE_CAPABLE = "write_capable"
    PURCHASE_OR_BILLING = "purchase_or_billing"
    PREMIUM_CONTENT = "premium_content"
    PRIVILEGED_ADMIN = "privileged_admin"
    PRIVILEGED_TEACHER = "privileged_teacher"
    UPLOAD_OR_MEDIA_MUTATION = "upload_or_media_mutation"
    PROFILE_OR_ONBOARDING_WRITE = "profile_or_onboarding_write"
    WEBHOOK_OR_SYSTEM = "webhook_or_system"
    OBSERVABILITY_OR_MCP = "observability_or_mcp"
    UNKNOWN = "unknown"


class BetaSafeResponseCategory(str, Enum):
    CONTINUE = "continue"
    BLOCKED_UNAVAILABLE = "blocked_unavailable"
    FORBIDDEN = "forbidden"
    UNAUTHENTICATED = "unauthenticated"
    UNKNOWN_CONTEXT = "unknown_context"
    UNKNOWN_ROUTE = "unknown_route"


class BetaReasonCode(str, Enum):
    ALLOWED_NON_BETA_RUNTIME = "beta_allowed_non_beta_runtime"
    ALLOWED_PUBLIC_READ = "beta_allowed_public_read"
    ALLOWED_AUTH_READ_FILTERED = "beta_allowed_auth_read_filtered"
    ALLOWED_INTRO_READ_ONLY = "beta_allowed_intro_read_only"
    UNKNOWN_ROUTE = "beta_unknown_route"
    METHOD_MISMATCH = "beta_method_mismatch"
    UNKNOWN_CONTEXT = "beta_unknown_context"
    SUBJECT_REQUIRED = "beta_subject_required"
    COHORT_REQUIRED = "beta_cohort_required"
    INVALID_CANONICAL_ROLE = "beta_invalid_canonical_role"
    EXTERNAL_BETA_REQUIRES_LEARNER = "beta_external_beta_requires_learner"
    EXTERNAL_BETA_CANNOT_BE_PRIVILEGED = "beta_external_beta_cannot_be_privileged"
    INTRO_NOT_PRE_AUTHORIZED = "beta_intro_not_pre_authorized"
    WRITE_DENIED = "beta_write_denied"
    PURCHASE_DENIED = "beta_purchase_denied"
    PREMIUM_DENIED = "beta_premium_denied"
    PRIVILEGED_DENIED = "beta_privileged_denied"
    UPLOAD_DENIED = "beta_upload_denied"
    UNTRUSTED_SEGMENT = "beta_untrusted_segment"


class BetaCohortResolverStatus(str, Enum):
    RESOLVED = "resolved"
    UNCONFIGURED = "unconfigured"
    UNKNOWN = "unknown"


class BetaCohortSource(str, Enum):
    SERVER_CONFIG = "server_config"
    SERVER_ALLOWLIST = "server_allowlist"
    SERVER_TABLE = "server_table"
    TEST_ONLY = "test_only"
    UNCONFIGURED = "unconfigured"
    UNKNOWN = "unknown"
    CLIENT = "client"
    TESTFLIGHT = "testflight"
    HEADER = "header"


class BetaRuntimeSegment(str, Enum):
    CANONICAL_PRODUCTION_WEB = "canonical_production_web"
    IOS_EXTERNAL_BETA_READONLY = "ios_external_beta_readonly"
    UNTRUSTED = "untrusted"


TRUSTED_COHORT_SOURCES = frozenset(
    {
        BetaCohortSource.SERVER_CONFIG,
        BetaCohortSource.SERVER_ALLOWLIST,
        BetaCohortSource.SERVER_TABLE,
        BetaCohortSource.TEST_ONLY,
    }
)

VALID_CANONICAL_ROLES = frozenset({"learner", "teacher", "admin"})


@dataclass(frozen=True)
class BetaRequestObservation:
    method: str
    route_template: str | None = None
    path_observed: str | None = None
    request_id: str | None = None
    build_channel_observed: str | None = None
    app_version_observed: str | None = None
    build_number_observed: str | None = None
    platform_observed: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "method", self.method.strip().upper())
        if self.route_template is not None:
            object.__setattr__(self, "route_template", self.route_template.strip())
        if self.build_channel_observed is not None:
            object.__setattr__(
                self,
                "build_channel_observed",
                self.build_channel_observed.strip(),
            )


@dataclass(frozen=True)
class BetaSubjectContext:
    subject_id: str
    canonical_role: str
    onboarding_state: str | None = None
    is_admin: bool = False
    is_teacher: bool = False
    app_entry_verified: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "subject_id", self.subject_id.strip())
        object.__setattr__(
            self,
            "canonical_role",
            self.canonical_role.strip().lower(),
        )
        if self.onboarding_state is not None:
            object.__setattr__(
                self,
                "onboarding_state",
                self.onboarding_state.strip().lower(),
            )

    @property
    def has_valid_canonical_role(self) -> bool:
        return self.canonical_role in VALID_CANONICAL_ROLES

    @property
    def is_canonical_external_beta_learner(self) -> bool:
        return (
            self.subject_id != ""
            and self.canonical_role == "learner"
            and not self.is_admin
            and not self.is_teacher
        )


@dataclass(frozen=True)
class BetaCohortContext:
    is_external_beta: bool
    cohort_label: str | None = None
    cohort_source: BetaCohortSource = BetaCohortSource.UNCONFIGURED
    resolver_status: BetaCohortResolverStatus = BetaCohortResolverStatus.UNCONFIGURED
    intro_read_pre_authorized: bool = False

    def __post_init__(self) -> None:
        if self.cohort_label is not None:
            object.__setattr__(self, "cohort_label", self.cohort_label.strip())

    @property
    def is_trusted_external_beta(self) -> bool:
        return (
            self.is_external_beta
            and self.resolver_status == BetaCohortResolverStatus.RESOLVED
            and self.cohort_source in TRUSTED_COHORT_SOURCES
            and bool(self.cohort_label)
        )

    @classmethod
    def no_access(cls) -> "BetaCohortContext":
        return cls(
            is_external_beta=False,
            cohort_label=None,
            cohort_source=BetaCohortSource.UNCONFIGURED,
            resolver_status=BetaCohortResolverStatus.UNCONFIGURED,
            intro_read_pre_authorized=False,
        )


class BetaCohortResolver(Protocol):
    def resolve(
        self,
        subject: BetaSubjectContext | None,
        observation: BetaRequestObservation,
    ) -> BetaCohortContext:
        ...


class NoAccessBetaCohortResolver:
    def resolve(
        self,
        subject: BetaSubjectContext | None,
        observation: BetaRequestObservation,
    ) -> BetaCohortContext:
        return BetaCohortContext.no_access()


@dataclass(frozen=True)
class BetaRouteClassification:
    route_template: str
    method: str
    route_group: str
    contract_owner: str
    auth_required: bool
    app_entry_required: bool
    risk_category: BetaRiskCategory
    external_beta_decision: BetaPolicyDecisionValue
    response_filter_required: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "route_template", self.route_template.strip())
        object.__setattr__(self, "method", self.method.strip().upper())
        object.__setattr__(self, "route_group", self.route_group.strip())
        object.__setattr__(self, "contract_owner", self.contract_owner.strip())


@dataclass(frozen=True)
class BetaPolicyDecision:
    decision: BetaPolicyDecisionValue
    allowed: bool
    reason_code: BetaReasonCode
    safe_response_category: BetaSafeResponseCategory
    route_template: str | None
    method: str
    contract_owner: str | None
    risk_category: BetaRiskCategory
    cohort_label: str | None = None
    build_channel_observed: str | None = None
    runtime_segment: BetaRuntimeSegment = BetaRuntimeSegment.IOS_EXTERNAL_BETA_READONLY

    def to_safe_payload(self) -> dict[str, str | bool | None]:
        return {
            "decision": self.decision.value,
            "allowed": self.allowed,
            "reason_code": self.reason_code.value,
            "safe_response_category": self.safe_response_category.value,
            "route_template": self.route_template,
            "method": self.method,
            "contract_owner": self.contract_owner,
            "risk_category": self.risk_category.value,
            "cohort_label": self.cohort_label,
            "build_channel_observed": self.build_channel_observed,
            "runtime_segment": self.runtime_segment.value,
        }


DENY_DECISIONS = frozenset(
    {
        BetaPolicyDecisionValue.DENY_BETA_WRITE,
        BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        BetaPolicyDecisionValue.DENY_BETA_PREMIUM,
        BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
        BetaPolicyDecisionValue.DENY_BETA_UPLOAD,
        BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT,
        BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
        BetaPolicyDecisionValue.DENY_UNTRUSTED_SEGMENT,
    }
)

DEFAULT_DECISION_BY_RISK: dict[BetaRiskCategory, BetaPolicyDecisionValue] = {
    BetaRiskCategory.PUBLIC_READ: BetaPolicyDecisionValue.ALLOW_PUBLIC_READ,
    BetaRiskCategory.AUTH_READ_FILTERED: (
        BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED
    ),
    BetaRiskCategory.INTRO_READ_ONLY: BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY,
    BetaRiskCategory.WRITE_CAPABLE: BetaPolicyDecisionValue.DENY_BETA_WRITE,
    BetaRiskCategory.PURCHASE_OR_BILLING: BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
    BetaRiskCategory.PREMIUM_CONTENT: BetaPolicyDecisionValue.DENY_BETA_PREMIUM,
    BetaRiskCategory.PRIVILEGED_ADMIN: BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
    BetaRiskCategory.PRIVILEGED_TEACHER: BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
    BetaRiskCategory.UPLOAD_OR_MEDIA_MUTATION: BetaPolicyDecisionValue.DENY_BETA_UPLOAD,
    BetaRiskCategory.PROFILE_OR_ONBOARDING_WRITE: (
        BetaPolicyDecisionValue.DENY_BETA_WRITE
    ),
    BetaRiskCategory.WEBHOOK_OR_SYSTEM: BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
    BetaRiskCategory.OBSERVABILITY_OR_MCP: (
        BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED
    ),
    BetaRiskCategory.UNKNOWN: BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
}

DENIAL_REASON_BY_DECISION: dict[BetaPolicyDecisionValue, BetaReasonCode] = {
    BetaPolicyDecisionValue.DENY_BETA_WRITE: BetaReasonCode.WRITE_DENIED,
    BetaPolicyDecisionValue.DENY_BETA_PURCHASE: BetaReasonCode.PURCHASE_DENIED,
    BetaPolicyDecisionValue.DENY_BETA_PREMIUM: BetaReasonCode.PREMIUM_DENIED,
    BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED: BetaReasonCode.PRIVILEGED_DENIED,
    BetaPolicyDecisionValue.DENY_BETA_UPLOAD: BetaReasonCode.UPLOAD_DENIED,
    BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT: BetaReasonCode.UNKNOWN_CONTEXT,
    BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE: BetaReasonCode.UNKNOWN_ROUTE,
    BetaPolicyDecisionValue.DENY_UNTRUSTED_SEGMENT: BetaReasonCode.UNTRUSTED_SEGMENT,
}

ALLOW_REASON_BY_DECISION: dict[BetaPolicyDecisionValue, BetaReasonCode] = {
    BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME: (
        BetaReasonCode.ALLOWED_NON_BETA_RUNTIME
    ),
    BetaPolicyDecisionValue.ALLOW_PUBLIC_READ: BetaReasonCode.ALLOWED_PUBLIC_READ,
    BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED: (
        BetaReasonCode.ALLOWED_AUTH_READ_FILTERED
    ),
    BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY: (
        BetaReasonCode.ALLOWED_INTRO_READ_ONLY
    ),
}

SAFE_RESPONSE_BY_DECISION: dict[
    BetaPolicyDecisionValue, BetaSafeResponseCategory
] = {
    BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME: (
        BetaSafeResponseCategory.CONTINUE
    ),
    BetaPolicyDecisionValue.ALLOW_PUBLIC_READ: BetaSafeResponseCategory.CONTINUE,
    BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED: (
        BetaSafeResponseCategory.CONTINUE
    ),
    BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY: BetaSafeResponseCategory.CONTINUE,
    BetaPolicyDecisionValue.DENY_BETA_WRITE: BetaSafeResponseCategory.FORBIDDEN,
    BetaPolicyDecisionValue.DENY_BETA_PURCHASE: (
        BetaSafeResponseCategory.BLOCKED_UNAVAILABLE
    ),
    BetaPolicyDecisionValue.DENY_BETA_PREMIUM: (
        BetaSafeResponseCategory.BLOCKED_UNAVAILABLE
    ),
    BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED: BetaSafeResponseCategory.FORBIDDEN,
    BetaPolicyDecisionValue.DENY_BETA_UPLOAD: BetaSafeResponseCategory.FORBIDDEN,
    BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT: (
        BetaSafeResponseCategory.UNKNOWN_CONTEXT
    ),
    BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE: (
        BetaSafeResponseCategory.UNKNOWN_ROUTE
    ),
    BetaPolicyDecisionValue.DENY_UNTRUSTED_SEGMENT: (
        BetaSafeResponseCategory.FORBIDDEN
    ),
}


def default_decision_for_risk(
    risk_category: BetaRiskCategory,
) -> BetaPolicyDecisionValue:
    return DEFAULT_DECISION_BY_RISK.get(
        risk_category,
        BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
    )


def resolve_beta_cohort(
    resolver: BetaCohortResolver | None,
    subject: BetaSubjectContext | None,
    observation: BetaRequestObservation,
) -> BetaCohortContext:
    active_resolver = resolver or NoAccessBetaCohortResolver()
    return active_resolver.resolve(subject, observation)


def decide_beta_policy(
    *,
    observation: BetaRequestObservation,
    classification: BetaRouteClassification | None,
    subject: BetaSubjectContext | None = None,
    cohort: BetaCohortContext | None = None,
    runtime_segment: BetaRuntimeSegment = BetaRuntimeSegment.IOS_EXTERNAL_BETA_READONLY,
) -> BetaPolicyDecision:
    if runtime_segment == BetaRuntimeSegment.CANONICAL_PRODUCTION_WEB:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME,
            reason=BetaReasonCode.ALLOWED_NON_BETA_RUNTIME,
            cohort=cohort,
        )

    if runtime_segment != BetaRuntimeSegment.IOS_EXTERNAL_BETA_READONLY:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNTRUSTED_SEGMENT,
            reason=BetaReasonCode.UNTRUSTED_SEGMENT,
        )

    if classification is None:
        return _decision(
            observation=observation,
            classification=None,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
            reason=BetaReasonCode.UNKNOWN_ROUTE,
        )

    if observation.method != classification.method:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
            reason=BetaReasonCode.METHOD_MISMATCH,
        )

    default_decision = default_decision_for_risk(classification.risk_category)
    if classification.risk_category == BetaRiskCategory.UNKNOWN:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
            reason=BetaReasonCode.UNKNOWN_ROUTE,
        )

    if default_decision in DENY_DECISIONS:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=default_decision,
            reason=DENIAL_REASON_BY_DECISION[default_decision],
            cohort=cohort,
        )

    if default_decision == BetaPolicyDecisionValue.ALLOW_PUBLIC_READ:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=default_decision,
            reason=ALLOW_REASON_BY_DECISION[default_decision],
            cohort=cohort,
        )

    invalid_context_reason = _validate_external_beta_context(subject, cohort)
    if invalid_context_reason is not None:
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT,
            reason=invalid_context_reason,
            cohort=cohort,
        )

    if (
        default_decision == BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY
        and not cohort.intro_read_pre_authorized  # type: ignore[union-attr]
    ):
        return _decision(
            observation=observation,
            classification=classification,
            runtime_segment=runtime_segment,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT,
            reason=BetaReasonCode.INTRO_NOT_PRE_AUTHORIZED,
            cohort=cohort,
        )

    return _decision(
        observation=observation,
        classification=classification,
        runtime_segment=runtime_segment,
        decision=default_decision,
        reason=ALLOW_REASON_BY_DECISION[default_decision],
        cohort=cohort,
    )


def _validate_external_beta_context(
    subject: BetaSubjectContext | None,
    cohort: BetaCohortContext | None,
) -> BetaReasonCode | None:
    if subject is None:
        return BetaReasonCode.SUBJECT_REQUIRED
    if not subject.subject_id or not subject.has_valid_canonical_role:
        return BetaReasonCode.INVALID_CANONICAL_ROLE
    if subject.canonical_role != "learner":
        return BetaReasonCode.EXTERNAL_BETA_REQUIRES_LEARNER
    if subject.is_admin or subject.is_teacher:
        return BetaReasonCode.EXTERNAL_BETA_CANNOT_BE_PRIVILEGED
    if cohort is None or not cohort.is_trusted_external_beta:
        return BetaReasonCode.COHORT_REQUIRED
    return None


def _decision(
    *,
    observation: BetaRequestObservation,
    classification: BetaRouteClassification | None,
    runtime_segment: BetaRuntimeSegment,
    decision: BetaPolicyDecisionValue,
    reason: BetaReasonCode,
    cohort: BetaCohortContext | None = None,
) -> BetaPolicyDecision:
    risk_category = (
        classification.risk_category if classification else BetaRiskCategory.UNKNOWN
    )
    return BetaPolicyDecision(
        decision=decision,
        allowed=decision not in DENY_DECISIONS,
        reason_code=reason,
        safe_response_category=SAFE_RESPONSE_BY_DECISION[decision],
        route_template=classification.route_template if classification else None,
        method=observation.method,
        contract_owner=classification.contract_owner if classification else None,
        risk_category=risk_category,
        cohort_label=cohort.cohort_label if cohort else None,
        build_channel_observed=observation.build_channel_observed,
        runtime_segment=runtime_segment,
    )
