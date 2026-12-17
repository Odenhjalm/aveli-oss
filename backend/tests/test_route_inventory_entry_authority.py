from __future__ import annotations

import inspect
from pathlib import Path

from fastapi.routing import APIRoute

from app.main import app
from app.routes import auth as auth_routes


RouteKey = tuple[str, str]

APP_ENTRY_ENFORCEMENT_DEPENDENCY = "require_app_entry"
AUTH_ONLY_DEPENDENCIES = {"get_current_user", "get_optional_user", "get_optional_invitation_user"}
ROLE_DEPENDENCIES = {"require_teacher", "require_admin", "require_admin_ops"}

ONBOARDING_AVATAR_PRE_ENTRY_ROUTE_KEYS: set[RouteKey] = {
    ("POST", "/api/media/profile-avatar/init"),
    ("POST", "/api/profile/avatar/attach"),
    ("PUT", "/api/media-assets/{media_asset_id}/upload-bytes"),
    ("POST", "/api/media-assets/{media_asset_id}/upload-completion"),
    ("GET", "/api/media-assets/{media_asset_id}/status"),
}

GENERIC_MEDIA_APP_ENTRY_ROUTE_KEYS: set[RouteKey] = {
    ("POST", "/api/media-assets/{media_asset_id}/upload-session"),
    (
        "PUT",
        "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/chunks/{chunk_index}",
    ),
    (
        "GET",
        "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/status",
    ),
    (
        "POST",
        "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/finalize",
    ),
    ("POST", "/api/media-assets/{media_asset_id}/retry-processing"),
    ("GET", "/api/media-assets/{media_asset_id}/pipeline-status"),
}


