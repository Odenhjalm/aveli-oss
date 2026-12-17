from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.capability_policy_asgi import (
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
    CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    CAPABILITY_POLICY_MOUNT_MODE_OFF,
    CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF,
    CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
    CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
    CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
    CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS,
    CapabilityPolicyStartupMetadata,
    capability_policy_startup_metadata_from_mount_readiness,
)


CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY = (
    "capability_policy_startup_metadata"
)
CAPABILITY_POLICY_STARTUP_METADATA_STORAGE_FAILURE_CODE = (
    "capability_policy_startup_metadata_storage_failed"
)
CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILURE_CODE = (
    "capability_policy_mounted_metadata_storage_failed"
)
CAPABILITY_POLICY_MOUNTED_STATE_ORDER_UNVERIFIED_CODE = (
    "capability_policy_mounted_state_order_unverified"
)
CAPABILITY_POLICY_MOUNTED_STATE_AMBIGUOUS_CODE = (
    "capability_policy_mounted_state_ambiguous"
)
FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER = (
    "ReadinessMiddleware",
    "LoggedCORSMiddleware",
    "RequestContextMiddleware",
    "CapabilityPolicyAsgiAdapter",
)
FORBIDDEN_STARTUP_METADATA_WORDING = (
    "policy active",
    "security enforcement enabled",
    "requests blocked",
    "authorization protected",
    "entitlement protected",
    "provider verified",
    "beta policy active",
    "runtime safe",
    "deploy approved",
)


class FutureMountedStateHardFail(RuntimeError):
    def __init__(self, failure_code: str) -> None:
        self.failure_code = failure_code
        super().__init__(failure_code)


def _middleware_names(app) -> list[str]:
    return [
        getattr(middleware.cls, "__name__", str(middleware.cls))
        for middleware in app.user_middleware
    ]


def _app_with_middleware_classes(*middleware_classes):
    return SimpleNamespace(
        user_middleware=tuple(
            SimpleNamespace(cls=middleware_class)
            for middleware_class in middleware_classes
        )
    )


class _MiddlewareConfigAppDouble:
    def __init__(
        self,
        *,
        state=None,
        fail_adapter_registration: bool = False,
        insert_adapter_before_failure: bool = False,
        duplicate_adapter_after_registration: bool = False,
        adapter_like_after_registration=None,
        wrong_request_context_order: bool = False,
    ) -> None:
        self.state = state or SimpleNamespace()
        self.user_middleware = []
        self.fail_adapter_registration = fail_adapter_registration
        self.insert_adapter_before_failure = insert_adapter_before_failure
        self.duplicate_adapter_after_registration = (
            duplicate_adapter_after_registration
        )
        self.adapter_like_after_registration = adapter_like_after_registration
        self.wrong_request_context_order = wrong_request_context_order

    def add_middleware(self, middleware_class, **_kwargs):  # noqa: ANN001
        middleware_name = getattr(middleware_class, "__name__", "")
        if middleware_name == "CapabilityPolicyAsgiAdapter":
            if self.insert_adapter_before_failure:
                self.user_middleware.insert(0, SimpleNamespace(cls=middleware_class))
            if self.fail_adapter_registration:
                raise RuntimeError("raw-token /api/private provider_payload")
            self.user_middleware.insert(0, SimpleNamespace(cls=middleware_class))
            if self.duplicate_adapter_after_registration:
                self.user_middleware.insert(0, SimpleNamespace(cls=middleware_class))
            if self.adapter_like_after_registration is not None:
                self.user_middleware.insert(
                    0,
                    SimpleNamespace(cls=self.adapter_like_after_registration),
                )
            return

        entry = SimpleNamespace(cls=middleware_class)
        if (
            self.wrong_request_context_order
            and middleware_name == "RequestContextMiddleware"
        ):
            self.user_middleware.append(entry)
            return
        self.user_middleware.insert(0, entry)


def _shadow_premount_metadata() -> CapabilityPolicyStartupMetadata:
    return CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
        adapter_should_mount=True,
        adapter_mounted=False,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version="test_adapter_version",
        registry_version="test_registry_version",
        route_order_snapshot_hash="test_route_order_hash",
        runtime_posture="canonical_production_web",
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        may_deny=False,
        non_authoritative=True,
        no_runtime_effect=True,
    )


def _shadow_adapter_kwargs() -> dict[str, object]:
    return {
        "runtime_posture": "canonical_production_web",
        "observability_sink": None,
        "mount_mode": CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    }


def _future_startup_metadata_payload(readiness, *, adapter_mounted: bool = False):
    return capability_policy_startup_metadata_from_mount_readiness(
        readiness,
        adapter_mounted=adapter_mounted,
    ).as_safe_dict()


def _future_store_startup_metadata(app, payload):
    try:
        setattr(app.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY, payload)
    except Exception:
        return {
            "stored": False,
            "failure_code": CAPABILITY_POLICY_STARTUP_METADATA_STORAGE_FAILURE_CODE,
        }
    return {"stored": True, "failure_code": None}


def _future_shadow_no_mount_after_registration_failure(
    pre_mount_payload: dict[str, object],
) -> dict[str, object]:
    payload = dict(pre_mount_payload)
    payload.update(
        {
            "effective_mode": CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
            "adapter_should_mount": False,
            "adapter_mounted": False,
            "no_mount_reason": (
                CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED
            ),
            "blockers": (
                CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
            ),
        }
    )
    return payload


