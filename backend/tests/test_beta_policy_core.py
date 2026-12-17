import pytest

from app.beta_policy import (
    BetaCohortContext,
    BetaCohortResolverStatus,
    BetaCohortSource,
    BetaPolicyDecisionValue,
    BetaReasonCode,
    BetaRequestObservation,
    BetaRiskCategory,
    BetaRouteClassification,
    BetaRuntimeSegment,
    BetaSafeResponseCategory,
    BetaSubjectContext,
    decide_beta_policy,
    resolve_beta_cohort,
)


@pytest.fixture(autouse=True)
def _test_session_scope():
    yield "beta-policy-core"


def _obs(method: str = "GET", route: str = "/entry-state") -> BetaRequestObservation:
    return BetaRequestObservation(
        method=method,
        route_template=route,
        path_observed=route,
        request_id="req-test",
        build_channel_observed="testflight_beta",
        app_version_observed="1.0.0",
        build_number_observed="42",
        platform_observed="ios",
    )


def _prod_obs(
    method: str = "POST",
    route: str = "/api/billing/create-subscription",
) -> BetaRequestObservation:
    return BetaRequestObservation(
        method=method,
        route_template=route,
        path_observed=route,
        request_id="req-prod-web",
        build_channel_observed=None,
        platform_observed="web",
    )


def _classification(
    *,
    route: str = "/entry-state",
    method: str = "GET",
    risk: BetaRiskCategory = BetaRiskCategory.AUTH_READ_FILTERED,
    decision: BetaPolicyDecisionValue = (
        BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED
    ),
    auth_required: bool = True,
    app_entry_required: bool = True,
) -> BetaRouteClassification:
    return BetaRouteClassification(
        route_template=route,
        method=method,
        route_group="test",
        contract_owner="test_contract.md",
        auth_required=auth_required,
        app_entry_required=app_entry_required,
        risk_category=risk,
        external_beta_decision=decision,
        response_filter_required=True,
    )


def _learner() -> BetaSubjectContext:
    return BetaSubjectContext(
        subject_id="00000000-0000-0000-0000-000000000123",
        canonical_role="learner",
        onboarding_state="completed",
        is_admin=False,
        is_teacher=False,
        app_entry_verified=True,
    )


def _cohort(*, label: str = "elev", intro: bool = False) -> BetaCohortContext:
    return BetaCohortContext(
        is_external_beta=True,
        cohort_label=label,
        cohort_source=BetaCohortSource.TEST_ONLY,
        resolver_status=BetaCohortResolverStatus.RESOLVED,
        intro_read_pre_authorized=intro,
    )


def test_enum_model_contains_canonical_values() -> None:
    assert (
        BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME.value
        == "allow_non_beta_runtime"
    )
    assert BetaPolicyDecisionValue.ALLOW_PUBLIC_READ.value == "allow_public_read"
    assert BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE.value == "deny_unknown_route"
    assert BetaRiskCategory.PURCHASE_OR_BILLING.value == "purchase_or_billing"
    assert BetaSafeResponseCategory.UNKNOWN_CONTEXT.value == "unknown_context"


def test_canonical_production_web_runtime_passes_beta_policy_layer() -> None:
    decision = decide_beta_policy(
        observation=_prod_obs(),
        classification=_classification(
            route="/api/billing/create-subscription",
            method="POST",
            risk=BetaRiskCategory.PURCHASE_OR_BILLING,
            decision=BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        ),
        subject=_learner(),
        runtime_segment=BetaRuntimeSegment.CANONICAL_PRODUCTION_WEB,
    )

    assert decision.allowed is True
    assert decision.decision == BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME
    assert decision.reason_code == BetaReasonCode.ALLOWED_NON_BETA_RUNTIME
    assert decision.runtime_segment == BetaRuntimeSegment.CANONICAL_PRODUCTION_WEB


