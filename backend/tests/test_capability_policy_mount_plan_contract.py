from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
from typing import Any

import pytest

from app import capability_policy_asgi as capability_policy_asgi_module
from app.capability_policy import (
    APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES,
    PASS_THROUGH_NO_DECISION,
)
from app.capability_policy_asgi import (
    CAPABILITY_POLICY_ADAPTER_VERSION,
    CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE,
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
    FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
    CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    CAPABILITY_POLICY_MOUNT_MODE_OFF,
    CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF,
    CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
    CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
    CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
    CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE,
    CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE,
    CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED,
    CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK,
    CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    CapabilityPolicyAsgiAdapter,
    CapabilityPolicyStartupMetadata,
    build_capability_policy_startup_metadata,
    build_capability_policy_mount_plan,
    capability_policy_adapter_kwargs_from_mount_readiness,
    capability_policy_mount_operational_metadata,
    capability_policy_route_order_snapshot_hash,
    capability_policy_startup_metadata_mark_mounted,
    capability_policy_startup_metadata_from_mount_readiness,
    evaluate_capability_policy_mount_readiness,
    run_capability_policy_adapter_boot_self_check,
)
from app.capability_route_registry import (
    CAPABILITY_ROUTE_REGISTRY,
    REGISTRY_VERSION,
    lookup_static_mount_surface_classification,
)
from app.config import Settings


Message = dict[str, Any]
Scope = dict[str, Any]
REQUIRED_PRE_PRODUCTION_MOUNT_CHECKS = frozenset(
    {
        "exact_middleware_order",
        "route_order_snapshot_self_check",
        "shadow_mode_no_denial",
        "rollback_flag_off",
        "latency_smoke",
        "concurrency_smoke",
        "observability_redaction",
        "beta_behavior_preservation",
    }
)
FORBIDDEN_EVENT_FIELDS = {
    "body",
    "headers",
    "cookies",
    "authorization",
    "token",
    "access_token",
    "refresh_token",
    "receipt",
    "jws",
    "provider_payload",
    "checkout_secret",
    "signed_url",
    "raw_id",
    "secret",
}
REQUIRED_STARTUP_METADATA_FIELDS = {
    "requested_mode",
    "effective_mode",
    "adapter_should_mount",
    "adapter_mounted",
    "no_mount_reason",
    "blockers",
    "adapter_version",
    "registry_version",
    "route_order_snapshot_hash",
    "runtime_posture",
    "telemetry_mode",
    "may_deny",
    "non_authoritative",
    "no_runtime_effect",
}
FORBIDDEN_STARTUP_METADATA_FIELDS = FORBIDDEN_EVENT_FIELDS | {
    "user",
    "users",
    "user_id",
    "raw_request_path",
    "provider",
    "database_id",
    "db_identifier",
    "entitlement_state",
    "beta_truth",
    "auth_boundary",
    "request_headers",
}


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _scope(
    *,
    method: str = "PATCH",
    path: str = "/profiles/me",
    headers: tuple[tuple[bytes, bytes], ...] = (),
) -> Scope:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "headers": headers,
    }


def _send_collector(messages: list[Message]):
    async def send(message: Message) -> None:
        messages.append(message)

    return send


def _receive_with_state() -> tuple[Any, dict[str, int]]:
    state = {"calls": 0}

    async def receive() -> Message:
        state["calls"] += 1
        return {"type": "http.request", "body": b"", "more_body": False}

    return receive, state


async def _downstream_app(scope, receive, send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 204,
            "headers": ((b"x-downstream", b"unchanged"),),
        }
    )
    await send({"type": "http.response.body", "body": b""})


async def _call_asgi(app, scope: Scope, receive) -> list[Message]:
    messages: list[Message] = []
    await app(scope, receive, _send_collector(messages))
    return messages


def _status(messages: list[Message]) -> int:
    return int(next(message for message in messages if message["type"] == "http.response.start")["status"])


def _response_headers(messages: list[Message]) -> dict[bytes, bytes]:
    start = next(message for message in messages if message["type"] == "http.response.start")
    return {name.lower(): value for name, value in tuple(start.get("headers", ()))}


def _mounted_dynamic_route_keys() -> tuple[tuple[str, str], ...]:
    from app.main import app

    mounted: list[tuple[str, str]] = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if methods is None or path is None or "{" not in path:
            continue
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            if (method, path) in CAPABILITY_ROUTE_REGISTRY:
                mounted.append((method, path))
    return tuple(mounted)