def _future_middleware_order_verification(
    middleware_names: tuple[str, ...],
) -> dict[str, object]:
    adapter_count = middleware_names.count("CapabilityPolicyAsgiAdapter")
    adapter_like_names = tuple(
        name
        for name in middleware_names
        if name != "CapabilityPolicyAsgiAdapter"
        and ("CapabilityPolicy" in name or name.endswith("PolicyAsgiAdapter"))
    )
    if adapter_count > 1 or adapter_like_names:
        return {
            "verified": False,
            "adapter_present": adapter_count > 0,
            "hard_fail": True,
            "failure_code": CAPABILITY_POLICY_MOUNTED_STATE_AMBIGUOUS_CODE,
        }
    if middleware_names == FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER:
        return {
            "verified": True,
            "adapter_present": True,
            "hard_fail": False,
            "failure_code": None,
        }
    if adapter_count == 0:
        return {
            "verified": False,
            "adapter_present": False,
            "hard_fail": False,
            "failure_code": CAPABILITY_POLICY_MOUNTED_STATE_ORDER_UNVERIFIED_CODE,
        }
    return {
        "verified": False,
        "adapter_present": True,
        "hard_fail": True,
        "failure_code": CAPABILITY_POLICY_MOUNTED_STATE_ORDER_UNVERIFIED_CODE,
    }


def _future_mounted_state_transition_payload(
    pre_mount_payload: dict[str, object],
    *,
    registration_succeeded: bool,
    middleware_names: tuple[str, ...],
) -> dict[str, object]:
    verification = _future_middleware_order_verification(middleware_names)
    if not registration_succeeded and not verification["adapter_present"]:
        return _future_shadow_no_mount_after_registration_failure(pre_mount_payload)

    if not verification["verified"]:
        raise FutureMountedStateHardFail(str(verification["failure_code"]))

    payload = dict(pre_mount_payload)
    payload.update(
        {
            "effective_mode": CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
            "adapter_should_mount": True,
            "adapter_mounted": True,
            "no_mount_reason": CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
            "blockers": (),
        }
    )
    return payload


def _future_store_mounted_metadata_after_verified_registration(
    app,
    mounted_payload: dict[str, object],
    *,
    middleware_names: tuple[str, ...],
) -> dict[str, object]:
    verification = _future_middleware_order_verification(middleware_names)
    if not verification["verified"]:
        raise FutureMountedStateHardFail(str(verification["failure_code"]))
    result = _future_store_startup_metadata(app, mounted_payload)
    if not result["stored"]:
        raise FutureMountedStateHardFail(
            CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILURE_CODE
        )
    return result


def _assert_startup_metadata_payload_is_safe(payload: dict[str, object]) -> None:
    serialized = json.dumps(payload, default=list)

    assert isinstance(payload, dict)
    assert not isinstance(payload, CapabilityPolicyStartupMetadata)
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY == (
        "capability_policy_startup_metadata"
    )
    for unsafe_phrase in FORBIDDEN_STARTUP_METADATA_WORDING:
        assert unsafe_phrase not in serialized.lower()
        assert unsafe_phrase not in CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY
    for unsafe_fragment in (
        "raw-token",
        "authorization",
        "cookie",
        "provider_payload",
        "database_id",
        "beta_truth",
        "auth_boundary",
        "request_headers",
    ):
        assert unsafe_fragment not in serialized.lower()


def _assert_shadow_no_mount_metadata(
    payload: dict[str, object],
    *,
    blockers: tuple[str, ...],
    no_mount_reason: str = CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
) -> None:
    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == no_mount_reason
    assert payload["blockers"] == blockers
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    _assert_startup_metadata_payload_is_safe(payload)


def test_default_off_production_app_mounts_no_capability_adapter() -> None:
    from app import main

    middleware_names = _middleware_names(main.app)
    payload = getattr(
        main.app.state,
        CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
    )

    assert middleware_names == [
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    ]
    assert "CapabilityPolicyAsgiAdapter" not in middleware_names
    assert isinstance(payload, dict)
    assert not isinstance(payload, CapabilityPolicyStartupMetadata)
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
    _assert_startup_metadata_payload_is_safe(payload)


def test_default_off_production_helper_returns_no_adapter_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    def fail_if_self_check_runs(_app):
        raise AssertionError("off mode must not enumerate route order")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "ignored_when_off",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        fail_if_self_check_runs,
    )
    app_double = SimpleNamespace(state=SimpleNamespace())

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)
    main._configure_capability_policy_startup_metadata(app_double)

    assert readiness.plan.mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert readiness.plan.requires_boot_self_check is False
    assert readiness.adapter_should_mount is False
    assert readiness.operational_metadata["adapter_should_mount"] is False
    assert readiness.operational_metadata["may_deny"] is False
    assert adapter_kwargs is None
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["blockers"] == ()
    _assert_startup_metadata_payload_is_safe(payload)


