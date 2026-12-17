from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app import auth
from app.beta_policy import (
    BetaCohortContext,
    BetaCohortResolverStatus,
    BetaCohortSource,
    BetaPolicyDecisionValue,
    BetaReasonCode,
    BetaRiskCategory,
    BetaRuntimeSegment,
    BetaRouteClassification,
)
from app.beta_route_dependencies import (
    enforce_beta_route_policy,
    evaluate_beta_route_request,
)
from app.beta_route_registry import (
    PILOT_BETA_ROUTE_CLASSIFICATIONS,
    beta_route_key,
    lookup_beta_route_classification,
    validate_beta_route_registry,
)
from app.main import app
from app.routes import billing as billing_routes
from app.routes import courses as course_routes
from app.routes import profiles as profile_routes
from app.schemas.billing import SubscriptionCheckoutResponse


pytestmark = pytest.mark.anyio("asyncio")

USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
COURSE_GROUP_ID = "33333333-3333-3333-3333-333333333333"


@pytest.fixture(autouse=True)
def _test_session_scope():
    yield "beta-route-boundary"


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _request(
    *,
    method: str = "GET",
    path: str = "/courses",
    route_template: str | None = "/courses",
    headers: dict[str, str] | None = None,
) -> Request:
    raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": raw_headers,
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    if route_template is not None:
        scope["route"] = SimpleNamespace(path=route_template)
    request = Request(scope)
    request.state.request_id = "req-beta-route"
    return request


def _current_user(*, role: str = "learner") -> dict[str, object]:
    return {
        "id": USER_ID,
        "email": "learner@example.com",
        "onboarding_state": "completed",
        "role": role,
    }


async def _override_current_user(*, role: str = "learner") -> None:
    async def _fake_get_current_user() -> dict[str, object]:
        return _current_user(role=role)

    app.dependency_overrides[auth.get_current_user] = _fake_get_current_user


def _auth_read_classification() -> BetaRouteClassification:
    return BetaRouteClassification(
        route_template="/beta-auth-read",
        method="GET",
        route_group="test",
        contract_owner="beta-testing/beta-policy-foundation/route_boundary_integration_audit.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.AUTH_READ_FILTERED,
        external_beta_decision=BetaPolicyDecisionValue.ALLOW_AUTH_READ_FILTERED,
        response_filter_required=True,
    )


def _trusted_test_cohort() -> BetaCohortContext:
    return BetaCohortContext(
        is_external_beta=True,
        cohort_label="elev",
        cohort_source=BetaCohortSource.TEST_ONLY,
        resolver_status=BetaCohortResolverStatus.RESOLVED,
    )


def _course_row() -> dict[str, object]:
    return {
        "id": COURSE_ID,
        "slug": "intro-course",
        "title": "Intro Course",
        "teacher": None,
        "family": {"id": COURSE_GROUP_ID, "name": "Intro Family"},
        "course_group_id": COURSE_GROUP_ID,
        "group_position": 0,
        "cover_media_id": None,
        "cover": None,
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": "intro",
        "enrollable": True,
        "purchasable": False,
        "description": "Intro description",
    }


def _response_error_code(payload: dict[str, object]) -> object:
    detail = payload.get("detail")
    if isinstance(detail, dict):
        return detail.get("error_code")
    return payload.get("error_code")


def _client() -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://testserver")


async def test_registry_contains_exactly_pilot_route_records() -> None:
    assert set(PILOT_BETA_ROUTE_CLASSIFICATIONS) == {
        beta_route_key("GET", "/courses"),
        beta_route_key("GET", "/courses/"),
        beta_route_key("PATCH", "/profiles/me"),
        beta_route_key("POST", "/api/billing/create-subscription"),
        beta_route_key("POST", "/api/native-payments/prepare"),
        beta_route_key("POST", "/api/native-payments/apple/verify"),
        beta_route_key("POST", "/api/native-payments/google/verify"),
    }
    validate_beta_route_registry()


