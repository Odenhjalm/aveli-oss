from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BACKEND_APP = ROOT / "backend" / "app"
FRONTEND_LIB = ROOT / "frontend" / "lib"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _repo_relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _runtime_source(paths: tuple[Path, ...]) -> str:
    return "\n".join(_read(path) for path in paths if path.exists())


def test_verify_email_runtime_does_not_complete_onboarding_or_activate_membership() -> None:
    source = _runtime_source(
        (
            BACKEND_APP / "routes" / "email_verification.py",
            BACKEND_APP / "services" / "email_verification.py",
            BACKEND_APP / "services" / "onboarding_state.py",
        )
    )

    forbidden_fragments = (
        "mark_create_profile_step_complete",
        "_complete_onboarding_at_canonical_route",
        "onboarding_state = 'completed'",
        "onboarding_state = 'welcome_pending'",
        "update_profile",
        "upsert_membership",
        "app.memberships",
        "record_payment",
        "mark_order_paid",
    )
    for forbidden in forbidden_fragments:
        assert forbidden not in source, forbidden


def test_verify_email_response_does_not_expose_profile_membership_or_entry_readiness() -> None:
    route_source = _read(BACKEND_APP / "routes" / "email_verification.py")

    assert 'return {"status": result["status"]}' in route_source
    for forbidden in (
        "can_enter_app",
        "membership_active",
        "needs_onboarding",
        "needs_payment",
        "profile",
        "display_name",
    ):
        assert forbidden not in route_source, forbidden


def test_invitation_activation_wrong_account_path_fails_closed() -> None:
    source = _read(BACKEND_APP / "routes" / "auth.py")

    required_fragments = (
        "if current_email != locked_recipient_email",
        "INVITATION_EMAIL_MISMATCH",
        "authenticated_identity_guard",
        "_raise_invitation_activation_error",
    )
    forbidden_fragments = (
        "replacement_email",
        "switch_account",
        "fallback_identity",
    )

    for required in required_fragments:
        assert required in source, required
    for forbidden in forbidden_fragments:
        assert forbidden not in source, forbidden


def test_backend_owned_session_recovery_surface_exists_for_required_contract_categories() -> None:
    runtime_source = _runtime_source(
        tuple((BACKEND_APP / "routes").glob("*.py"))
        + tuple((BACKEND_APP / "services").glob("*.py"))
    ).lower()

    required_categories = {
        "verification-link recovery": ("verification", "recovery"),
        "invite-link recovery": ("invite", "recovery"),
        "checkout-return recovery": ("checkout", "recovery"),
        "lost local token recovery": ("lost", "token", "recovery"),
        "expired-access-token recovery": ("expired", "token", "recovery"),
        "existing-session mismatch recovery": ("mismatch", "recovery"),
    }

    missing = [
        category
        for category, fragments in required_categories.items()
        if not all(fragment in runtime_source for fragment in fragments)
    ]

    assert missing == [], (
        "Phase C must add backend-owned recovery semantics for: "
        + ", ".join(missing)
    )


def test_api_paths_expose_backend_owned_recovery_surface_before_frontend_recovery_logic() -> None:
    api_paths = _read(FRONTEND_LIB / "api" / "api_paths.dart")

    assert "recovery" in api_paths.lower(), (
        "Frontend cannot implement lost-session, checkout-return, invite-link, "
        "or verification-link continuation until a backend-owned recovery API "
        "surface exists in ApiPaths."
    )


def test_frontend_verify_email_does_not_decode_or_interpret_verification_token_locally() -> None:
    source = _read(
        FRONTEND_LIB / "features" / "auth" / "presentation" / "verify_email_page.dart"
    )

    forbidden_fragments = (
        "base64Url.decode",
        "jsonDecode",
        "_extractEmailFromToken",
        "decoded['sub']",
    )

    for forbidden in forbidden_fragments:
        assert forbidden not in source, (
            "Verification token identity must be interpreted by backend-owned "
            f"verification/recovery semantics, not frontend code: {forbidden}"
        )


def test_frontend_checkout_return_recovers_auth_before_owning_checkout_resolution() -> None:
    checkout_page = _read(
        FRONTEND_LIB
        / "features"
        / "paywall"
        / "presentation"
        / "checkout_result_page.dart"
    )

    recovery_call = "authControllerProvider.notifier).loadSession()"
    checkout_page = "".join(checkout_page.split())
    owning_resolver_call = "api.resolveMembershipCheckout(sessionId:sessionId,orderId:orderId,"
    assert recovery_call in checkout_page
    assert owning_resolver_call in checkout_page
    assert checkout_page.index(recovery_call) < checkout_page.index(
        owning_resolver_call
    ), (
        "Auth session recovery must complete before the checkout owner consumes "
        "its own correlation identifiers."
    )


def test_frontend_session_expiry_does_not_reset_to_anonymous_without_backend_recovery() -> None:
    source = _read(FRONTEND_LIB / "core" / "auth" / "auth_controller.dart")

    assert "recovery" in source.lower(), (
        "Expired sessions must request backend-owned recovery semantics before "
        "the frontend resets auth state."
    )
    handler = source[source.index("Future<void> _handleSessionExpired()") :]
    handler = handler[: handler.index("@override")]
    assert "AuthRecoveryStatus.reauthenticationRequired" in handler
    assert "_repo.logout()" not in handler
    assert "state = const AuthState();" not in handler


def test_frontend_router_does_not_treat_checkout_resolver_route_as_authority() -> None:
    router = _read(FRONTEND_LIB / "core" / "routing" / "app_router.dart")

    assert "_isCheckoutResolverRoute" not in router, (
        "Checkout return route allowance must be backend recovery-authorized, "
        "not inferred from session_id presence in frontend routing."
    )


def test_phase_b_harness_scans_only_sources_and_contracts() -> None:
    this_file = Path(__file__)
    source = _read(this_file)

    forbidden_mutation_markers = (
        "execute" + "_sql",
        "apply" + "_migration",
        "supabase" + " db",
        "ALTER" + " TABLE",
        "UPDATE" + " app.",
        "INSERT" + " INTO app.",
        "DELETE" + " FROM app.",
    )
    for marker in forbidden_mutation_markers:
        assert marker not in source, (
            f"{_repo_relative(this_file)} must remain a read-only audit harness"
        )