NON_APP_ENTRY_ROUTE_CLASSIFICATIONS: dict[RouteKey, str] = {
    ("POST", "/marketplace/me/listing-choice/withdrawals"): "marketplace_listing_privacy_current_user",
    ("GET", "/marketplace/texts"): "marketplace_listing_neutral_texts_current_user",
    ("GET", "/marketplace/me/listing-choice/export"): "marketplace_listing_export_current_user",
    ("GET", "/classrooms/live-invitations/mine"): "registered_lesson_invitations_current_user",
    ("GET", "/classrooms/live-invitations/{gathering_id}/entry-view"): "registered_lesson_invitations_current_user",
    ("GET", "/classrooms/live-invitations/{gathering_id}/live-state"): "registered_lesson_invitations_current_user",
    ("POST", "/classrooms/live-invitations/{gathering_id}/socket-ticket"): "registered_lesson_live_transport_current_user",
    ("POST", "/classrooms/live-invitations/{gathering_id}/join-funnel"): "registered_lesson_live_transport_current_user",
    ("POST", "/classrooms/live-invitations/{gathering_id}/token"): "registered_lesson_token_issuance_current_user",
    ("GET", "/api/gift-cards/campaign"): "public_gift_availability",
    ("GET", "/api/gift-cards/packages"): "public_gift_availability",
    ("POST", "/api/gift-cards/orders/{order_id}/cards/{number}/email"): "gift_current_user_pre_entry",
    ("GET", "/api/company-sessions"): "company_session_calendar_current_user",
    ("GET", "/api/company-sessions/orders/{order_id}/contact"): "company_session_calendar_current_user",
    ("GET", "/api/company-sessions/orders/{order_id}/preparation"): "company_session_calendar_current_user",
    ("GET", "/api/company-sessions/orders/{order_id}/performer-details"): "company_session_calendar_current_user",
    ("POST", "/api/company-sessions/offers"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/offers/{revision_id}/publish"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/offers/{revision_id}/edit"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/offers/{revision_id}/remove"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/breaks"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/breaks/{break_id}/edit"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/breaks/{break_id}/withdraw"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/passes"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/passes/preview"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/passes/withdraw"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/offers/{revision_id}/availability"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/offers/{revision_id}/availability/preview"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/availability/{window_id}/withdraw"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/slots/{slot_id}/withdraw"): "company_session_administration_current_user",
    ("POST", "/api/company-sessions/checkout"): "company_session_checkout_current_user",
    ("POST", "/api/company-sessions/orders/{order_id}/actions"): "company_session_contract_rights_current_user",
    ("POST", "/api/company-sessions/orders/{order_id}/contact"): "company_session_contract_rights_current_user",
    ("POST", "/api/company-sessions/orders/{order_id}/preparation"): "company_session_contract_rights_current_user",
    ("GET", "/communication/nyfiken-unsubscribe"): "public_purpose_unsubscribe",
    ("POST", "/communication/nyfiken-unsubscribe"): "public_purpose_unsubscribe",
    ("GET", "/api/communication/email-unsubscribe"): "public_purpose_unsubscribe",
    ("POST", "/api/communication/email-unsubscribe"): "public_purpose_unsubscribe",
    ("POST", "/auth/register"): "auth_pre_entry",
    ("POST", "/auth/login"): "auth_pre_entry",
    ("POST", "/auth/forgot-password"): "auth_pre_entry",
    ("POST", "/auth/reset-password"): "auth_pre_entry",
    ("POST", "/auth/refresh"): "auth_pre_entry",
    ("POST", "/auth/invitations/activate"): "invitation_activation_pre_entry",
    ("GET", "/auth/invitations/pending"): "invitation_discovery_pre_entry",
    ("POST", "/auth/invitations/{invitation_id}/accept"): "invitation_acceptance_pre_entry",
    (
        "POST",
        "/auth/onboarding/create-profile",
    ): "onboarding_profile_completion_pre_entry",
    ("POST", "/auth/onboarding/complete"): "onboarding_completion_pre_entry",
    ("GET", "/auth/onboarding/welcome-page"): "onboarding_projection_pre_entry",
    ("GET", "/auth/onboarding/profile-notice"): "onboarding_projection_pre_entry",
    ("POST", "/auth/onboarding/diagnostics"): "onboarding_diagnostics_pre_entry",
    ("GET", "/entry-state"): "entry_state_pre_entry",
    ("POST", "/membership-tier-election"): "tier_election_pre_entry",
    ("GET", "/special-offers/orders/{order_id}/result"): "payment_pre_entry",
    ("POST", "/special-offers/orders/{order_id}/recheck"): "payment_pre_entry",
    ("POST", "/auth/send-verification"): "email_verification_pre_entry",
    ("GET", "/auth/verify-email"): "email_verification_pre_entry",
    ("GET", "/profiles/me"): "profile_projection_pre_entry",
    ("PATCH", "/profiles/me"): "profile_projection_pre_entry",
    ("POST", "/credentials/visibility"): "credential_visibility_current_user",
    ("GET", "/community/profiles/{user_id}/window"): "profile_window_current_user",
    ("GET", "/credentials/verify/{credential_number}"): "public_credential_verification",
    # DCSA01: closed static bootstrap carries no subject/resource facts.
    ("GET", "/assessments/presentation-texts"): "public_assessment_presentation",
    ("GET", "/practice/presentation-texts"): "public_practice_presentation",
    ("GET", "/pro/presentation-texts"): "public_pro_presentation",
    ("GET", "/connect-account/texts"): "public_connect_presentation",
    ("GET", "/api/gift-cards/availability"): "public_gift_availability",
    ("POST", "/api/gift-cards/checkout"): "gift_current_user_pre_entry",
    ("GET", "/api/gift-cards/orders"): "gift_current_user_pre_entry",
    ("GET", "/api/gift-cards/orders/{order_id}"): "gift_current_user_pre_entry",
    ("POST", "/api/gift-cards/redeem"): "gift_current_user_pre_entry",
    ("GET", "/invitations/{token}/entry"): "invitation_entry_pre_entry",
    ("POST", "/invitations/redeem"): "invitation_redeem_pre_entry",
    ("POST", "/referrals/redeem"): "referral_redeem_pre_entry",
    ("GET", "/app/render-inputs"): "render_inputs_pre_entry",
    ("POST", "/account/deletion/preflight"): "account_deletion_preflight",
    ("POST", "/account/deletion/execute"): "account_deletion_execute",
    (
        "POST",
        "/operator/users/{user_id}/deletion/execute",
    ): "account_deletion_operator_execute",
    (
        "POST",
        "/admin/ops/local-sandbox/e2e-traces",
    ): "local_sandbox_acceptance_trace_setup",
    (
        "POST",
        "/admin/ops/local-sandbox/e2e-traces/{trace_id}/cleanup",
    ): "local_sandbox_acceptance_trace_cleanup",
    (
        "POST",
        "/admin/ops/local-sandbox/e2e-traces/{trace_id}/verify-cleanup",
    ): "local_sandbox_acceptance_trace_cleanup_verification",
    ("POST", "/api/acquisition-intents"): "acquisition_intent",
    (
        "POST",
        "/api/acquisition-intents/{acquisition_intent_id}/bind",
    ): "acquisition_continuation",
    ("GET", "/api/acquisition-intents/next"): "acquisition_continuation",
    ("POST", "/api/marketing/conversion-signal"): "registration_signal_pre_entry",
    # Withdrawal has to reach the learner who never entered. The policy
    # promises every signed-in learner that the server sends no further events
    # about the account, including the one stranded at the paywall, and it is
    # that learner's unsent signals that would otherwise stay sendable.
    ("DELETE", "/api/marketing/conversion-signal"): "marketing_revocation_pre_entry",
    # Require authentication to access the ledger.
    ("POST", "/api/marketing/consent-decision"): "marketing_consent_ledger_pre_entry",
    ("POST", "/api/marketing/attribution-visit"): "marketing_attribution_visit_pre_entry",
    # The registration link and its revocation carry `get_current_user`: the
    # subject exists but has not necessarily entered the app, exactly like the
    # conversion-signal pair above them.
    ("POST", "/api/marketing/attribution-registration"): "attribution_registration_pre_entry",
    ("DELETE", "/api/marketing/attribution"): "marketing_revocation_pre_entry",
    ("GET", "/landing/intro-courses"): "public_landing",
    ("GET", "/landing/popular-courses"): "public_landing",
    ("GET", "/landing/teachers"): "public_landing",
    ("GET", "/courses"): "public_discovery",
    ("GET", "/courses/"): "public_discovery",
    ("GET", "/courses/{slug}/pricing"): "public_discovery",
    ("GET", "/courses/by-slug/{slug}"): "public_discovery_optional_identity",
    (
        "GET",
        "/courses/{course_id_or_slug}/entry-view",
    ): "public_discovery_optional_identity",
    ("GET", "/courses/{course_id}/public"): "public_discovery",
    ("GET", "/courses/{course_id}"): "public_discovery_optional_identity",
    ("GET", "/api/courses/{slug}/pricing"): "public_discovery",
    ("POST", "/api/billing/create-subscription"): "payment_pre_entry",
    ("GET", "/api/billing/membership-offers"): "payment_pre_entry",
    ("GET", "/api/billing/onboarding-checkout-state"): "payment_pre_entry",
    ("POST", "/api/billing/resolve-checkout-session"): "payment_pre_entry",
    ("POST", "/api/billing/cancel-subscription-intent"): "payment_pre_entry",
    # Allow billing portal access after a failed card payment ends membership.
    ("POST", "/api/billing/portal-session"): "payment_pre_entry",
    ("POST", "/api/billing/apple/cancel-subscription-intent"): "payment_pre_entry",
    ("POST", "/api/billing/google/cancel-subscription-intent"): "payment_pre_entry",
    ("POST", "/api/billing/reactivate-membership"): "payment_pre_entry",
    ("POST", "/api/checkout/create"): "payment_pre_entry",
    ("GET", "/api/checkout/result"): "payment_pre_entry",
    ("POST", "/api/native-payments/prepare"): "payment_pre_entry",
    ("POST", "/api/native-payments/apple/verify"): "payment_pre_entry",
    ("POST", "/api/native-payments/google/verify"): "payment_pre_entry",
    ("POST", "/api/stripe/webhook"): "webhook",
    ("POST", "/api/stripe/accounts/webhook"): "webhook",
    ("POST", "/api/stripe/sessions/webhook"): "webhook",
    ("POST", "/api/app-store-server/notifications/v2"): "webhook",
    ("POST", "/classrooms/provider/livekit/webhook"): "webhook",
    ("GET", "/api/course-bundles/{bundle_id}"): "public_discovery",
    ("GET", "/api/discovery/feed"): "public_discovery",
    (
        "GET",
        "/api/discovery/course-catalog/featured-packages",
    ): "public_discovery",
    (
        "GET",
        "/api/special-offers/{special_offer_id}/package-preview",
    ): "public_discovery",
    (
        "GET",
        "/api/special-offers/{special_offer_id}/package-view",
    ): "public_discovery_optional_identity",
    (
        "GET",
        "/api/social-previews/offers/{special_offer_id}",
    ): "public_social_preview",
    (
        "GET",
        "/api/teacher-identities/{teacher_id}",
    ): "public_teacher_projection",
    (
        "GET",
        "/api/teacher-presence/assets/public/{teacher_id}",
    ): "public_teacher_projection",
    (
        "GET",
        "/api/teacher-presence/assets/{presence_asset_id}/render",
    ): "public_teacher_presence_media_delivery",
    (
        "POST",
        "/api/course-bundles/{bundle_id}/checkout-session",
    ): "payment_pre_entry",
    (
        "POST",
        "/api/special-offers/{special_offer_id}/checkout-session",
    ): "payment_pre_entry",
    (
        "POST",
        "/api/special-offers/{special_offer_id}/acquisition-checkout-session",
    ): "payment_pre_entry",
    ("POST", "/api/media/profile-avatar/init"): "onboarding_avatar_pre_entry",
    ("POST", "/api/profile/avatar/attach"): "onboarding_avatar_pre_entry",
    (
        "PUT",
        "/api/media-assets/{media_asset_id}/upload-bytes",
    ): "onboarding_avatar_shared_media_pre_entry",
    (
        "POST",
        "/api/media-assets/{media_asset_id}/upload-completion",
    ): "onboarding_avatar_shared_media_pre_entry",
    (
        "GET",
        "/api/media-assets/{media_asset_id}/status",
    ): "onboarding_avatar_shared_media_pre_entry",
    (
        "GET",
        "/api/media/hls/{media_asset_id}/playlist",
    ): "signed_media_delivery",
    (
        "GET",
        "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}",
    ): "signed_media_delivery",
    # CG.11.6-D AMENDMENT V §C.4: the learner Replay media route accepts an
    # app-issued replay-scoped proof as a query parameter (a media element can
    # carry no header). Without the parameter the bearer path enforces app
    # entry exactly as before, inside the handler; with it, entry is proven
    # below the route by the surface service.
    (
        "GET",
        "/classrooms/{classroom_id}/replay/{replay_id}/media",
    ): "app_entry_or_replay_token_media_delivery",
    ("GET", "/mcp/logs"): "diagnostic_mcp",
    ("POST", "/mcp/logs"): "diagnostic_mcp",
    ("GET", "/mcp/dev-operator"): "diagnostic_mcp",
    ("POST", "/mcp/dev-operator"): "diagnostic_mcp",
    ("GET", "/mcp/media-control-plane"): "diagnostic_mcp",
    ("POST", "/mcp/media-control-plane"): "diagnostic_mcp",
    ("GET", "/mcp/domain-observability"): "diagnostic_mcp",
    ("POST", "/mcp/domain-observability"): "diagnostic_mcp",
    ("GET", "/mcp/verification"): "diagnostic_mcp",
    ("POST", "/mcp/verification"): "diagnostic_mcp",
    ("GET", "/mcp/supabase-observability"): "diagnostic_mcp",
    ("POST", "/mcp/supabase-observability"): "diagnostic_mcp",
    ("GET", "/mcp/stripe-observability"): "diagnostic_mcp",
    ("POST", "/mcp/stripe-observability"): "diagnostic_mcp",
    ("GET", "/mcp/netlify-observability"): "diagnostic_mcp",
    ("POST", "/mcp/netlify-observability"): "diagnostic_mcp",
    ("GET", "/flow/{flow_id}/explain"): "diagnostic",
    ("GET", "/flow/{flow_id}/report"): "diagnostic",
    ("GET", "/flow/{flow_id}/preflight"): "diagnostic",
    ("POST", "/flow/{flow_id}/preflight-simulate"): "diagnostic",
    ("GET", "/flow/{flow_id}/apple-jws-trust"): "diagnostic",
    ("GET", "/healthz"): "diagnostic",
    ("GET", "/readyz"): "diagnostic",
    ("GET", "/metrics"): "diagnostic",
}


def _mounted_routes() -> list[tuple[RouteKey, APIRoute]]:
    routes: list[tuple[RouteKey, APIRoute]] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"}):
            routes.append(((method, route.path), route))
    return routes


def _dependency_names(route: APIRoute) -> set[str]:
    names: set[str] = set()

    def walk(dependant) -> None:
        call = dependant.call
        name = getattr(call, "__name__", None)
        if name:
            names.add(name)
        for child in dependant.dependencies:
            walk(child)

    walk(route.dependant)
    return names


def _direct_dependency_names(route: APIRoute) -> set[str]:
    return {
        name
        for dependency in route.dependant.dependencies
        if (name := getattr(dependency.call, "__name__", None))
    }


def _describe_route(key: RouteKey, route: APIRoute, reason: str) -> str:
    method, path = key
    return (
        f"{method} {path}: {reason}; "
        f"direct={sorted(_direct_dependency_names(route))}; "
        f"all={sorted(_dependency_names(route))}"
    )


def test_non_app_entry_routes_are_explicitly_classified() -> None:
    unclassified = [
        _describe_route(key, route, "missing non-app-entry classification")
        for key, route in _mounted_routes()
        if APP_ENTRY_ENFORCEMENT_DEPENDENCY not in _dependency_names(route)
        and key not in NON_APP_ENTRY_ROUTE_CLASSIFICATIONS
    ]

    assert unclassified == []


def test_create_profile_route_is_profile_completion_pre_entry() -> None:
    assert (
        NON_APP_ENTRY_ROUTE_CLASSIFICATIONS[("POST", "/auth/onboarding/create-profile")]
        == "onboarding_profile_completion_pre_entry"
    )


def test_media_pre_entry_allowlist_is_limited_to_onboarding_avatar_exception() -> None:
    assert "media_upload_pre_entry" not in set(
        NON_APP_ENTRY_ROUTE_CLASSIFICATIONS.values()
    )
    actual = {
        key
        for key, classification in NON_APP_ENTRY_ROUTE_CLASSIFICATIONS.items()
        if classification
        in {
            "onboarding_avatar_pre_entry",
            "onboarding_avatar_shared_media_pre_entry",
        }
    }

    assert actual == ONBOARDING_AVATAR_PRE_ENTRY_ROUTE_KEYS


def test_generic_media_runtime_routes_require_app_entry_dependency() -> None:
    routes = dict(_mounted_routes())

    for key in GENERIC_MEDIA_APP_ENTRY_ROUTE_KEYS:
        route = routes[key]
        assert key not in NON_APP_ENTRY_ROUTE_CLASSIFICATIONS
        assert APP_ENTRY_ENFORCEMENT_DEPENDENCY in _dependency_names(route)


def test_every_app_entry_route_uses_entry_state_enforcement() -> None:
    violations = [
        _describe_route(key, route, "app-entry route missing entry-state enforcement")
        for key, route in _mounted_routes()
        if key not in NON_APP_ENTRY_ROUTE_CLASSIFICATIONS
        and APP_ENTRY_ENFORCEMENT_DEPENDENCY not in _dependency_names(route)
    ]

    assert violations == []


def test_app_entry_enforcement_reuses_entry_state_computation() -> None:
    source = Path("backend/app/auth.py").read_text(encoding="utf-8")

    assert "build_entry_state" in source
    assert "memberships_repo" not in source
    assert "is_membership_row_active" not in source


def test_create_profile_route_has_no_commerce_repository_authority() -> None:
    module_source = Path("backend/app/routes/auth.py").read_text(encoding="utf-8")
    handler_source = inspect.getsource(auth_routes.create_onboarding_profile)

    forbidden_repository_imports = (
        "memberships as memberships_repo",
        "orders as orders_repo",
        "payments as payments_repo",
        "course_enrollments as course_enrollments_repo",
        "from ..repositories import memberships",
        "from ..repositories import orders",
        "from ..repositories import payments",
        "from ..repositories import course_enrollments",
    )
    forbidden_handler_authority = (
        "memberships_repo",
        "orders_repo",
        "payments_repo",
        "course_enrollments_repo",
        "create_course_enrollment",
        "mark_order_paid",
        "record_payment",
        "upsert_membership",
        "app.memberships",
        "app.orders",
        "app.payments",
        "app.course_enrollments",
    )

    for forbidden in forbidden_repository_imports:
        assert forbidden not in module_source
    for forbidden in forbidden_handler_authority:
        assert forbidden not in handler_source


def test_auth_only_dependencies_are_confined_to_explicit_pre_entry_routes() -> None:
    violations: list[str] = []
    for key, route in _mounted_routes():
        direct_auth_only = _direct_dependency_names(route) & AUTH_ONLY_DEPENDENCIES
        if not direct_auth_only:
            continue
        if key in NON_APP_ENTRY_ROUTE_CLASSIFICATIONS:
            continue
        violations.append(
            _describe_route(
                key,
                route,
                f"direct auth-only dependency {sorted(direct_auth_only)}",
            )
        )

    assert violations == []


def test_role_dependencies_compose_with_entry_state_enforcement() -> None:
    violations: list[str] = []
    for key, route in _mounted_routes():
        role_dependencies = _dependency_names(route) & ROLE_DEPENDENCIES
        if not role_dependencies:
            continue
        if APP_ENTRY_ENFORCEMENT_DEPENDENCY in _dependency_names(route):
            continue
        violations.append(
            _describe_route(
                key,
                route,
                f"role dependency without entry-state enforcement {sorted(role_dependencies)}",
            )
        )

    assert violations == []