async def test_registry_lookup_succeeds_for_pilot_routes() -> None:
    assert lookup_beta_route_classification("GET", "/courses") is not None
    assert lookup_beta_route_classification("GET", "/courses/") is not None
    assert lookup_beta_route_classification("PATCH", "/profiles/me") is not None
    assert (
        lookup_beta_route_classification(
            "POST",
            "/api/billing/create-subscription",
        )
        is not None
    )
    assert (
        lookup_beta_route_classification(
            "POST",
            "/api/native-payments/prepare",
        )
        is not None
    )
    assert (
        lookup_beta_route_classification(
            "POST",
            "/api/native-payments/apple/verify",
        )
        is not None
    )
    assert (
        lookup_beta_route_classification(
            "POST",
            "/api/native-payments/google/verify",
        )
        is not None
    )


async def test_registry_lookup_fails_closed_for_unknown_or_method_mismatch() -> None:
    assert lookup_beta_route_classification("GET", "/unknown") is None
    assert lookup_beta_route_classification("POST", "/courses") is None
    assert lookup_beta_route_classification(
        "POST",
        "/api/native-payments/apple/restore",
    ) is None


async def test_unknown_route_dependency_maps_to_unknown_route_denial() -> None:
    request = _request(
        path="/unknown",
        route_template="/unknown",
        headers={"X-Aveli-Build-Channel": "testflight_beta"},
    )
    decision = evaluate_beta_route_request(request)

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE
    assert decision.reason_code == BetaReasonCode.UNKNOWN_ROUTE

    with pytest.raises(HTTPException) as exc_info:
        enforce_beta_route_policy(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == {"error_code": "beta_unknown_route"}


async def test_header_alone_does_not_grant_beta_authority() -> None:
    request = _request(
        path="/beta-auth-read",
        route_template="/beta-auth-read",
        headers={"X-Aveli-Build-Channel": "testflight_beta"},
    )

    decision = evaluate_beta_route_request(
        request,
        current_user=_current_user(),
        classification=_auth_read_classification(),
    )

    assert decision.allowed is False
    assert decision.reason_code == BetaReasonCode.COHORT_REQUIRED
    assert decision.build_channel_observed == "testflight_beta"


async def test_elev_is_not_a_route_boundary_role() -> None:
    request = _request(
        path="/beta-auth-read",
        route_template="/beta-auth-read",
        headers={"X-Aveli-Build-Channel": "testflight_beta"},
    )

    decision = evaluate_beta_route_request(
        request,
        current_user=_current_user(role="elev"),
        cohort=_trusted_test_cohort(),
        classification=_auth_read_classification(),
    )

    assert decision.allowed is False
    assert decision.reason_code == BetaReasonCode.INVALID_CANONICAL_ROLE


async def test_production_web_billing_request_passes_beta_policy_layer() -> None:
    request = _request(
        method="POST",
        path="/api/billing/create-subscription",
        route_template="/api/billing/create-subscription",
    )

    decision = evaluate_beta_route_request(request, current_user=_current_user())

    assert decision.allowed is True
    assert decision.decision == BetaPolicyDecisionValue.ALLOW_NON_BETA_RUNTIME
    assert decision.reason_code == BetaReasonCode.ALLOWED_NON_BETA_RUNTIME
    assert decision.runtime_segment == BetaRuntimeSegment.CANONICAL_PRODUCTION_WEB
    assert decision.build_channel_observed is None


async def test_courses_public_read_pilot_allows_main_route(monkeypatch) -> None:
    calls: list[str] = []

    async def _list_public_courses(
        *,
        search=None,
        limit=None,
        order_mode="slug",
    ):
        calls.append(f"list:{search}:{limit}:{order_mode}")
        return [_course_row()]

    async def _attach_course_cover_read_contract(rows):
        calls.append(f"cover:{len(rows)}")

    monkeypatch.setattr(
        course_routes.courses_service,
        "list_public_courses",
        _list_public_courses,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_cover_read_contract",
        _attach_course_cover_read_contract,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "reject_legacy_course_cover_output_fields",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "reject_legacy_course_progression_output_fields",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_access_model",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_teacher_read_contract",
        lambda _: None,
        raising=True,
    )

    async with _client() as client:
        response = await client.get(
            "/courses",
            headers={"X-Aveli-Build-Channel": "testflight_beta"},
        )

    assert response.status_code == 200, response.text
    assert calls == ["list:None:None:catalog", "cover:1"]
    assert response.json()["items"][0]["slug"] == "intro-course"


async def test_courses_public_read_pilot_allows_trailing_alias(monkeypatch) -> None:
    calls: list[str] = []

    async def _list_public_courses(
        *,
        search=None,
        limit=None,
        order_mode="slug",
    ):
        calls.append(f"list:{search}:{limit}:{order_mode}")
        return [_course_row()]

    async def _attach_course_cover_read_contract(rows):
        calls.append(f"cover:{len(rows)}")

    monkeypatch.setattr(
        course_routes.courses_service,
        "list_public_courses",
        _list_public_courses,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_cover_read_contract",
        _attach_course_cover_read_contract,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "reject_legacy_course_cover_output_fields",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "reject_legacy_course_progression_output_fields",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_access_model",
        lambda _: None,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "attach_course_teacher_read_contract",
        lambda _: None,
        raising=True,
    )

    async with _client() as client:
        response = await client.get(
            "/courses/",
            headers={"X-Aveli-Build-Channel": "testflight_beta"},
        )

    assert response.status_code == 200, response.text
    assert calls == ["list:None:None:catalog", "cover:1"]


async def test_profile_write_pilot_denies_before_update_profile(monkeypatch) -> None:
    await _override_current_user()
    update_called = False

    async def _fail_update_profile(*args, **kwargs):
        nonlocal update_called
        update_called = True
        raise AssertionError("profile write must not execute for beta denial")

    monkeypatch.setattr(
        profile_routes.models,
        "update_profile",
        _fail_update_profile,
        raising=True,
    )

    async with _client() as client:
        response = await client.patch(
            "/profiles/me",
            headers={"X-Aveli-Build-Channel": "testflight_beta"},
            json={"display_name": "Beta Tester"},
        )

    assert response.status_code == 403, response.text
    # /profiles/me uses the existing auth/onboarding error envelope.
    assert _response_error_code(response.json()) == "forbidden"
    assert update_called is False


async def test_billing_purchase_pilot_denies_before_checkout_service(monkeypatch) -> None:
    await _override_current_user()
    checkout_called = False

    async def _fail_create_subscription_checkout(*args, **kwargs):
        nonlocal checkout_called
        checkout_called = True
        raise AssertionError("checkout creation must not execute for beta denial")

    monkeypatch.setattr(
        billing_routes.subscription_service,
        "create_subscription_checkout",
        _fail_create_subscription_checkout,
        raising=True,
    )

    async with _client() as client:
        response = await client.post(
            "/api/billing/create-subscription",
            headers={"X-Aveli-Build-Channel": "testflight_beta"},
            json={"interval": "month"},
        )

    assert response.status_code == 403, response.text
    assert _response_error_code(response.json()) == "beta_purchase_denied"
    assert checkout_called is False


async def test_production_web_billing_reaches_subscription_service(monkeypatch) -> None:
    await _override_current_user()
    checkout_called = False
    cleared_orders = []

    async def _fake_create_subscription_checkout(current, interval):
        nonlocal checkout_called
        checkout_called = True
        assert current["id"] == USER_ID
        assert interval == "month"
        return SubscriptionCheckoutResponse(
            client_secret="cs_prod_web_secret",
            session_id="cs_prod_web",
            order_id="order_prod_web",
        )

    async def _fake_clear_signal_on_order(order_id):
        cleared_orders.append(order_id)
        return True

    monkeypatch.setattr(
        billing_routes.subscription_service,
        "create_subscription_checkout",
        _fake_create_subscription_checkout,
        raising=True,
    )
    monkeypatch.setattr(
        billing_routes.meta_capi_service,
        "clear_signal_on_order",
        _fake_clear_signal_on_order,
    )

    async with _client() as client:
        response = await client.post(
            "/api/billing/create-subscription",
            json={"interval": "month"},
        )

    assert response.status_code == 201, response.text
    assert response.json() == {
        "client_secret": "cs_prod_web_secret",
        "session_id": "cs_prod_web",
        "order_id": "order_prod_web",
    }
    assert checkout_called is True
    assert cleared_orders == ["order_prod_web"]


async def test_protected_pilot_routes_keep_existing_auth_authority() -> None:
    async with _client() as client:
        profile_response = await client.patch(
            "/profiles/me",
            json={"display_name": "Beta Tester"},
        )
        billing_response = await client.post(
            "/api/billing/create-subscription",
            json={"interval": "month"},
        )

    assert profile_response.status_code == 401
    assert billing_response.status_code == 401