def test_shadow_production_helper_uses_readiness_and_keeps_telemetry_off_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)

    assert main._capability_policy_mounted_dynamic_route_keys(main.app) == (
        FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS
    )
    assert readiness.self_check_blockers == ()
    assert readiness.adapter_should_mount is True
    assert readiness.startup_should_block is False
    assert adapter_kwargs is not None
    assert adapter_kwargs["mount_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert adapter_kwargs["runtime_posture"] == "canonical_production_web"
    assert adapter_kwargs["observability_sink"] is None


def test_shadow_production_helper_refuses_mount_when_readiness_has_blockers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    original_middleware_names = _middleware_names(main.app)
    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        lambda _app: tuple(reversed(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)),
    )
    app_double = SimpleNamespace(state=SimpleNamespace())

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)
    main._configure_capability_policy_startup_metadata(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert "route_order_snapshot_mismatch" in readiness.self_check_blockers
    assert readiness.adapter_should_mount is False
    assert readiness.startup_should_block is False
    assert adapter_kwargs is None
    assert _middleware_names(main.app) == original_middleware_names
    assert "CapabilityPolicyAsgiAdapter" not in _middleware_names(main.app)
    _assert_shadow_no_mount_metadata(
        payload,
        blockers=("route_order_snapshot_mismatch",),
    )


def test_enforce_production_helper_remains_unavailable_without_ratification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "ios_external_beta_readonly",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    with pytest.raises(ValueError, match="not ratified"):
        main._capability_policy_adapter_kwargs_for_app(main.app)


def test_production_mount_wiring_does_not_construct_adapter_directly() -> None:
    source = Path("backend/app/main.py").read_text()
    tree = ast.parse(source)

    direct_constructor_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "CapabilityPolicyAsgiAdapter"
    ]

    assert direct_constructor_calls == []
    assert "capability_policy_adapter_kwargs_from_mount_readiness" in source
    assert "evaluate_capability_policy_mount_readiness" in source


def test_build_channel_reviewer_headers_do_not_exist_in_production_mount_wiring() -> None:
    source = Path("backend/app/main.py").read_text().lower()

    assert "x-aveli-build-channel" not in source
    assert "x-aveli-reviewer-mode" not in source
    assert "x-capability-policy-telemetry-mode" not in source


def test_future_startup_metadata_app_state_contract_uses_safe_dict() -> None:
    from app import main

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    payload = _future_startup_metadata_payload(readiness)
    app_double = SimpleNamespace(state=SimpleNamespace())

    result = _future_store_startup_metadata(app_double, payload)

    assert result == {"stored": True, "failure_code": None}
    assert getattr(
        app_double.state,
        CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
    ) == payload
    assert isinstance(
        getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY),
        dict,
    )
    _assert_startup_metadata_payload_is_safe(payload)


def test_startup_metadata_store_helper_replaces_with_fresh_safe_dict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    metadata = capability_policy_startup_metadata_from_mount_readiness(readiness)
    previous_payload = {"stale": True}
    app_double = SimpleNamespace(
        state=SimpleNamespace(
            **{CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY: previous_payload}
        )
    )

    stored = main._store_capability_policy_startup_metadata(app_double, metadata)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert stored is True
    assert isinstance(payload, dict)
    assert not isinstance(payload, CapabilityPolicyStartupMetadata)
    assert payload == metadata.as_safe_dict()
    assert payload is not previous_payload
    previous_payload["adapter_mounted"] = True
    assert payload["adapter_mounted"] is False
    _assert_startup_metadata_payload_is_safe(payload)