def test_header_alone_is_observed_but_not_authority() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=_learner(),
        cohort=BetaCohortContext.no_access(),
    )

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT
    assert decision.reason_code == BetaReasonCode.COHORT_REQUIRED
    assert decision.build_channel_observed == "testflight_beta"


def test_no_access_resolver_does_not_grant_beta_authority() -> None:
    cohort = resolve_beta_cohort(None, _learner(), _obs())

    assert cohort.is_external_beta is False
    assert cohort.resolver_status == BetaCohortResolverStatus.UNCONFIGURED
    assert cohort.is_trusted_external_beta is False


def test_elev_is_cohort_label_only_not_role_enum() -> None:
    subject = _learner()
    cohort = _cohort(label="elev")

    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=subject,
        cohort=cohort,
    )

    assert subject.canonical_role == "learner"
    assert cohort.cohort_label == "elev"
    assert decision.allowed is True
    assert decision.decision == BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED


def test_elev_as_canonical_role_is_malformed_and_denied() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=BetaSubjectContext(
            subject_id="user-1",
            canonical_role="elev",
            onboarding_state="completed",
        ),
        cohort=_cohort(),
    )

    assert decision.allowed is False
    assert decision.reason_code == BetaReasonCode.INVALID_CANONICAL_ROLE


def test_external_beta_requires_canonical_learner_not_teacher_or_admin() -> None:
    teacher_decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=BetaSubjectContext(
            subject_id="teacher-1",
            canonical_role="teacher",
            onboarding_state="completed",
            is_teacher=True,
        ),
        cohort=_cohort(),
    )
    admin_decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=BetaSubjectContext(
            subject_id="admin-1",
            canonical_role="admin",
            onboarding_state="completed",
            is_admin=True,
        ),
        cohort=_cohort(),
    )

    assert teacher_decision.allowed is False
    assert teacher_decision.reason_code == BetaReasonCode.EXTERNAL_BETA_REQUIRES_LEARNER
    assert admin_decision.allowed is False
    assert admin_decision.reason_code == BetaReasonCode.EXTERNAL_BETA_REQUIRES_LEARNER


def test_unknown_route_classification_fails_closed() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=None,
        subject=_learner(),
        cohort=_cohort(),
    )

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE
    assert decision.reason_code == BetaReasonCode.UNKNOWN_ROUTE
    assert decision.safe_response_category == BetaSafeResponseCategory.UNKNOWN_ROUTE


def test_unknown_risk_category_fails_closed() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(
            risk=BetaRiskCategory.UNKNOWN,
            decision=BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE,
        ),
        subject=_learner(),
        cohort=_cohort(),
    )

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE


def test_method_mismatch_fails_closed_as_unknown_route() -> None:
    decision = decide_beta_policy(
        observation=_obs(method="POST"),
        classification=_classification(method="GET"),
        subject=_learner(),
        cohort=_cohort(),
    )

    assert decision.allowed is False
    assert decision.reason_code == BetaReasonCode.METHOD_MISMATCH


def test_missing_subject_for_authenticated_read_fails_closed() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=None,
        cohort=_cohort(),
    )

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_BETA_CONTEXT
    assert decision.reason_code == BetaReasonCode.SUBJECT_REQUIRED


def test_untrusted_cohort_sources_fail_closed() -> None:
    for source in (
        BetaCohortSource.CLIENT,
        BetaCohortSource.HEADER,
        BetaCohortSource.TESTFLIGHT,
    ):
        decision = decide_beta_policy(
            observation=_obs(),
            classification=_classification(),
            subject=_learner(),
            cohort=BetaCohortContext(
                is_external_beta=True,
                cohort_label="elev",
                cohort_source=source,
                resolver_status=BetaCohortResolverStatus.RESOLVED,
            ),
        )

        assert decision.allowed is False
        assert decision.reason_code == BetaReasonCode.COHORT_REQUIRED