def _build_future_plan_stack(
    *,
    mount_mode: str = CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    runtime_posture: str = "canonical_production_web",
    telemetry_mode: str | None = None,
    events: list[dict[str, Any]] | None = None,
):
    selected_telemetry_mode = (
        telemetry_mode
        if telemetry_mode is not None
        else (
            CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
            if events is not None
            else CAPABILITY_POLICY_TELEMETRY_MODE_OFF
        )
    )
    plan = build_capability_policy_mount_plan(
        mount_mode=mount_mode,
        runtime_posture=runtime_posture,
        telemetry_mode=selected_telemetry_mode,
    )
    if not plan.should_mount_adapter:
        return _downstream_app
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=plan.mount_mode,
        runtime_posture=plan.runtime_posture,
        telemetry_mode=plan.telemetry_mode,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    return CapabilityPolicyAsgiAdapter(
        _downstream_app,
        **capability_policy_adapter_kwargs_from_mount_readiness(
            readiness,
            observability_sink=None if events is None else events.append,
        ),
    )


def test_production_config_defaults_to_off_with_missing_env(monkeypatch) -> None:
    for key in (
        "CAPABILITY_POLICY_MOUNT_MODE",
        "CAPABILITY_POLICY_RUNTIME_POSTURE",
        "CAPABILITY_POLICY_TELEMETRY_MODE",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=None)

    assert settings.capability_policy_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert settings.capability_policy_runtime_posture == "canonical_production_web"
    assert settings.capability_policy_telemetry_mode == CAPABILITY_POLICY_TELEMETRY_MODE_OFF