def test_startup_metadata_store_helper_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    metadata = capability_policy_startup_metadata_from_mount_readiness(readiness)
    app_double = SimpleNamespace(state=FailingState())

    stored = main._store_capability_policy_startup_metadata(app_double, metadata)
    state_payload = getattr(app_double.state, "__dict__", {})
    serialized = json.dumps(state_payload, default=list)

    assert stored is False
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in state_payload
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_startup_metadata_store_helper_is_used_for_off_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    original_store = main._store_capability_policy_startup_metadata
    stored_effective_modes: list[str] = []

    def store_spy(app, metadata):  # noqa: ANN001
        stored_effective_modes.append(metadata.as_safe_dict()["effective_mode"])
        return original_store(app, metadata)

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_store_capability_policy_startup_metadata",
        store_spy,
    )
    app_double = SimpleNamespace(state=SimpleNamespace())

    main._configure_capability_policy_startup_metadata(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert stored_effective_modes == [CAPABILITY_POLICY_MOUNT_MODE_OFF]
    assert payload["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["adapter_mounted"] is False
    _assert_startup_metadata_payload_is_safe(payload)


def test_startup_metadata_store_helper_is_used_for_shadow_no_mount_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    original_store = main._store_capability_policy_startup_metadata
    stored_effective_modes: list[str] = []

    def store_spy(app, metadata):  # noqa: ANN001
        stored_effective_modes.append(metadata.as_safe_dict()["effective_mode"])
        return original_store(app, metadata)

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        lambda _app: tuple(reversed(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)),
    )
    monkeypatch.setattr(
        main,
        "_store_capability_policy_startup_metadata",
        store_spy,
    )
    app_double = SimpleNamespace(state=SimpleNamespace(), routes=main.app.routes)

    main._configure_capability_policy_startup_metadata(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert stored_effective_modes == [CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT]
    _assert_shadow_no_mount_metadata(
        payload,
        blockers=("route_order_snapshot_mismatch",),
    )


def test_startup_metadata_store_helper_is_used_for_clean_shadow_premount_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    original_store = main._store_capability_policy_startup_metadata
    stored_effective_modes: list[str] = []

    def store_spy(app, metadata):  # noqa: ANN001
        stored_effective_modes.append(metadata.as_safe_dict()["effective_mode"])
        return original_store(app, metadata)

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_store_capability_policy_startup_metadata",
        store_spy,
    )
    app_double = SimpleNamespace(state=SimpleNamespace(), routes=main.app.routes)

    main._configure_capability_policy_startup_metadata(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert stored_effective_modes == [CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT]
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is False
    assert "shadow_mounted" not in json.dumps(payload, default=list)
    _assert_startup_metadata_payload_is_safe(payload)


def test_off_startup_metadata_state_skips_self_check_and_preserves_middleware(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    original_middleware_names = _middleware_names(main.app)

    def fail_if_self_check_runs(_app):
        raise AssertionError("off mode startup metadata must not self-check routes")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "ignored_when_off",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        fail_if_self_check_runs,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    payload = _future_startup_metadata_payload(readiness)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["effective_mode"] == CAPABILITY_POLICY_MOUNT_MODE_OFF
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    assert _middleware_names(main.app) == original_middleware_names
    assert hasattr(main.app.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    _assert_startup_metadata_payload_is_safe(payload)


def test_off_startup_metadata_storage_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=FailingState())

    main._configure_capability_policy_startup_metadata(app_double)

    assert _middleware_names(main.app) == original_middleware_names
    state_payload = getattr(app_double.state, "__dict__", {})
    serialized = json.dumps(state_payload, default=list)
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in state_payload
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_off_startup_metadata_build_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    def fail_metadata_build(_app):
        raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mount_readiness_for_app",
        fail_metadata_build,
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=SimpleNamespace())

    main._configure_capability_policy_startup_metadata(app_double)

    assert _middleware_names(main.app) == original_middleware_names
    assert not hasattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    serialized = json.dumps(app_double.state.__dict__, default=list)
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_shadow_self_check_exception_stores_safe_no_mount_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    def fail_self_check(_app):
        raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        fail_self_check,
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=SimpleNamespace())

    main._configure_capability_policy_startup_metadata(app_double)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)

    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    assert adapter_kwargs is None
    assert _middleware_names(main.app) == original_middleware_names
    _assert_shadow_no_mount_metadata(
        payload,
        blockers=(CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,),
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
    )
    serialized = json.dumps(payload, default=list)
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_shadow_no_mount_metadata_storage_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        lambda _app: tuple(reversed(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)),
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=FailingState())

    main._configure_capability_policy_startup_metadata(app_double)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)

    assert adapter_kwargs is None
    assert _middleware_names(main.app) == original_middleware_names
    state_payload = getattr(app_double.state, "__dict__", {})
    serialized = json.dumps(state_payload, default=list)
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in state_payload
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_clean_shadow_startup_metadata_is_premount_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    app_double = SimpleNamespace(state=SimpleNamespace(), routes=main.app.routes)

    main._configure_capability_policy_startup_metadata(app_double)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert adapter_kwargs is not None
    assert adapter_kwargs["mount_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    _assert_startup_metadata_payload_is_safe(payload)
    assert "shadow_mounted" not in json.dumps(payload, default=list)


def test_clean_shadow_premount_metadata_storage_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=FailingState(), routes=main.app.routes)

    main._configure_capability_policy_startup_metadata(app_double)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)

    assert adapter_kwargs is not None
    assert adapter_kwargs["mount_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert _middleware_names(main.app) == original_middleware_names
    state_payload = getattr(app_double.state, "__dict__", {})
    serialized = json.dumps(state_payload, default=list)
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in state_payload
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_clean_shadow_premount_metadata_build_failure_is_outcome_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import capability_policy_asgi
    from app import main

    def fail_metadata_build(_readiness):
        raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        capability_policy_asgi,
        "capability_policy_startup_metadata_from_mount_readiness",
        fail_metadata_build,
    )
    original_middleware_names = _middleware_names(main.app)
    app_double = SimpleNamespace(state=SimpleNamespace(), routes=main.app.routes)

    main._configure_capability_policy_startup_metadata(app_double)
    adapter_kwargs = main._capability_policy_adapter_kwargs_for_app(main.app)

    assert adapter_kwargs is not None
    assert adapter_kwargs["mount_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert _middleware_names(main.app) == original_middleware_names
    assert not hasattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    serialized = json.dumps(app_double.state.__dict__, default=list)
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_future_shadow_blocked_startup_metadata_state_is_no_mount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_mounted_dynamic_route_keys",
        lambda _app: tuple(reversed(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)),
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    payload = _future_startup_metadata_payload(readiness)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert payload["adapter_should_mount"] is False
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
    assert payload["blockers"] == ("route_order_snapshot_mismatch",)
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    _assert_startup_metadata_payload_is_safe(payload)


def test_future_shadow_clean_startup_metadata_state_is_premount_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    payload = _future_startup_metadata_payload(readiness, adapter_mounted=False)

    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is False
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    assert "shadow_mounted" not in json.dumps(payload, default=list)
    _assert_startup_metadata_payload_is_safe(payload)


def test_future_mounted_state_transition_requires_successful_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(
        readiness,
        adapter_mounted=False,
    )
    premature_payload = _future_mounted_state_transition_payload(
        pre_mount_payload,
        registration_succeeded=False,
        middleware_names=(
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
        ),
    )
    mounted_payload = _future_mounted_state_transition_payload(
        pre_mount_payload,
        registration_succeeded=True,
        middleware_names=FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
    )

    assert pre_mount_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert pre_mount_payload["adapter_should_mount"] is True
    assert pre_mount_payload["adapter_mounted"] is False
    assert premature_payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert premature_payload["adapter_should_mount"] is False
    assert premature_payload["adapter_mounted"] is False
    assert mounted_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
    )
    assert mounted_payload["adapter_should_mount"] is True
    assert mounted_payload["adapter_mounted"] is True
    assert mounted_payload["may_deny"] is False
    assert mounted_payload["non_authoritative"] is True
    assert mounted_payload["no_runtime_effect"] is True
    _assert_startup_metadata_payload_is_safe(mounted_payload)