def test_public_read_can_allow_without_subject_or_cohort() -> None:
    decision = decide_beta_policy(
        observation=_obs(route="/courses"),
        classification=_classification(
            route="/courses",
            risk=BetaRiskCategory.PUBLIC_READ,
            decision=BetaPolicyDecisionValue.ALLOW_PUBLIC_READ,
            auth_required=False,
            app_entry_required=False,
        ),
    )

    assert decision.allowed is True
    assert decision.decision == BetaPolicyDecisionValue.ALLOW_PUBLIC_READ


def test_intro_read_only_requires_pre_authorized_context() -> None:
    denied = decide_beta_policy(
        observation=_obs(route="/courses/lessons/{lesson_id}"),
        classification=_classification(
            route="/courses/lessons/{lesson_id}",
            risk=BetaRiskCategory.INTRO_READ_ONLY,
            decision=BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY,
        ),
        subject=_learner(),
        cohort=_cohort(intro=False),
    )
    allowed = decide_beta_policy(
        observation=_obs(route="/courses/lessons/{lesson_id}"),
        classification=_classification(
            route="/courses/lessons/{lesson_id}",
            risk=BetaRiskCategory.INTRO_READ_ONLY,
            decision=BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY,
        ),
        subject=_learner(),
        cohort=_cohort(intro=True),
    )

    assert denied.allowed is False
    assert denied.reason_code == BetaReasonCode.INTRO_NOT_PRE_AUTHORIZED
    assert allowed.allowed is True
    assert allowed.decision == BetaPolicyDecisionValue.ALLOW_INTRO_READ_ONLY


def test_strategy_b_denies_write_purchase_premium_privileged_upload_surfaces() -> None:
    cases = [
        (
            BetaRiskCategory.WRITE_CAPABLE,
            BetaPolicyDecisionValue.DENY_BETA_WRITE,
            BetaReasonCode.WRITE_DENIED,
        ),
        (
            BetaRiskCategory.PURCHASE_OR_BILLING,
            BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
            BetaReasonCode.PURCHASE_DENIED,
        ),
        (
            BetaRiskCategory.PREMIUM_CONTENT,
            BetaPolicyDecisionValue.DENY_BETA_PREMIUM,
            BetaReasonCode.PREMIUM_DENIED,
        ),
        (
            BetaRiskCategory.PRIVILEGED_ADMIN,
            BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
            BetaReasonCode.PRIVILEGED_DENIED,
        ),
        (
            BetaRiskCategory.PRIVILEGED_TEACHER,
            BetaPolicyDecisionValue.DENY_BETA_PRIVILEGED,
            BetaReasonCode.PRIVILEGED_DENIED,
        ),
        (
            BetaRiskCategory.UPLOAD_OR_MEDIA_MUTATION,
            BetaPolicyDecisionValue.DENY_BETA_UPLOAD,
            BetaReasonCode.UPLOAD_DENIED,
        ),
        (
            BetaRiskCategory.PROFILE_OR_ONBOARDING_WRITE,
            BetaPolicyDecisionValue.DENY_BETA_WRITE,
            BetaReasonCode.WRITE_DENIED,
        ),
    ]

    for risk, expected_decision, expected_reason in cases:
        decision = decide_beta_policy(
            observation=_obs(method="POST"),
            classification=_classification(
                method="POST",
                risk=risk,
                decision=expected_decision,
            ),
            subject=_learner(),
            cohort=_cohort(),
        )

        assert decision.allowed is False
        assert decision.decision == expected_decision
        assert decision.reason_code == expected_reason


def test_safe_payload_contains_no_sensitive_domain_fields() -> None:
    decision = decide_beta_policy(
        observation=_obs(),
        classification=_classification(),
        subject=_learner(),
        cohort=BetaCohortContext.no_access(),
    )

    payload = decision.to_safe_payload()

    assert payload["reason_code"] == BetaReasonCode.COHORT_REQUIRED.value
    for forbidden in (
        "token",
        "secret",
        "payment",
        "lesson_body",
        "media_url",
        "signed_url",
        "hls_token",
    ):
        assert forbidden not in payload