def test_production_config_rejects_invalid_rollout_values(monkeypatch) -> None:
    monkeypatch.setenv("CAPABILITY_POLICY_MOUNT_MODE", "shadow-with-deny")
    with pytest.raises(ValueError, match="CAPABILITY_POLICY_MOUNT_MODE"):
        Settings(_env_file=None)

    monkeypatch.setenv("CAPABILITY_POLICY_MOUNT_MODE", CAPABILITY_POLICY_MOUNT_MODE_OFF)
    monkeypatch.setenv("CAPABILITY_POLICY_RUNTIME_POSTURE", "posture_from_header")
    with pytest.raises(ValueError, match="CAPABILITY_POLICY_RUNTIME_POSTURE"):
        Settings(_env_file=None)

    monkeypatch.setenv("CAPABILITY_POLICY_RUNTIME_POSTURE", "canonical_production_web")
    monkeypatch.setenv("CAPABILITY_POLICY_TELEMETRY_MODE", "sync_full_payload")
    with pytest.raises(ValueError, match="CAPABILITY_POLICY_TELEMETRY_MODE"):
        Settings(_env_file=None)

    monkeypatch.setenv("CAPABILITY_POLICY_TELEMETRY_MODE", "safe_sampled")
    with pytest.raises(ValueError, match="CAPABILITY_POLICY_TELEMETRY_MODE"):
        Settings(_env_file=None)

    monkeypatch.setenv(
        "CAPABILITY_POLICY_TELEMETRY_MODE",
        CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    settings = Settings(_env_file=None)
    assert settings.capability_policy_telemetry_mode == (
        CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
    )


def test_config_posture_vocabulary_matches_evaluator_source_of_truth() -> None:
    for posture in APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES:
        settings = Settings(
            _env_file=None,
            CAPABILITY_POLICY_RUNTIME_POSTURE=posture,
        )
        assert settings.capability_policy_runtime_posture == posture


def test_default_mount_plan_is_off_and_has_zero_adapter_impact() -> None:
    plan = build_capability_policy_mount_plan()

    assert CAPABILITY_POLICY_DEFAULT_MOUNT_MODE == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert plan.mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert plan.telemetry_mode == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert plan.should_mount_adapter is False
    assert plan.may_deny is False
    assert plan.requires_boot_self_check is False
    assert plan.required_middleware_order == ()


def test_default_off_stack_is_identical_to_no_adapter_for_deny_candidate() -> None:
    off_stack = _build_future_plan_stack()
    receive, receive_state = _receive_with_state()

    off_messages = _run(_call_asgi(off_stack, _scope(), receive))
    baseline_messages = _run(_call_asgi(_downstream_app, _scope(), receive))

    assert off_messages == baseline_messages
    assert receive_state["calls"] == 0


def test_shadow_mode_evaluates_but_never_denies_or_changes_response() -> None:
    events: list[dict[str, Any]] = []
    stack = _build_future_plan_stack(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="ios_external_beta_readonly",
        events=events,
    )
    receive, receive_state = _receive_with_state()

    messages = _run(_call_asgi(stack, _scope(), receive))

    assert _status(messages) == 204
    assert _response_headers(messages)[b"x-downstream"] == b"unchanged"
    assert receive_state["calls"] == 0
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["runtime_decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE
    assert events[0]["pre_body_denied"] is False
    assert events[0]["deny_category"] is None
    assert events[0]["candidate_deny_category"] == "deny_beta_write"
    assert events[0]["candidate_reason_code"] == "capability_policy_posture_deny"
    assert events[0]["non_authoritative"] is True
    assert events[0]["shadow_only"] is True
    assert events[0]["no_runtime_effect"] is True
    assert events[0]["would_deny_not_enforced"] is True
    assert events[0]["may_deny"] is False


def test_shadow_observability_failure_does_not_change_pass_through() -> None:
    def failing_sink(_event: dict[str, Any]) -> None:
        raise RuntimeError("telemetry unavailable")

    stack = CapabilityPolicyAsgiAdapter(
        _downstream_app,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=failing_sink,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    receive, _receive_state = _receive_with_state()

    messages = _run(_call_asgi(stack, _scope(), receive))

    assert _status(messages) == 204
    assert _response_headers(messages)[b"x-downstream"] == b"unchanged"


def test_direct_adapter_construction_defaults_to_shadow_not_enforce() -> None:
    events: list[dict[str, Any]] = []
    stack = CapabilityPolicyAsgiAdapter(
        _downstream_app,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, _receive_state = _receive_with_state()

    messages = _run(_call_asgi(stack, _scope(), receive))

    assert stack.mount_mode == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert _status(messages) == 204
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["runtime_decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE
    assert events[0]["deny_category"] is None
    assert events[0]["candidate_deny_category"] == "deny_beta_write"
    assert events[0]["non_authoritative"] is True


def test_shadow_telemetry_redacts_token_bearing_paths() -> None:
    events: list[dict[str, Any]] = []
    stack = _build_future_plan_stack(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        events=events,
    )
    receive, _receive_state = _receive_with_state()

    _run(
        _call_asgi(
            stack,
            _scope(
                method="GET",
                path="/api/media/hls/media-123/segment/raw-token/segment-001.ts",
            ),
            receive,
        )
    )

    serialized = json.dumps(events[0], default=list)
    assert not set(events[0]) & FORBIDDEN_EVENT_FIELDS
    assert events[0]["policy_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert events[0]["non_authoritative"] is True
    assert events[0]["shadow_only"] is True
    assert events[0]["no_runtime_effect"] is True
    assert events[0]["would_deny_not_enforced"] is False
    assert events[0]["runtime_decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    assert events[0]["deny_category"] is None
    assert events[0]["pre_body_denied"] is False
    assert events[0]["safe_response_category"] == "pass_through_no_response"
    assert events[0]["adapter_version"] == CAPABILITY_POLICY_ADAPTER_VERSION
    assert events[0]["route_order_snapshot_hash"] == FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
    assert events[0]["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
    assert events[0]["may_deny"] is False
    assert events[0]["self_check_blockers"] == ()
    assert events[0]["adapter_mounted"] is True
    assert "candidate_deny_category" not in events[0]
    assert "candidate_reason_code" not in events[0]
    assert "candidate_safe_response_category" not in events[0]
    assert events[0]["path_observed"] == (
        "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"
    )
    assert "raw-token" not in serialized
    assert "media-123" not in serialized
    assert "segment-001.ts" not in serialized


def test_enforce_mode_is_not_available_without_later_ratification() -> None:
    with pytest.raises(ValueError, match="not ratified"):
        build_capability_policy_mount_plan(
            mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
            runtime_posture="ios_external_beta_readonly",
        )

    plan = build_capability_policy_mount_plan(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        runtime_posture="ios_external_beta_readonly",
        production_enforce_ratified=True,
    )
    assert plan.should_mount_adapter is True
    assert plan.may_deny is True
    assert plan.requires_boot_self_check is True


def test_future_mount_helper_requires_explicit_validated_mount_mode() -> None:
    shadow_readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    events: list[dict[str, Any]] = []
    event_sink = events.append

    adapter_kwargs = capability_policy_adapter_kwargs_from_mount_readiness(
        shadow_readiness,
        observability_sink=event_sink,
    )

    assert adapter_kwargs["mount_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert adapter_kwargs["runtime_posture"] == "canonical_production_web"
    assert adapter_kwargs["observability_sink"] is event_sink
    assert adapter_kwargs["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
    assert adapter_kwargs["self_check_blockers"] == ()
    assert adapter_kwargs["adapter_mounted"] is True

    off_readiness = evaluate_capability_policy_mount_readiness()
    with pytest.raises(ValueError, match="no capability policy adapter mount"):
        capability_policy_adapter_kwargs_from_mount_readiness(off_readiness)


def test_missing_mount_mode_never_defaults_future_plan_to_enforce() -> None:
    plan = build_capability_policy_mount_plan(
        runtime_posture="ios_external_beta_readonly",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )

    assert plan.mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert plan.should_mount_adapter is False
    assert plan.may_deny is False
    assert plan.telemetry_mode == CAPABILITY_POLICY_TELEMETRY_MODE_OFF


def test_unknown_mode_and_enabled_unknown_posture_are_rejected() -> None:
    with pytest.raises(ValueError, match="mount mode"):
        build_capability_policy_mount_plan(mount_mode="surprise")

    with pytest.raises(ValueError, match="runtime posture"):
        build_capability_policy_mount_plan(
            mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture="reviewer_from_header",
        )

    assert build_capability_policy_mount_plan(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ignored_when_off",
    ).should_mount_adapter is False


def test_exact_future_order_is_declared_but_production_remains_unmounted() -> None:
    from app.main import app

    middleware_names = [
        getattr(middleware.cls, "__name__", str(middleware.cls))
        for middleware in app.user_middleware
    ]

    assert CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER == (
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
        "CapabilityPolicyAsgiAdapter",
    )
    assert middleware_names == [
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    ]
    assert "CapabilityPolicyAsgiAdapter" not in middleware_names


def test_boot_self_check_runs_only_when_adapter_is_enabled() -> None:
    assert run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ignored_when_off",
    ) == ()

    assert run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    ) == ()

    assert run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=None,
    ) == ("route_order_snapshot_unavailable",)


def test_boot_self_check_detects_route_order_snapshot_mismatch() -> None:
    mounted = _mounted_dynamic_route_keys()
    assert mounted

    blockers = run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=tuple(reversed(mounted)),
    )

    assert "route_order_snapshot_mismatch" in blockers


def test_enabled_self_check_failure_behavior_is_explicit() -> None:
    shadow_readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=None,
    )

    assert shadow_readiness.self_check_blockers == ("route_order_snapshot_unavailable",)
    assert shadow_readiness.adapter_should_mount is False
    assert shadow_readiness.startup_should_block is False
    assert shadow_readiness.operational_metadata["adapter_should_mount"] is False
    assert shadow_readiness.operational_metadata["self_check_blockers"] == (
        "route_order_snapshot_unavailable",
    )

    mounted = _mounted_dynamic_route_keys()
    enforce_readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=tuple(reversed(mounted)),
        production_enforce_ratified=True,
    )

    assert "route_order_snapshot_mismatch" in enforce_readiness.self_check_blockers
    assert enforce_readiness.adapter_should_mount is False
    assert enforce_readiness.startup_should_block is True


def test_readiness_blockers_cannot_be_ignored_by_adapter_kwargs_helper() -> None:
    blocked_readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=None,
    )

    with pytest.raises(ValueError, match="readiness does not permit adapter mount"):
        capability_policy_adapter_kwargs_from_mount_readiness(blocked_readiness)

    blocked_enforce = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=tuple(reversed(_mounted_dynamic_route_keys())),
        production_enforce_ratified=True,
    )
    with pytest.raises(ValueError, match="readiness does not permit adapter mount"):
        capability_policy_adapter_kwargs_from_mount_readiness(blocked_enforce)


def test_boot_self_check_rejects_invalid_enabled_posture_and_mode() -> None:
    with pytest.raises(ValueError, match="runtime posture"):
        run_capability_policy_adapter_boot_self_check(
            mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture="provider_state_posture",
            mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
        )

    with pytest.raises(ValueError, match="mount mode"):
        run_capability_policy_adapter_boot_self_check(
            mount_mode="enabled_by_build_channel",
            runtime_posture="canonical_production_web",
            mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
        )


def test_static_and_not_middleware_ready_records_block_consumption() -> None:
    static_record = lookup_static_mount_surface_classification(
        "GET",
        "/assets/{path:path}",
    )
    assert static_record is not None
    assert static_record.middleware_consumption_status == "not_middleware_ready"
    assert static_record.enforcement_scope == "classification_only"

    offenders = [
        key
        for key, record in CAPABILITY_ROUTE_REGISTRY.items()
        if record.middleware_consumption_status == "not_middleware_ready"
        and record.enforcement_scope != "classification_only"
    ]
    assert offenders == []


def test_enabled_self_check_reports_static_surface_blockers(monkeypatch) -> None:
    monkeypatch.setattr(
        capability_policy_asgi_module,
        "lookup_static_mount_surface_classification",
        lambda *_args, **_kwargs: None,
    )
    blockers = run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    assert "static_surface_record_missing" in blockers

    static_ready_record = type(
        "StaticReadyRecord",
        (),
        {"middleware_consumption_status": "future_pre_body_deny_only"},
    )()
    monkeypatch.setattr(
        capability_policy_asgi_module,
        "lookup_static_mount_surface_classification",
        lambda *_args, **_kwargs: static_ready_record,
    )
    blockers = run_capability_policy_adapter_boot_self_check(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    assert "static_surface_middleware_ready" in blockers


def test_shadow_telemetry_off_removes_sink_and_remains_pass_through() -> None:
    events: list[dict[str, Any]] = []
    plan = build_capability_policy_mount_plan(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="ios_external_beta_readonly",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=plan.mount_mode,
        runtime_posture=plan.runtime_posture,
        telemetry_mode=plan.telemetry_mode,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    adapter_kwargs = capability_policy_adapter_kwargs_from_mount_readiness(
        readiness,
        observability_sink=events.append,
    )
    stack = CapabilityPolicyAsgiAdapter(_downstream_app, **adapter_kwargs)
    receive, _receive_state = _receive_with_state()

    messages = _run(_call_asgi(stack, _scope(), receive))

    assert _status(messages) == 204
    assert events == []


def test_rollback_to_off_means_no_adapter_mount_and_no_telemetry() -> None:
    events: list[dict[str, Any]] = []
    off_plan = build_capability_policy_mount_plan(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ios_external_beta_readonly",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    assert off_plan.should_mount_adapter is False
    assert off_plan.requires_boot_self_check is False
    assert off_plan.telemetry_mode == CAPABILITY_POLICY_TELEMETRY_MODE_OFF

    off_stack = _build_future_plan_stack(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ios_external_beta_readonly",
        events=events,
    )
    receive, _receive_state = _receive_with_state()

    messages = _run(_call_asgi(off_stack, _scope(), receive))

    assert _status(messages) == 204
    assert events == []


def test_operational_metadata_is_safe_and_explicit() -> None:
    plan = build_capability_policy_mount_plan(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    metadata = capability_policy_mount_operational_metadata(
        plan,
        self_check_blockers=("route_order_snapshot_mismatch",),
        adapter_should_mount=False,
    )

    assert metadata == {
        "mode": CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        "posture": "canonical_production_web",
        "telemetry_mode": CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        "adapter_version": CAPABILITY_POLICY_ADAPTER_VERSION,
        "registry_version": metadata["registry_version"],
        "route_order_snapshot_hash": FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        "self_check_blockers": ("route_order_snapshot_mismatch",),
        "adapter_should_mount": False,
        "may_deny": False,
    }
    serialized = json.dumps(metadata, default=list)
    assert not set(metadata) & FORBIDDEN_EVENT_FIELDS
    assert "raw-token" not in serialized


def _assert_startup_metadata_is_safe(metadata) -> dict[str, Any]:
    payload = metadata.as_safe_dict()
    serialized = json.dumps(payload, default=list)

    assert set(payload) == REQUIRED_STARTUP_METADATA_FIELDS
    assert not set(payload) & FORBIDDEN_STARTUP_METADATA_FIELDS
    assert "startup_timestamp" not in payload
    assert "raw-token" not in serialized
    assert "request-headers" not in serialized.lower()
    for unsafe_phrase in (
        "policy active",
        "security enforcement enabled",
        "requests blocked",
        "authorization protected",
        "entitlement protected",
        "beta policy active",
        "shadow approved production safety",
        "business authority",
        "provider truth",
    ):
        assert unsafe_phrase not in serialized.lower()
    return payload


def test_startup_metadata_off_is_non_authoritative_no_adapter_state() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ignored_when_off",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        mounted_dynamic_route_keys=None,
    )

    metadata = capability_policy_startup_metadata_from_mount_readiness(readiness)
    payload = _assert_startup_metadata_is_safe(metadata)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF
    assert payload["blockers"] == ()
    assert payload["runtime_posture"] == CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK
    assert payload["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True


def test_startup_metadata_shadow_blocked_is_explicit_no_mount_state() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        mounted_dynamic_route_keys=None,
    )

    metadata = capability_policy_startup_metadata_from_mount_readiness(readiness)
    payload = _assert_startup_metadata_is_safe(metadata)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
    assert payload["blockers"] == ("route_order_snapshot_unavailable",)
    assert payload["adapter_version"] == CAPABILITY_POLICY_ADAPTER_VERSION
    assert payload["route_order_snapshot_hash"] == FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
    assert payload["runtime_posture"] == "canonical_production_web"
    assert payload["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True


def test_startup_metadata_shadow_clean_premount_distinguishes_mount_intent() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )

    metadata = capability_policy_startup_metadata_from_mount_readiness(
        readiness,
        adapter_mounted=False,
    )
    payload = _assert_startup_metadata_is_safe(metadata)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is False
    assert payload["adapter_should_mount"] is not payload["adapter_mounted"]
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    assert "shadow_mounted" not in json.dumps(payload, default=list)


def test_startup_metadata_shadow_mounted_direct_construction_is_safe() -> None:
    metadata = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    )
    payload = _assert_startup_metadata_is_safe(metadata)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is True
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True


def test_startup_metadata_invalid_shadow_mounted_combinations_normalize_safely() -> None:
    unmounted = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        adapter_should_mount=True,
        adapter_mounted=False,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert (
        unmounted["effective_mode"]
        == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert unmounted["adapter_should_mount"] is True
    assert unmounted["adapter_mounted"] is False

    blocked = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=("route_order_snapshot_mismatch",),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert blocked["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert blocked["adapter_should_mount"] is False
    assert blocked["adapter_mounted"] is False
    assert blocked["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
    assert blocked["blockers"] == ("route_order_snapshot_mismatch",)

    off = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=("route_order_snapshot_mismatch",),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert off["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert off["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert off["adapter_should_mount"] is False
    assert off["adapter_mounted"] is False
    assert off["blockers"] == ()
    assert off["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert off["may_deny"] is False

    legacy_shadow_alias = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert (
        legacy_shadow_alias["effective_mode"]
        == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert legacy_shadow_alias["adapter_should_mount"] is True
    assert legacy_shadow_alias["adapter_mounted"] is False


def test_startup_metadata_mark_mounted_returns_fresh_non_authoritative_metadata() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    pre_mount = capability_policy_startup_metadata_from_mount_readiness(readiness)

    mounted = capability_policy_startup_metadata_mark_mounted(pre_mount)
    mounted_from_readiness = capability_policy_startup_metadata_mark_mounted(readiness)
    pre_mount_payload = pre_mount.as_safe_dict()
    mounted_payload = _assert_startup_metadata_is_safe(mounted)
    mounted_from_readiness_payload = _assert_startup_metadata_is_safe(
        mounted_from_readiness
    )

    assert mounted is not pre_mount
    assert pre_mount_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert pre_mount_payload["adapter_mounted"] is False
    assert mounted_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
    )
    assert mounted_payload["adapter_should_mount"] is True
    assert mounted_payload["adapter_mounted"] is True
    assert mounted_payload["blockers"] == ()
    assert mounted_payload["no_mount_reason"] == (
        CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    )
    assert mounted_payload["may_deny"] is False
    assert mounted_payload["non_authoritative"] is True
    assert mounted_payload["no_runtime_effect"] is True
    assert mounted_from_readiness_payload == mounted_payload


def test_startup_metadata_mark_mounted_invalid_source_returns_no_mount_metadata() -> None:
    blocked_metadata = build_capability_policy_startup_metadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        adapter_should_mount=False,
        adapter_mounted=False,
        blockers=("route_order_snapshot_mismatch",),
    )

    mounted = capability_policy_startup_metadata_mark_mounted(blocked_metadata)
    payload = _assert_startup_metadata_is_safe(mounted)

    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == (
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED
    )
    assert payload["blockers"] == (
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    )


def test_startup_metadata_mark_mounted_helper_is_model_only() -> None:
    source = Path("backend/app/capability_policy_asgi.py").read_text(encoding="utf-8")
    helper_start = source.index("def capability_policy_startup_metadata_mark_mounted")
    helper_end = source.index(
        "\n\ndef capability_policy_adapter_kwargs_from_mount_readiness",
        helper_start,
    )
    helper_source = source[helper_start:helper_end]

    assert "app.state" not in helper_source
    assert "add_middleware" not in helper_source
    assert "logger." not in helper_source
    assert "observability_sink" not in helper_source
    assert "generate_latest" not in helper_source
    assert "request.headers" not in helper_source
    assert "request.cookies" not in helper_source
    assert "request.body" not in helper_source


def test_startup_metadata_no_mount_reason_vocabulary_is_non_business() -> None:
    for reason in (
        CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    ):
        metadata = build_capability_policy_startup_metadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture="canonical_production_web",
            telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
            adapter_should_mount=False,
            adapter_mounted=False,
            blockers=(reason,),
            no_mount_reason=reason,
        )
        payload = _assert_startup_metadata_is_safe(metadata)

        assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
        assert payload["no_mount_reason"] == reason
        assert payload["blockers"] == (reason,)
        assert payload["adapter_mounted"] is False


def test_startup_metadata_redacts_unsafe_blocker_values() -> None:
    unsafe_values = (
        "token=raw-token-123",
        "/api/media/hls/media-123/segment/raw-token/segment-001.ts",
        "learner@example.com",
        "provider JWS payload secret abc",
        "RuntimeError: failed with checkout_secret=secret-token",
    )

    metadata = build_capability_policy_startup_metadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        adapter_should_mount=False,
        adapter_mounted=False,
        blockers=unsafe_values,
    )
    payload = _assert_startup_metadata_is_safe(metadata)
    serialized = json.dumps(payload, default=list)

    assert payload["blockers"] == (CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED,)
    assert CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED in serialized
    for unsafe_value in unsafe_values:
        assert unsafe_value not in serialized
    for unsafe_fragment in (
        "raw-token-123",
        "media-123",
        "segment-001.ts",
        "learner@example.com",
        "provider JWS payload secret",
        "checkout_secret=secret-token",
    ):
        assert unsafe_fragment not in serialized


def test_startup_metadata_sanitizes_runtime_posture_values() -> None:
    off_metadata = build_capability_policy_startup_metadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        runtime_posture="ignored_when_off /api/private raw-token learner@example.com",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    off_payload = _assert_startup_metadata_is_safe(off_metadata)
    assert off_payload["runtime_posture"] == CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK
    assert "ignored_when_off" not in json.dumps(off_payload, default=list)

    shadow_metadata = build_capability_policy_startup_metadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="provider_state_posture token=raw-token",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        adapter_should_mount=False,
        adapter_mounted=False,
        blockers=("route_order_snapshot_unavailable",),
    )
    shadow_payload = _assert_startup_metadata_is_safe(shadow_metadata)
    assert shadow_payload["runtime_posture"] == CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK
    assert "provider_state_posture" not in json.dumps(shadow_payload, default=list)

    for approved_posture in (
        "canonical_production_web",
        "ios_external_beta_readonly",
        CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK,
    ):
        metadata = build_capability_policy_startup_metadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture=approved_posture,
            telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
            adapter_should_mount=False,
            adapter_mounted=False,
            blockers=("route_order_snapshot_unavailable",),
        )
        assert metadata.as_safe_dict()["runtime_posture"] == approved_posture


def test_startup_metadata_direct_construction_sanitizes_authority_like_values() -> None:
    metadata = CapabilityPolicyStartupMetadata(
        requested_mode="secret-token-mode",
        effective_mode="policy active",
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason="provider secret /api/private",
        blockers=(
            "route_order_snapshot_mismatch",
            "RuntimeError: token raw-token /api/private learner@example.com",
        ),
        adapter_version="capability_policy_asgi.v1",
        registry_version="phase3-capability-route-registry-candidate",
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="/unsafe/provider/token",
        telemetry_mode="sync_full_payload",
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    )
    payload = _assert_startup_metadata_is_safe(metadata)
    serialized = json.dumps(payload, default=list)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF
    assert payload["blockers"] == ()
    assert payload["runtime_posture"] == CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK
    assert payload["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    for unsafe_fragment in (
        "secret-token-mode",
        "policy active",
        "provider secret",
        "route_order_snapshot_mismatch",
        "raw-token",
        "/api/private",
        "learner@example.com",
        "sync_full_payload",
    ):
        assert unsafe_fragment not in serialized

    blocked_direct = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=("RuntimeError: token raw-token",),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version="phase3-capability-route-registry-candidate",
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert blocked_direct["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert blocked_direct["adapter_should_mount"] is False
    assert blocked_direct["adapter_mounted"] is False
    assert blocked_direct["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
    assert blocked_direct["blockers"] == (CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED,)

    premount_direct = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version="phase3-capability-route-registry-candidate",
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    ).as_safe_dict()
    assert (
        premount_direct["effective_mode"]
        == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert premount_direct["adapter_should_mount"] is True
    assert premount_direct["adapter_mounted"] is False
    assert premount_direct["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert premount_direct["may_deny"] is False
    assert premount_direct["non_authoritative"] is True
    assert premount_direct["no_runtime_effect"] is True
    assert "shadow_mounted" not in json.dumps(premount_direct, default=list)


def test_startup_metadata_off_direct_construction_clears_all_blockers() -> None:
    blockers = (
        "route_order_snapshot_mismatch",
        "RuntimeError: token raw-token /api/private",
    )
    metadata = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
        effective_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=blockers,
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version="phase3-capability-route-registry-candidate",
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    )
    payload = _assert_startup_metadata_is_safe(metadata)
    serialized = json.dumps(payload, default=list)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF
    assert payload["blockers"] == ()
    assert payload["telemetry_mode"] == CAPABILITY_POLICY_TELEMETRY_MODE_OFF
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    for blocker in blockers:
        assert blocker not in serialized
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized


def test_startup_metadata_direct_construction_sanitizes_metadata_tokens() -> None:
    unsafe_cases = (
        ("user_id_123", "database_id_abc", "entitlement_truth"),
        ("beta_truth", "auth_truth", "provider_payload_jws_secret"),
        (
            "CapabilityPolicyASGI.V1",
            "phase3 capability route registry candidate",
            "ABCDEF",
        ),
        ("capability/policy/asgi.v1", "regïstry_version", "hash\x00value"),
    )

    for adapter_version, registry_version, route_order_snapshot_hash in unsafe_cases:
        metadata = CapabilityPolicyStartupMetadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
            adapter_should_mount=False,
            adapter_mounted=False,
            no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
            blockers=("route_order_snapshot_unavailable",),
            adapter_version=adapter_version,
            registry_version=registry_version,
            route_order_snapshot_hash=route_order_snapshot_hash,
            runtime_posture="canonical_production_web",
            telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
            may_deny=True,
            non_authoritative=False,
            no_runtime_effect=False,
        )
        payload = _assert_startup_metadata_is_safe(metadata)
        serialized = json.dumps(payload, default=list)

        assert payload["adapter_version"] == CAPABILITY_POLICY_ADAPTER_VERSION
        assert payload["registry_version"] == REGISTRY_VERSION
        assert payload["route_order_snapshot_hash"] == FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
        for unsafe_value in (
            adapter_version,
            registry_version,
            route_order_snapshot_hash,
        ):
            assert unsafe_value not in payload.values()
            assert unsafe_value not in serialized
        for unsafe_fragment in (
            "user_id",
            "database_id",
            "entitlement_truth",
            "beta_truth",
            "auth_truth",
            "provider_payload_jws_secret",
            "CapabilityPolicyASGI",
            "phase3 capability",
            "capability/policy",
            "regïstry",
            "hash\\u0000value",
        ):
            assert unsafe_fragment not in serialized

    legitimate = CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
        adapter_should_mount=False,
        adapter_mounted=False,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
        blockers=("route_order_snapshot_unavailable",),
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=REGISTRY_VERSION,
        route_order_snapshot_hash=FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=True,
        non_authoritative=False,
        no_runtime_effect=False,
    )
    legitimate_payload = _assert_startup_metadata_is_safe(legitimate)

    assert legitimate_payload["adapter_version"] == CAPABILITY_POLICY_ADAPTER_VERSION
    assert legitimate_payload["registry_version"] == REGISTRY_VERSION
    assert legitimate_payload["route_order_snapshot_hash"] == FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH


def test_startup_metadata_is_frozen_and_safe_dict_is_a_copy() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
    )
    metadata = capability_policy_startup_metadata_from_mount_readiness(readiness)

    with pytest.raises(FrozenInstanceError):
        metadata.adapter_mounted = True  # type: ignore[misc]

    payload = metadata.as_safe_dict()
    payload["adapter_mounted"] = True

    assert metadata.adapter_mounted is False
    assert metadata.as_safe_dict()["adapter_mounted"] is False


def test_startup_metadata_does_not_ratify_enforce() -> None:
    readiness = evaluate_capability_policy_mount_readiness(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        mounted_dynamic_route_keys=_mounted_dynamic_route_keys(),
        production_enforce_ratified=True,
    )

    with pytest.raises(ValueError, match="enforce startup metadata is not ratified"):
        capability_policy_startup_metadata_from_mount_readiness(readiness)


def test_operational_metadata_snapshot_hash_changes_with_route_order() -> None:
    changed_hash = capability_policy_route_order_snapshot_hash(
        tuple(reversed(_mounted_dynamic_route_keys()))
    )

    assert changed_hash != FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH


def test_build_channel_and_reviewer_headers_do_not_select_mode_or_posture() -> None:
    events: list[dict[str, Any]] = []
    stack = _build_future_plan_stack(
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        runtime_posture="canonical_production_web",
        events=events,
    )

    messages = _run(
        _call_asgi(
            stack,
            _scope(
                headers=(
                    (b"x-aveli-build-channel", b"testflight_beta"),
                    (b"x-aveli-reviewer-mode", b"true"),
                    (b"x-capability-policy-telemetry-mode", b"off"),
                )
            ),
            _receive_with_state()[0],
        )
    )

    assert _status(messages) == 204
    assert events[0]["runtime_posture"] == "canonical_production_web"
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["policy_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    assert events[0]["may_deny"] is False
    assert events


def test_mount_plan_does_not_import_beta_runtime_modules() -> None:
    source_text = Path("backend/app/capability_policy_asgi.py").read_text().lower()

    assert "beta_policy" not in source_text
    assert "beta_route_registry" not in source_text
    assert "beta_route_dependencies" not in source_text
    assert "x-aveli-build-channel" not in source_text


def test_latency_and_concurrency_smoke_remain_required_before_real_mount() -> None:
    assert {
        "latency_smoke",
        "concurrency_smoke",
        "route_order_snapshot_self_check",
        "shadow_mode_no_denial",
        "rollback_flag_off",
    } <= REQUIRED_PRE_PRODUCTION_MOUNT_CHECKS