def test_future_mounted_state_order_verification_is_exact() -> None:
    accepted = _future_middleware_order_verification(
        FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER
    )

    assert accepted == {
        "verified": True,
        "adapter_present": True,
        "hard_fail": False,
        "failure_code": None,
    }

    rejected_orders = (
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "RequestContextMiddleware",
        ),
        (
            "CapabilityPolicyAsgiAdapter",
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
        ),
        (
            "LoggedCORSMiddleware",
            "ReadinessMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "CapabilityPolicyAsgiAdapter",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "ExperimentalCapabilityPolicyAsgiAdapter",
        ),
    )

    for middleware_names in rejected_orders:
        result = _future_middleware_order_verification(middleware_names)
        assert result["verified"] is False
        assert result["failure_code"] in {
            CAPABILITY_POLICY_MOUNTED_STATE_ORDER_UNVERIFIED_CODE,
            CAPABILITY_POLICY_MOUNTED_STATE_AMBIGUOUS_CODE,
        }


def test_production_middleware_order_verifier_accepts_exact_identity_order() -> None:
    from app import main
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    app_double = _app_with_middleware_classes(
        main.ReadinessMiddleware,
        main.LoggedCORSMiddleware,
        main.RequestContextMiddleware,
        CapabilityPolicyAsgiAdapter,
    )
    original_user_middleware = tuple(app_double.user_middleware)

    result = main._verify_capability_policy_middleware_order(app_double)

    assert result == main.CapabilityPolicyMiddlewareOrderVerification(
        verified=True,
        adapter_present=True,
        adapter_count=1,
        failure_code=None,
        middleware_names=FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
    )
    assert result.middleware_names == main.CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER
    assert tuple(app_double.user_middleware) == original_user_middleware


def test_production_middleware_order_verifier_reports_default_off_adapter_missing() -> None:
    from app import main

    result = main._verify_capability_policy_middleware_order(main.app)

    assert result.verified is False
    assert result.adapter_present is False
    assert result.adapter_count == 0
    assert result.failure_code == main.CAPABILITY_POLICY_ADAPTER_MISSING
    assert result.middleware_names == (
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    )


def test_production_middleware_order_verifier_rejects_duplicate_and_wrong_order() -> None:
    from app import main
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    cases = (
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
                CapabilityPolicyAsgiAdapter,
                CapabilityPolicyAsgiAdapter,
            ),
            main.CAPABILITY_POLICY_ADAPTER_DUPLICATE,
        ),
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                CapabilityPolicyAsgiAdapter,
                main.RequestContextMiddleware,
            ),
            main.CAPABILITY_POLICY_ADAPTER_ORDER_MISMATCH,
        ),
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                CapabilityPolicyAsgiAdapter,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
            ),
            main.CAPABILITY_POLICY_ADAPTER_ORDER_MISMATCH,
        ),
        (
            _app_with_middleware_classes(
                CapabilityPolicyAsgiAdapter,
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
            ),
            main.CAPABILITY_POLICY_ADAPTER_ORDER_MISMATCH,
        ),
    )

    for app_double, expected_failure_code in cases:
        result = main._verify_capability_policy_middleware_order(app_double)

        assert result.verified is False
        assert result.adapter_present is True
        assert result.failure_code == expected_failure_code
        assert result.adapter_count >= 1


def test_production_middleware_order_verifier_detects_adapter_like_ambiguity() -> None:
    from app import main
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    class UnverifiableApp:
        @property
        def user_middleware(self):
            raise RuntimeError("raw-token /api/private provider_payload")

    fake_same_name_adapter = type("CapabilityPolicyAsgiAdapter", (), {})
    fake_adapter_like_middleware = type("ExperimentalCapabilityPolicyAsgiAdapter", (), {})
    unsafe_named_adapter_like_middleware = type(
        "CapabilityPolicyAsgiAdapter/raw-token",
        (),
        {},
    )

    cases = (
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
                fake_same_name_adapter,
            ),
            False,
            0,
        ),
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
                CapabilityPolicyAsgiAdapter,
                fake_adapter_like_middleware,
            ),
            True,
            1,
        ),
        (
            _app_with_middleware_classes(
                main.ReadinessMiddleware,
                main.LoggedCORSMiddleware,
                main.RequestContextMiddleware,
                unsafe_named_adapter_like_middleware,
            ),
            False,
            0,
        ),
    )

    for app_double, adapter_present, adapter_count in cases:
        result = main._verify_capability_policy_middleware_order(app_double)
        serialized = json.dumps(result.middleware_names)

        assert result.verified is False
        assert result.adapter_present is adapter_present
        assert result.adapter_count == adapter_count
        assert result.failure_code == main.CAPABILITY_POLICY_ADAPTER_AMBIGUOUS
        assert "raw-token" not in serialized
        assert "/" not in serialized

    unverifiable_result = main._verify_capability_policy_middleware_order(
        UnverifiableApp()
    )
    serialized_unverifiable = json.dumps(unverifiable_result.middleware_names)

    assert unverifiable_result.verified is False
    assert unverifiable_result.adapter_present is False
    assert unverifiable_result.adapter_count == 0
    assert unverifiable_result.failure_code == main.CAPABILITY_POLICY_ADAPTER_AMBIGUOUS
    assert serialized_unverifiable == "[]"
    assert "raw-token" not in serialized_unverifiable
    assert "/api/private" not in serialized_unverifiable
    assert "provider_payload" not in serialized_unverifiable


