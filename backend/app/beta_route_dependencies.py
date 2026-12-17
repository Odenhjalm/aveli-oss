from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status

from .auth import CurrentUser
from .beta_policy import (
    BetaCohortContext,
    BetaPolicyDecision,
    BetaRequestObservation,
    BetaRuntimeSegment,
    BetaRouteClassification,
    BetaSubjectContext,
    decide_beta_policy,
)
from .beta_route_registry import lookup_beta_route_classification


logger = logging.getLogger(__name__)

_BUILD_CHANNEL_HEADER = "X-Aveli-Build-Channel"
_APP_VERSION_HEADER = "X-Aveli-App-Version"
_BUILD_NUMBER_HEADER = "X-Aveli-Build-Number"
_PLATFORM_HEADER = "X-Aveli-Platform"
_TESTFLIGHT_BUILD_CHANNEL = "testflight_beta"


def _non_empty_header(request: Request, name: str) -> str | None:
    value = request.headers.get(name)
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def route_template_from_request(request: Request) -> str | None:
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str) and route_path.strip():
        return route_path.strip()
    path = request.scope.get("path")
    if isinstance(path, str) and path.strip():
        return path.strip()
    return None


def build_beta_request_observation(request: Request) -> BetaRequestObservation:
    return BetaRequestObservation(
        method=request.method,
        route_template=route_template_from_request(request),
        path_observed=str(request.url.path),
        request_id=getattr(request.state, "request_id", None),
        build_channel_observed=_non_empty_header(request, _BUILD_CHANNEL_HEADER),
        app_version_observed=_non_empty_header(request, _APP_VERSION_HEADER),
        build_number_observed=_non_empty_header(request, _BUILD_NUMBER_HEADER),
        platform_observed=_non_empty_header(request, _PLATFORM_HEADER),
    )


def has_beta_route_signal(request: Request) -> bool:
    return _non_empty_header(request, _BUILD_CHANNEL_HEADER) is not None


def runtime_segment_from_observation(
    observation: BetaRequestObservation,
) -> BetaRuntimeSegment:
    build_channel = (observation.build_channel_observed or "").strip()
    if build_channel == _TESTFLIGHT_BUILD_CHANNEL:
        return BetaRuntimeSegment.IOS_EXTERNAL_BETA_READONLY
    if build_channel:
        return BetaRuntimeSegment.UNTRUSTED
    return BetaRuntimeSegment.CANONICAL_PRODUCTION_WEB


def beta_subject_from_current_user(
    current_user: Mapping[str, Any],
    *,
    app_entry_verified: bool = False,
) -> BetaSubjectContext:
    canonical_role = str(current_user.get("role") or "").strip().lower()
    onboarding_state = current_user.get("onboarding_state")
    return BetaSubjectContext(
        subject_id=str(current_user.get("id") or ""),
        canonical_role=canonical_role,
        onboarding_state=(
            str(onboarding_state) if onboarding_state is not None else None
        ),
        is_admin=canonical_role == "admin" or bool(current_user.get("is_admin")),
        is_teacher=canonical_role == "teacher" or bool(current_user.get("is_teacher")),
        app_entry_verified=app_entry_verified,
    )


def evaluate_beta_route_request(
    request: Request,
    *,
    current_user: Mapping[str, Any] | None = None,
    app_entry_verified: bool = False,
    cohort: BetaCohortContext | None = None,
    classification: BetaRouteClassification | None = None,
) -> BetaPolicyDecision:
    observation = build_beta_request_observation(request)
    active_classification = classification or lookup_beta_route_classification(
        observation.method,
        observation.route_template,
    )
    subject = (
        beta_subject_from_current_user(
            current_user,
            app_entry_verified=app_entry_verified,
        )
        if current_user is not None
        else None
    )
    decision = decide_beta_policy(
        observation=observation,
        classification=active_classification,
        subject=subject,
        cohort=cohort,
        runtime_segment=runtime_segment_from_observation(observation),
    )
    logger.info(
        "beta_policy_decision",
        extra={
            "beta_policy": decision.to_safe_payload(),
            "path_observed": observation.path_observed,
        },
    )
    return decision


def beta_policy_http_exception(decision: BetaPolicyDecision) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"error_code": decision.reason_code.value},
    )


def enforce_beta_route_policy(
    request: Request,
    *,
    current_user: Mapping[str, Any] | None = None,
    app_entry_verified: bool = False,
    cohort: BetaCohortContext | None = None,
    classification: BetaRouteClassification | None = None,
) -> BetaPolicyDecision:
    decision = evaluate_beta_route_request(
        request,
        current_user=current_user,
        app_entry_verified=app_entry_verified,
        cohort=cohort,
        classification=classification,
    )
    if not decision.allowed:
        raise beta_policy_http_exception(decision)
    return decision


def require_beta_public_route(request: Request) -> BetaPolicyDecision:
    return enforce_beta_route_policy(request)


def require_beta_current_user_route(
    request: Request,
    current_user: CurrentUser,
) -> BetaPolicyDecision:
    return enforce_beta_route_policy(request, current_user=current_user)


BetaPublicRoute = Annotated[
    BetaPolicyDecision,
    Depends(require_beta_public_route),
]
BetaCurrentUserRoute = Annotated[
    BetaPolicyDecision,
    Depends(require_beta_current_user_route),
]
