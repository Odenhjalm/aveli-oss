from __future__ import annotations

import importlib

import pytest


def _router():
    return importlib.import_module("tools.verification.capability_router")


def _local_plan():
    return _router().build_plan(
        profile="deterministic-local",
        required_capabilities=(),
    )


def test_deterministic_local_never_routes_mcp_bootstrap() -> None:
    assert not any(step.startswith("mcp:") for step in _local_plan().steps)


def test_deterministic_local_never_routes_stripe_verification() -> None:
    assert "external:stripe" not in _local_plan().steps


def test_deterministic_local_never_routes_supabase_verification() -> None:
    assert "external:supabase" not in _local_plan().steps


def test_deterministic_local_never_routes_remote_database_verification() -> None:
    assert "external:remote-database" not in _local_plan().steps


def test_deterministic_local_never_routes_environment_file_loading() -> None:
    assert "environment-file" not in _local_plan().steps


def test_deterministic_local_routes_replay_and_runtime_through_local_database() -> None:
    assert {
        "local:database",
        "local:baseline-replay",
        "local:backend-runtime",
    }.issubset(_local_plan().steps)


def test_undeclared_external_capabilities_are_not_required() -> None:
    states = _local_plan().capability_states
    assert states["external:supabase"] == "NOT_REQUIRED"
    assert states["external:stripe"] == "NOT_REQUIRED"
    assert states["external:fly"] == "NOT_REQUIRED"
    assert states["external:remote-database"] == "NOT_REQUIRED"
    assert states["production:read-evidence"] == "NOT_REQUIRED"


def test_declared_required_capability_is_never_not_required() -> None:
    plan = _router().build_plan(
        profile="capability",
        required_capabilities=("external:stripe",),
    )
    assert plan.capability_states["external:stripe"] == "REQUIRED"
    assert "external:stripe" in plan.steps


def test_unknown_capability_fails_closed() -> None:
    router = _router()
    with pytest.raises(router.CapabilityDeclarationError, match="unknown capability"):
        router.build_plan(
            profile="capability",
            required_capabilities=("external:guess",),
        )


def test_duplicate_and_contradictory_declarations_fail_closed() -> None:
    router = _router()
    with pytest.raises(router.CapabilityDeclarationError, match="duplicate"):
        router.build_plan(
            profile="capability",
            required_capabilities=("external:stripe", "external:stripe"),
        )
    with pytest.raises(router.CapabilityDeclarationError, match="contradictory"):
        router.build_plan(
            profile="deterministic-local",
            required_capabilities=("external:stripe",),
        )


def test_release_profile_retains_required_external_and_release_gates() -> None:
    plan = _router().build_plan(profile="release", required_capabilities=())
    assert {
        "external:supabase",
        "external:stripe",
        "external:fly",
        "external:remote-database",
        "production:read-evidence",
        "release:verification",
    }.issubset(plan.steps)