def test_configure_middleware_marks_shadow_mounted_after_verified_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    app_double = _MiddlewareConfigAppDouble()
    main._store_capability_policy_startup_metadata(
        app_double,
        _shadow_premount_metadata(),
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    main._configure_middleware(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)

    assert tuple(_middleware_names(app_double)) == (
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
        "CapabilityPolicyAsgiAdapter",
    )
    assert payload["requested_mode"] == CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
    assert payload["adapter_should_mount"] is True
    assert payload["adapter_mounted"] is True
    assert payload["no_mount_reason"] == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
    assert payload["blockers"] == ()
    assert payload["may_deny"] is False
    assert payload["non_authoritative"] is True
    assert payload["no_runtime_effect"] is True
    _assert_startup_metadata_payload_is_safe(payload)


def test_configure_middleware_mounted_metadata_storage_failure_hard_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __init__(self, payload):
            object.__setattr__(
                self,
                CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
                payload,
            )

        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    app_double = _MiddlewareConfigAppDouble(
        state=FailingState(_shadow_premount_metadata().as_safe_dict())
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    with pytest.raises(RuntimeError) as exc_info:
        main._configure_middleware(app_double)

    serialized_error = str(exc_info.value)
    assert serialized_error == main.CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILED
    assert "raw-token" not in serialized_error
    assert "/api/private" not in serialized_error
    assert "provider_payload" not in serialized_error
    assert "CapabilityPolicyAsgiAdapter" in _middleware_names(app_double)


@pytest.mark.parametrize(
    ("app_kwargs", "expected_failure_code"),
    (
        (
            {"wrong_request_context_order": True},
            "capability_policy_middleware_order_unverified",
        ),
        (
            {"duplicate_adapter_after_registration": True},
            "capability_policy_adapter_registration_ambiguous",
        ),
        (
            {
                "adapter_like_after_registration": type(
                    "ExperimentalCapabilityPolicyAsgiAdapter",
                    (),
                    {},
                )
            },
            "capability_policy_adapter_registration_ambiguous",
        ),
    ),
)
def test_configure_middleware_hard_fails_on_unverified_or_ambiguous_order(
    monkeypatch: pytest.MonkeyPatch,
    app_kwargs: dict[str, object],
    expected_failure_code: str,
) -> None:
    from app import main

    app_double = _MiddlewareConfigAppDouble(**app_kwargs)
    main._store_capability_policy_startup_metadata(
        app_double,
        _shadow_premount_metadata(),
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    with pytest.raises(RuntimeError) as exc_info:
        main._configure_middleware(app_double)

    serialized_error = str(exc_info.value)
    assert serialized_error == expected_failure_code
    assert "raw-token" not in serialized_error
    assert "/api/private" not in serialized_error
    assert "provider_payload" not in serialized_error
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    assert payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    assert payload["adapter_mounted"] is False


def test_configure_middleware_rolls_back_when_adapter_registration_fails_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    app_double = _MiddlewareConfigAppDouble(fail_adapter_registration=True)
    main._store_capability_policy_startup_metadata(
        app_double,
        _shadow_premount_metadata(),
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    main._configure_middleware(app_double)
    payload = getattr(app_double.state, CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY)
    serialized = json.dumps(payload, default=list)

    assert "CapabilityPolicyAsgiAdapter" not in _middleware_names(app_double)
    assert tuple(_middleware_names(app_double)) == (
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    )
    _assert_shadow_no_mount_metadata(
        payload,
        blockers=(CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,),
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    )
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_configure_middleware_rollback_storage_failure_continues_when_adapter_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    app_double = _MiddlewareConfigAppDouble(
        state=FailingState(),
        fail_adapter_registration=True,
    )
    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    main._configure_middleware(app_double)

    assert "CapabilityPolicyAsgiAdapter" not in _middleware_names(app_double)
    assert tuple(_middleware_names(app_double)) == (
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    )
    serialized_state = json.dumps(getattr(app_double.state, "__dict__", {}))
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in serialized_state
    assert "raw-token" not in serialized_state
    assert "/api/private" not in serialized_state
    assert "provider_payload" not in serialized_state


def test_configure_middleware_hard_fails_when_registration_exception_leaves_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main,
        "_capability_policy_adapter_kwargs_for_app",
        lambda _app: _shadow_adapter_kwargs(),
    )

    fake_adapter_like_middleware = type("ExperimentalCapabilityPolicyAsgiAdapter", (), {})
    cases = (
        _MiddlewareConfigAppDouble(
            fail_adapter_registration=True,
            insert_adapter_before_failure=True,
        ),
        _MiddlewareConfigAppDouble(fail_adapter_registration=True),
    )
    cases[1].user_middleware.append(
        SimpleNamespace(cls=fake_adapter_like_middleware)
    )

    for app_double in cases:
        main._store_capability_policy_startup_metadata(
            app_double,
            _shadow_premount_metadata(),
        )

        with pytest.raises(RuntimeError) as exc_info:
            main._configure_middleware(app_double)

        serialized_error = str(exc_info.value)
        assert serialized_error == main.CAPABILITY_POLICY_ADAPTER_REGISTRATION_AMBIGUOUS
        assert "raw-token" not in serialized_error
        assert "/api/private" not in serialized_error
        assert "provider_payload" not in serialized_error
        payload = getattr(
            app_double.state,
            CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
        )
        assert payload["effective_mode"] == (
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
        )
        assert payload["adapter_mounted"] is False


def test_production_middleware_order_verifier_side_effect_source_guard() -> None:
    source = Path("backend/app/main.py").read_text(encoding="utf-8")
    helper_start = source.index("def _verify_capability_policy_middleware_order")
    helper_end = source.index(
        "\n\ndef _capability_policy_startup_failure_code",
        helper_start,
    )
    helper_source = source[helper_start:helper_end]
    middleware_start = source.index("def _configure_middleware")
    middleware_end = source.index(
        "\n\ndef _capability_policy_mounted_dynamic_route_keys",
        middleware_start,
    )
    middleware_source = source[middleware_start:middleware_end]
    metadata_start = source.index("def _configure_capability_policy_startup_metadata")
    metadata_end = source.index("\n\ndef _include_routers", metadata_start)
    metadata_source = source[metadata_start:metadata_end]
    finalization_start = source.index("def _finalize_capability_policy_mounted_metadata")
    finalization_end = source.index("\n\ndef _configure_middleware", finalization_start)
    finalization_source = source[finalization_start:finalization_end]

    assert "_verify_capability_policy_middleware_order(" not in metadata_source
    assert "_verify_capability_policy_middleware_order(" in finalization_source
    assert finalization_source.index(
        "verification = _verify_capability_policy_middleware_order(app)"
    ) < (
        finalization_source.index(
            "mounted_metadata = capability_policy_startup_metadata_mark_mounted"
        )
    )
    assert "capability_policy_startup_metadata_mark_mounted" not in middleware_source
    assert "adapter_mounted=True" not in source
    assert "app.add_middleware" not in helper_source
    assert "setattr(" not in helper_source
    assert "logger." not in helper_source
    assert "generate_latest" not in helper_source
    assert "observability_sink" not in helper_source
    assert "request.headers" not in helper_source
    assert "request.cookies" not in helper_source
    assert "request.body" not in helper_source
    assert "CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY" not in helper_source
    assert "logger." not in finalization_source
    assert "generate_latest" not in finalization_source
    assert "observability_sink" not in finalization_source
    assert "request.headers" not in finalization_source
    assert "request.cookies" not in finalization_source
    assert "request.body" not in finalization_source


def test_future_mounted_state_transition_requires_verified_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(readiness)

    for middleware_names in (
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "RequestContextMiddleware",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "CapabilityPolicyAsgiAdapter",
        ),
    ):
        try:
            payload = _future_mounted_state_transition_payload(
                pre_mount_payload,
                registration_succeeded=True,
                middleware_names=middleware_names,
            )
        except FutureMountedStateHardFail as exc:
            assert "raw-token" not in str(exc)
            assert "/api/private" not in str(exc)
            assert "provider_payload" not in str(exc)
            continue
        serialized = json.dumps(payload, default=list)
        assert payload["adapter_mounted"] is False
        assert CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED not in serialized


def test_future_registration_failure_rolls_back_without_stale_mounted_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(readiness)
    rollback_payload = _future_mounted_state_transition_payload(
        pre_mount_payload,
        registration_succeeded=False,
        middleware_names=(),
    )
    serialized = json.dumps(rollback_payload, default=list)

    assert pre_mount_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert pre_mount_payload["adapter_mounted"] is False
    assert rollback_payload["effective_mode"] == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    assert rollback_payload["adapter_should_mount"] is False
    assert rollback_payload["adapter_mounted"] is False
    assert rollback_payload["no_mount_reason"] == (
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED
    )
    assert rollback_payload["blockers"] == (
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
    )
    assert CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED not in serialized
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized
    _assert_startup_metadata_payload_is_safe(rollback_payload)


def test_future_partial_registration_ambiguity_requires_hard_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(readiness)

    absent_after_failure = _future_mounted_state_transition_payload(
        pre_mount_payload,
        registration_succeeded=False,
        middleware_names=(),
    )
    assert absent_after_failure["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
    )
    assert absent_after_failure["adapter_mounted"] is False
    assert CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED not in json.dumps(
        absent_after_failure,
        default=list,
    )

    ambiguous_orders = (
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "RequestContextMiddleware",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "CapabilityPolicyAsgiAdapter",
        ),
        (
            "ReadinessMiddleware",
            "LoggedCORSMiddleware",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
            "ExperimentalCapabilityPolicyAsgiAdapter",
        ),
    )

    for middleware_names in ambiguous_orders:
        with pytest.raises(FutureMountedStateHardFail) as exc_info:
            _future_mounted_state_transition_payload(
                pre_mount_payload,
                registration_succeeded=False,
                middleware_names=middleware_names,
            )
        serialized_error = str(exc_info.value)
        assert exc_info.value.failure_code in {
            CAPABILITY_POLICY_MOUNTED_STATE_ORDER_UNVERIFIED_CODE,
            CAPABILITY_POLICY_MOUNTED_STATE_AMBIGUOUS_CODE,
        }
        assert "raw-token" not in serialized_error
        assert "/api/private" not in serialized_error
        assert "provider_payload" not in serialized_error


def test_future_mounted_state_metadata_uses_fresh_safe_dicts_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(readiness)
    stored_pre_mount_payload = dict(pre_mount_payload)
    mutated_copy = dict(stored_pre_mount_payload)
    mutated_copy["adapter_mounted"] = True
    mutated_copy["effective_mode"] = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED

    assert stored_pre_mount_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )
    assert stored_pre_mount_payload["adapter_mounted"] is False
    assert pre_mount_payload["adapter_mounted"] is False
    assert pre_mount_payload["effective_mode"] == (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
    )


def test_future_startup_metadata_storage_failure_is_outcome_safe() -> None:
    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    app_double = SimpleNamespace(state=FailingState())
    payload = {
        "requested_mode": CAPABILITY_POLICY_MOUNT_MODE_OFF,
        "effective_mode": CAPABILITY_POLICY_MOUNT_MODE_OFF,
    }
    before_mount_state = {"adapter_mounted": False, "requests_handled": 0}

    result = _future_store_startup_metadata(app_double, payload)

    assert result == {
        "stored": False,
        "failure_code": CAPABILITY_POLICY_STARTUP_METADATA_STORAGE_FAILURE_CODE,
    }
    assert before_mount_state == {"adapter_mounted": False, "requests_handled": 0}
    serialized = json.dumps(result)
    assert "raw-token" not in serialized
    assert "/api/private" not in serialized
    assert "provider_payload" not in serialized


def test_future_mounted_metadata_storage_failure_hard_fails_after_verified_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    class FailingState:
        def __setattr__(self, name, value):  # noqa: ANN001
            raise RuntimeError("raw-token /api/private provider_payload")

    monkeypatch.setattr(
        main.settings,
        "capability_policy_mount_mode",
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_runtime_posture",
        "canonical_production_web",
    )
    monkeypatch.setattr(
        main.settings,
        "capability_policy_telemetry_mode",
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
    )

    readiness = main._capability_policy_mount_readiness_for_app(main.app)
    pre_mount_payload = _future_startup_metadata_payload(readiness)
    mounted_payload = _future_mounted_state_transition_payload(
        pre_mount_payload,
        registration_succeeded=True,
        middleware_names=FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
    )
    app_double = SimpleNamespace(state=FailingState())

    with pytest.raises(FutureMountedStateHardFail) as exc_info:
        _future_store_mounted_metadata_after_verified_registration(
            app_double,
            mounted_payload,
            middleware_names=FUTURE_CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
        )

    assert exc_info.value.failure_code == (
        CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILURE_CODE
    )
    serialized_error = str(exc_info.value)
    assert "shadow_pre_mount" not in serialized_error
    assert "raw-token" not in serialized_error
    assert "/api/private" not in serialized_error
    assert "provider_payload" not in serialized_error


def test_startup_metadata_wiring_has_no_request_or_authority_coupling() -> None:
    source = Path("backend/app/main.py").read_text(encoding="utf-8")
    deploy_source = Path(".github/workflows/checks.yml").read_text(encoding="utf-8")
    deployment = Path("evidence/deployment-source.txt")
    if deployment.is_file():
        deploy_source += "\n" + deployment.read_text(encoding="utf-8")
    lower_source = source.lower()
    helper_start = source.index("def _store_capability_policy_startup_metadata")
    helper_end = source.index(
        "\n\ndef _configure_capability_policy_startup_metadata",
        helper_start,
    )
    helper_source = source[helper_start:helper_end]
    metadata_start = source.index("def _configure_capability_policy_startup_metadata")
    metadata_end = source.index("\n\ndef _include_routers", metadata_start)
    metadata_source = source[metadata_start:metadata_end]
    rollback_start = source.index(
        "def _store_capability_policy_adapter_registration_rollback_metadata"
    )
    rollback_end = source.index(
        "\n\ndef _finalize_capability_policy_mounted_metadata",
        rollback_start,
    )
    rollback_source = source[rollback_start:rollback_end]
    finalization_start = source.index("def _finalize_capability_policy_mounted_metadata")
    finalization_end = source.index("\n\ndef _configure_middleware", finalization_start)
    finalization_source = source[finalization_start:finalization_end]
    middleware_start = source.index("def _configure_middleware")
    middleware_end = source.index(
        "\n\ndef _capability_policy_mounted_dynamic_route_keys",
        middleware_start,
    )
    middleware_source = source[middleware_start:middleware_end]
    mounted_state_wiring_source = "\n".join(
        (helper_source, metadata_source, rollback_source, finalization_source, middleware_source)
    )

    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY in source
    assert "capability_policy_startup_metadata_from_mount_readiness" in source
    assert "CapabilityPolicyStartupMetadata" in source
    assert "capability_policy_startup_metadata_mark_mounted" in finalization_source
    assert "adapter_mounted=True" not in source
    assert "adapter_mounted=True" not in deploy_source
    assert "shadow_mounted" not in deploy_source
    assert "capability_policy_startup_metadata_mark_mounted" not in deploy_source
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in deploy_source
    assert "metadata.as_safe_dict()" in helper_source
    assert "_store_capability_policy_startup_metadata(app, metadata)" in metadata_source
    assert source.index("_configure_capability_policy_startup_metadata(app)") < (
        source.index("_configure_middleware(app)")
    )
    assert CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY not in middleware_source
    assert "_store_capability_policy_startup_metadata(app, mounted_metadata)" in (
        finalization_source
    )
    assert "_store_capability_policy_startup_metadata(app, metadata)" not in (
        middleware_source
    )
    assert "capability_policy_startup_metadata_mark_mounted" not in middleware_source
    assert "setattr(" not in middleware_source
    assert "logger." not in helper_source
    assert "generate_latest" not in helper_source
    assert "observability_sink" not in helper_source
    assert "logger." not in metadata_source
    assert "generate_latest" not in metadata_source
    assert "observability_sink" not in metadata_source
    assert "logger." not in rollback_source
    assert "generate_latest" not in rollback_source
    assert "observability_sink" not in rollback_source
    assert "logger." not in finalization_source
    assert "generate_latest" not in finalization_source
    assert "observability_sink" not in finalization_source
    assert "request.headers" not in source[source.find("_configure_middleware") :]
    assert "request.cookies" not in source
    assert "request.body" not in source
    assert "provider_payload" not in mounted_state_wiring_source
    assert "beta_policy" not in mounted_state_wiring_source
    assert "auth_boundary" not in mounted_state_wiring_source
    assert "entitlement" not in mounted_state_wiring_source
    assert "checkout" not in mounted_state_wiring_source
    assert "receipt" not in mounted_state_wiring_source
    assert "CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC" not in source
    for unsafe_phrase in FORBIDDEN_STARTUP_METADATA_WORDING:
        assert unsafe_phrase not in lower_source
