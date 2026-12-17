from __future__ import annotations

import ast
import asyncio
import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from app import capability_policy_asgi
from app.capability_policy import (
    DENY,
    PASS_THROUGH_NO_DECISION,
    CapabilityPolicyEvaluationInput,
    CapabilityPolicyRecordView,
    SAFE_OBSERVABILITY_FIELDS,
)
from app.capability_policy_asgi import (
    CAPABILITY_POLICY_ADAPTER_VERSION,
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE,
    CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE,
    CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    DENIAL_RESPONSE_BODY,
    DENIAL_RESPONSE_STATUS,
    CapabilityPolicyAsgiAdapter,
    FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS,
    FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
    capability_policy_record_view_from_registry_record,
    match_capability_policy_record,
)
from app.capability_route_registry import (
    CAPABILITY_ROUTE_REGISTRY,
    lookup_capability_route_classification,
    lookup_static_mount_surface_classification,
)


FORBIDDEN_SOURCE_FIELDS = {
    "authority_dependency",
    "authority_metadata",
    "auth_boundary",
    "record_semantic",
    "provider_evidence",
    "config_status_evidence",
    "contract_gap_marker",
    "contract_drift_marker",
    "observability_marker",
}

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
    "middleware_consumption_status",
    "enforcement_scope",
    "pre_body_hard_deny",
    "deny_categories",
    "runtime_posture_decisions",
}

FORBIDDEN_DECISION_STATE_TERMS = {
    "allow",
    "grant",
    "authorize",
    "authenticate",
    "entitled",
    "settled",
    "verified",
    "membership",
    "enrollment",
    "payment settlement",
    "provider verification",
    "account deletion execution",
}

SHADOW_EVENT_ENVELOPE_FIELDS = {
    "policy_mode",
    "non_authoritative",
    "shadow_only",
    "no_runtime_effect",
    "would_deny_not_enforced",
    "runtime_decision",
    "adapter_version",
    "route_order_snapshot_hash",
    "telemetry_mode",
    "may_deny",
    "self_check_blockers",
    "adapter_mounted",
}
SHADOW_CANDIDATE_EVENT_FIELDS = SHADOW_EVENT_ENVELOPE_FIELDS | {
    "candidate_deny_category",
    "candidate_reason_code",
    "candidate_safe_response_category",
}


class RecordingScope(dict[str, Any]):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.accessed: list[str] = []

    def get(self, key: str, default: Any = None) -> Any:
        self.accessed.append(key)
        return super().get(key, default)


class Poison:
    def __getattribute__(self, name: str) -> Any:
        raise AssertionError(f"forbidden scope value was inspected: {name}")

    def __bool__(self) -> bool:
        raise AssertionError("forbidden scope value was inspected")

    def __iter__(self):
        raise AssertionError("forbidden scope value was inspected")

    def __str__(self) -> str:
        raise AssertionError("forbidden scope value was inspected")


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _scope(
    *,
    method: str = "PATCH",
    path: str = "/profiles/me",
    headers: tuple[tuple[bytes, bytes], ...] = (),
    extra: dict[str, Any] | None = None,
) -> RecordingScope:
    scope = RecordingScope(
        {
            "type": "http",
            "method": method,
            "path": path,
            "raw_path": path.encode("utf-8"),
            "root_path": "",
            "headers": headers,
        }
    )
    if extra:
        scope.update(extra)
    return scope


async def _receive_raises() -> dict[str, Any]:
    raise AssertionError("adapter must not read the request body")


class ReceiveProbe:
    def __init__(self, *, body: bytes = b"") -> None:
        self.body = body
        self.calls = 0

    async def __call__(self) -> dict[str, Any]:
        self.calls += 1
        if self.calls == 1:
            return {"type": "http.request", "body": self.body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}


def _send_collector(messages: list[dict[str, Any]]):
    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    return send


def _downstream_recorder(state: dict[str, Any]):
    async def app(scope, receive, send) -> None:
        state["scope"] = scope
        state["receive"] = receive
        await send({"type": "http.response.start", "status": 204, "headers": ()})
        await send({"type": "http.response.body", "body": b""})

    return app


def _downstream_body_reader(state: dict[str, Any]):
    async def app(scope, receive, send) -> None:
        state["scope"] = scope
        state["receive"] = receive
        message = await receive()
        body = message.get("body", b"")
        state["body"] = body if isinstance(body, bytes) else b""
        await send({"type": "http.response.start", "status": 204, "headers": ()})
        await send({"type": "http.response.body", "body": state["body"]})

    return app


def _assert_receive_boundary_was_not_consumed(
    downstream_state: dict[str, Any],
    receive_probe: ReceiveProbe,
) -> None:
    assert callable(downstream_state["receive"])
    assert receive_probe.calls == 0


def _assert_shadow_envelope(
    event: dict[str, Any],
    *,
    runtime_posture: str,
    telemetry_mode: str = CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    would_deny_not_enforced: bool = False,
) -> None:
    assert event["policy_mode"] == "shadow"
    assert event["non_authoritative"] is True
    assert event["shadow_only"] is True
    assert event["no_runtime_effect"] is True
    assert event["runtime_decision"] == PASS_THROUGH_NO_DECISION
    assert event["decision"] == PASS_THROUGH_NO_DECISION
    assert event["may_deny"] is False
    assert event["would_deny_not_enforced"] is would_deny_not_enforced
    assert event["adapter_version"] == CAPABILITY_POLICY_ADAPTER_VERSION
    assert event["registry_version"]
    assert event["route_order_snapshot_hash"] == FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
    assert event["runtime_posture"] == runtime_posture
    assert event["telemetry_mode"] == telemetry_mode
    assert event["self_check_blockers"] == ()
    assert event["adapter_mounted"] is True
    assert SHADOW_EVENT_ENVELOPE_FIELDS <= set(event)


def _fastapi_runtime_template(method: str, path: str) -> str | None:
    from app.main import app

    scope = {
        "type": "http",
        "method": method.upper(),
        "path": path,
        "root_path": "",
    }
    for route in app.routes:
        methods = getattr(route, "methods", None)
        if methods is None or method.upper() not in methods:
            continue
        match, _child_scope = route.matches(scope)
        if getattr(match, "name", "") == "FULL":
            return getattr(route, "path", None)
    return None


def _template_parts(template: str) -> tuple[str, ...]:
    if template == "/":
        return ()
    if template.startswith("/"):
        return tuple(template.split("/")[1:])
    return tuple(template.split("/"))


def _is_template_part(part: str) -> bool:
    return part.startswith("{") and part.endswith("}") and len(part) > 2


def _compatible_concrete_path(
    template_a: str,
    template_b: str,
) -> str | None:
    parts_a = _template_parts(template_a)
    parts_b = _template_parts(template_b)
    if len(parts_a) != len(parts_b):
        return None

    concrete_parts: list[str] = []
    has_different_segment = False
    for part_a, part_b in zip(parts_a, parts_b):
        part_a_is_template = _is_template_part(part_a)
        part_b_is_template = _is_template_part(part_b)
        if not part_a_is_template and not part_b_is_template:
            if part_a != part_b:
                return None
            concrete_parts.append(part_a)
            continue
        if part_a != part_b:
            has_different_segment = True
        if part_a_is_template and part_b_is_template:
            concrete_parts.append("value")
        else:
            concrete_parts.append(part_b if part_a_is_template else part_a)

    if not has_different_segment:
        return None
    return "/" + "/".join(concrete_parts)


def test_no_capability_policy_asgi_middleware_is_mounted() -> None:
    from app.main import app

    middleware_names = {
        getattr(middleware.cls, "__name__", str(middleware.cls))
        for middleware in app.user_middleware
    }

    assert not {
        name
        for name in middleware_names
        if "Capability" in name or "Policy" in name or "Registry" in name
    }


def test_deny_response_does_not_read_receive() -> None:
    messages: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="ios_external_beta_readonly",
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(adapter(_scope(), _receive_raises, _send_collector(messages)))

    assert downstream_state == {}
    assert messages[0]["type"] == "http.response.start"
    assert messages[0]["status"] == DENIAL_RESPONSE_STATUS
    assert messages[1]["type"] == "http.response.body"
    assert messages[1]["body"] == DENIAL_RESPONSE_BODY


def test_pass_through_preserves_receive_boundary_and_body_consumption() -> None:
    messages: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    receive_probe = ReceiveProbe(body=b"pass-through-body")
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_body_reader(downstream_state),
        runtime_posture="canonical_production_web",
    )

    _run(adapter(_scope(), receive_probe, _send_collector(messages)))

    assert callable(downstream_state["receive"])
    assert receive_probe.calls == 1
    assert downstream_state["body"] == b"pass-through-body"
    assert messages[0]["status"] == 204
    assert messages[1]["body"] == b"pass-through-body"


def test_denial_response_shape_is_fixed_and_safe() -> None:
    messages: list[dict[str, Any]] = []
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder({}),
        runtime_posture="ios_external_beta_readonly",
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(adapter(_scope(), _receive_raises, _send_collector(messages)))

    assert messages == [
        {
            "type": "http.response.start",
            "status": 403,
            "headers": ((b"content-type", b"application/json"),),
        },
        {
            "type": "http.response.body",
            "body": b'{"detail":"forbidden"}',
        },
    ]
    body = json.loads(messages[1]["body"])
    assert body == {"detail": "forbidden"}
    serialized = messages[1]["body"].decode("utf-8").lower()
    for forbidden in (
        "capabil",
        "risk",
        "contract",
        "provider",
        "account",
        "payment",
        "auth",
        "reason",
        "deny",
        "internal",
    ):
        assert forbidden not in serialized
    assert not any(
        name.lower() == b"www-authenticate" for name, _value in messages[0]["headers"]
    )


def test_adapter_uses_only_safe_scope_fields_and_does_not_require_forbidden_state() -> None:
    messages: list[dict[str, Any]] = []
    extra = {
        "cookies": Poison(),
        "authorization": Poison(),
        "bearer_token": Poison(),
        "signed_token": Poison(),
        "provider_payload": Poison(),
        "db_identity": Poison(),
        "dependency_state": Poison(),
    }
    scope = _scope(
        headers=(
            (b"x-request-id", b"request-123"),
            (b"authorization", b"Bearer forbidden"),
            (b"cookie", b"forbidden=true"),
        ),
        extra=extra,
    )
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder({}),
        runtime_posture="ios_external_beta_readonly",
    )

    _run(adapter(scope, _receive_raises, _send_collector(messages)))

    adapter_safe_fields = {
        "type",
        "method",
        "path",
        "raw_path",
        "root_path",
        "headers",
    }
    # Sentry/Starlette may observe router for transaction naming; the adapter
    # source guard below keeps router out of adapter-owned authority.
    framework_observation_fields = {"router"}
    accessed_fields = set(scope.accessed)

    assert not set(extra) & accessed_fields
    assert accessed_fields <= adapter_safe_fields | framework_observation_fields


def test_adapter_owned_source_does_not_read_or_depend_on_router_scope() -> None:
    source_path = Path("backend/app/capability_policy_asgi.py")
    source_text = source_path.read_text()
    tree = ast.parse(source_text)

    def node_source(node: ast.AST) -> str:
        return ast.get_source_segment(source_text, node) or ast.dump(node)

    def is_router_literal(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and node.value == "router"

    def has_router_subscript(node: ast.AST) -> bool:
        return isinstance(node, ast.Subscript) and is_router_literal(node.slice)

    def has_router_get_call(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and bool(node.args)
            and is_router_literal(node.args[0])
        )

    def has_router_scope_text_call(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_scope_text"
            and len(node.args) >= 2
            and is_router_literal(node.args[1])
        )

    adapter_class = next(
        (
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "CapabilityPolicyAsgiAdapter"
        ),
        None,
    )
    assert adapter_class is not None
    adapter_call = next(
        (
            node
            for node in adapter_class.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "__call__"
        ),
        None,
    )
    assert adapter_call is not None

    router_string_literals = [
        node_source(node)
        for node in ast.walk(tree)
        if is_router_literal(node)
    ]
    assert router_string_literals == []

    router_named_dependencies = [
        node_source(node)
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Name)
            and "router" in node.id.lower()
        )
        or (
            isinstance(node, ast.Attribute)
            and "router" in node.attr.lower()
        )
    ]
    assert router_named_dependencies == []

    forbidden_scope_reads = [
        node_source(node)
        for node in ast.walk(tree)
        if has_router_subscript(node)
        or has_router_get_call(node)
        or has_router_scope_text_call(node)
    ]
    assert forbidden_scope_reads == []

    forbidden_call_dependencies = [
        node_source(node)
        for node in ast.walk(adapter_call)
        if (
            isinstance(node, ast.Name)
            and "router" in node.id.lower()
        )
        or is_router_literal(node)
    ]
    assert forbidden_call_dependencies == []


def test_adapter_imports_no_runtime_authority_or_beta_layers() -> None:
    source_path = Path("backend/app/capability_policy_asgi.py")
    tree = ast.parse(source_path.read_text())
    imported_names: set[str] = set()
    forbidden_alias_imports: set[str] = set()
    dynamic_import_calls: set[str] = set()
    forbidden_app_aliases = {
        "main",
        "routes",
        "services",
        "repositories",
        "auth",
        "permissions",
        "config",
        "beta_policy",
        "beta_route_registry",
        "beta_route_dependencies",
        "db",
        "providers",
        "storage",
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_names.add(node.module)
            if node.module in {"app", "backend.app"}:
                forbidden_alias_imports.update(
                    alias.name
                    for alias in node.names
                    if alias.name in forbidden_app_aliases
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {
                "__import__",
                "eval",
                "exec",
            }:
                dynamic_import_calls.add(node.func.id)
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
            ):
                dynamic_import_calls.add("import_module")

    forbidden_roots = {
        "fastapi",
        "starlette",
        "jwt",
        "jose",
        "stripe",
        "supabase",
        "boto3",
        "importlib",
        "app.main",
        "app.routes",
        "app.services",
        "app.repositories",
        "app.auth",
        "app.permissions",
        "app.config",
        "app.beta_policy",
        "app.beta_route_registry",
        "app.beta_route_dependencies",
        "app.db",
        "app.providers",
        "app.storage",
        "backend.app.main",
        "backend.app.routes",
        "backend.app.services",
        "backend.app.repositories",
        "backend.app.auth",
        "backend.app.config",
        "backend.app.beta_policy",
        "backend.app.beta_route_registry",
        "backend.app.beta_route_dependencies",
        "backend.app.db",
        "backend.app.providers",
        "backend.app.storage",
    }
    assert not {
        imported
        for imported in imported_names
        for forbidden in forbidden_roots
        if imported == forbidden or imported.startswith(f"{forbidden}.")
    }
    assert forbidden_alias_imports == set()
    assert dynamic_import_calls == set()


def test_adapter_projects_registry_records_without_raw_record_evaluation(monkeypatch) -> None:
    captured: dict[str, Any] = {}
    original = capability_policy_asgi.evaluate_capability_policy

    def spy(evaluation_input: CapabilityPolicyEvaluationInput):
        captured["input"] = evaluation_input
        return original(evaluation_input)

    monkeypatch.setattr(capability_policy_asgi, "evaluate_capability_policy", spy)
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder({}),
        runtime_posture="ios_external_beta_readonly",
    )

    _run(adapter(_scope(), _receive_raises, _send_collector([])))

    evaluation_input = captured["input"]
    assert isinstance(evaluation_input, CapabilityPolicyEvaluationInput)
    assert isinstance(evaluation_input.record_view, CapabilityPolicyRecordView)
    view_fields = {field.name for field in fields(CapabilityPolicyRecordView)}
    assert view_fields == {
        "route_group",
        "contract_owner",
        "capabilities",
        "risk_categories",
        "middleware_consumption_status",
        "enforcement_scope",
        "pre_body_hard_deny",
        "deny_categories",
        "runtime_posture_decisions",
    }
    assert not view_fields & FORBIDDEN_SOURCE_FIELDS


def test_projection_helper_uses_only_evaluator_safe_fields() -> None:
    record = lookup_capability_route_classification("PATCH", "/profiles/me")
    assert record is not None

    view = capability_policy_record_view_from_registry_record(record)

    assert isinstance(view, CapabilityPolicyRecordView)
    assert view.route_group == record.route_group
    assert view.contract_owner == record.contract_owner
    assert view.capabilities == record.capabilities
    assert view.risk_categories == record.risk_categories
    assert view.middleware_consumption_status == record.middleware_consumption_status
    assert view.enforcement_scope == record.enforcement_scope
    assert view.pre_body_hard_deny == record.pre_body_hard_deny
    assert view.deny_categories == record.deny_categories
    assert view.runtime_posture_decisions == record.runtime_posture_decisions

    source_text = Path("backend/app/capability_policy_asgi.py").read_text()
    for forbidden in FORBIDDEN_SOURCE_FIELDS:
        assert forbidden not in source_text


def test_dynamic_concrete_paths_match_registry_templates() -> None:
    cases = (
        (
            "POST",
            "/courses/course-123/enroll",
            "/courses/{course_id}/enroll",
        ),
        (
            "PUT",
            "/api/media-assets/media-123/upload-bytes",
            "/api/media-assets/{media_asset_id}/upload-bytes",
        ),
        (
            "GET",
            "/api/media/hls/media-123/segment/token-abc/segment-001.ts",
            "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}",
        ),
        (
            "PATCH",
            "/studio/courses/course-123",
            "/studio/courses/{course_id}",
        ),
        (
            "POST",
            "/operator/home/example/deletion/execute",
            "/operator/users/{user_id}/deletion/execute",
        ),
        (
            "POST",
            "/admin/ops/e2e-trace-operators/authority-123/revoke",
            "/admin/ops/e2e-trace-operators/{authority_id}/revoke",
        ),
    )

    for method, path, expected_template in cases:
        route_template, record = match_capability_policy_record(method, path)

        assert route_template == expected_template
        assert record is lookup_capability_route_classification(
            method,
            expected_template,
        )


def test_dynamic_route_order_snapshot_matches_mounted_fastapi_route_order() -> None:
    from app.main import app

    mounted_dynamic_keys: list[tuple[str, str]] = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if methods is None or path is None or "{" not in path:
            continue
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            if (method, path) in CAPABILITY_ROUTE_REGISTRY:
                mounted_dynamic_keys.append((method, path))

    assert tuple(mounted_dynamic_keys) == FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS


def test_ambiguous_templates_resolve_by_mounted_fastapi_route_order() -> None:
    cases = (
        ("GET", "/courses/by-slug/pricing"),
        ("GET", "/courses/lessons/pricing"),
        ("GET", "/courses/by-slug/access"),
        ("PATCH", "/notifications/preferences/email"),
        ("PATCH", "/notifications/notification-123/read"),
    )

    for method, path in cases:
        expected_template = _fastapi_runtime_template(method, path)
        assert expected_template is not None

        route_template, record = match_capability_policy_record(method, path)

        assert route_template == expected_template
        assert record is lookup_capability_route_classification(
            method,
            expected_template,
        )


def test_global_ambiguous_dynamic_templates_follow_runtime_order() -> None:
    registry_items = list(CAPABILITY_ROUTE_REGISTRY)
    ambiguous_cases: list[tuple[str, str, str, str]] = []

    for index, (method_a, template_a) in enumerate(registry_items):
        if "{" not in template_a:
            continue
        for method_b, template_b in registry_items[index + 1 :]:
            if method_a != method_b or "{" not in template_b:
                continue
            concrete_path = _compatible_concrete_path(template_a, template_b)
            if concrete_path is None:
                continue

            ambiguous_cases.append(
                (method_a, concrete_path, template_a, template_b)
            )
            expected_template = _fastapi_runtime_template(method_a, concrete_path)
            route_template, record = match_capability_policy_record(
                method_a,
                concrete_path,
            )

            assert expected_template is not None
            assert route_template == expected_template
            assert record is lookup_capability_route_classification(
                method_a,
                expected_template,
            )

    assert ambiguous_cases


def test_template_matching_does_not_overmatch_unrelated_paths() -> None:
    cases = (
        ("POST", "/not-mounted"),
        ("GET", "/assetsx/uploads/example.png"),
        ("POST", "/courses/course-123/enroll-extra"),
        ("POST", "/courses/course-123/enroll/extra"),
        ("GET", "/api/media-assets/media-123/upload-bytes"),
        ("PUT", "/api/media-assets/media-123/upload"),
    )

    for method, path in cases:
        route_template, record = match_capability_policy_record(method, path)

        assert route_template is None
        assert record is None


def test_template_matching_has_deterministic_trailing_slash_and_query_behavior() -> None:
    route_template, record = match_capability_policy_record(
        "PATCH",
        "/profiles/me?debug=true",
    )
    assert route_template == "/profiles/me"
    assert record is lookup_capability_route_classification("PATCH", "/profiles/me")

    route_template, record = match_capability_policy_record(
        "POST",
        "/courses/course-123/enroll?debug=true",
    )
    assert route_template == "/courses/{course_id}/enroll"
    assert record is lookup_capability_route_classification(
        "POST",
        "/courses/{course_id}/enroll",
    )

    for method, path in (
        ("PATCH", "/profiles/me/"),
        ("POST", "/courses/course-123/enroll/"),
    ):
        route_template, record = match_capability_policy_record(method, path)
        assert route_template is None
        assert record is None


def test_encoded_path_segments_do_not_cross_segment_boundaries() -> None:
    route_template, record = match_capability_policy_record(
        "POST",
        "/courses/course%2F123/enroll",
    )
    assert route_template == "/courses/{course_id}/enroll"
    assert record is lookup_capability_route_classification(
        "POST",
        "/courses/{course_id}/enroll",
    )

    route_template, record = match_capability_policy_record(
        "POST",
        "/courses/course/123/enroll",
    )
    assert route_template is None
    assert record is None


def test_runtime_posture_comes_from_adapter_configuration_not_request_observations() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
    )
    scope = _scope(
        headers=(
            (b"x-aveli-build-channel", b"testflight_beta"),
            (b"authorization", b"Bearer forbidden"),
            (b"cookie", b"reviewer=true"),
        )
    )
    receive_probe = ReceiveProbe()

    _run(adapter(scope, receive_probe, _send_collector(messages)))

    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert messages[0]["status"] == 204
    assert events[0]["runtime_posture"] == "canonical_production_web"
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    _assert_shadow_envelope(
        events[0],
        runtime_posture="canonical_production_web",
    )


def test_shadow_pass_through_event_is_non_authoritative_no_runtime_effect() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    receive_probe = ReceiveProbe()

    _run(adapter(_scope(), receive_probe, _send_collector(messages)))

    event = events[0]
    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert messages[0]["status"] == 204
    _assert_shadow_envelope(
        event,
        runtime_posture="canonical_production_web",
    )
    assert event["reason_code"] == CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    assert event["deny_category"] is None
    assert event["pre_body_denied"] is False
    assert event["safe_response_category"] == "pass_through_no_response"
    assert "candidate_deny_category" not in event
    assert "candidate_reason_code" not in event
    assert "candidate_safe_response_category" not in event
    assert not set(event) & FORBIDDEN_EVENT_FIELDS


def test_static_assets_get_head_range_and_encoded_paths_pass_through() -> None:
    static_record = lookup_static_mount_surface_classification(
        "GET",
        "/assets/{path:path}",
    )
    assert static_record is not None
    assert static_record.middleware_consumption_status == "not_middleware_ready"

    for method, headers in (
        ("GET", ()),
        ("HEAD", ()),
        ("GET", ((b"range", b"bytes=0-10"),)),
    ):
        for path in (
            "/assets",
            "/assets/",
            "/assets/uploads/example.png",
            "/assets/uploads/example%20name.png",
        ):
            messages: list[dict[str, Any]] = []
            events: list[dict[str, Any]] = []
            downstream_state: dict[str, Any] = {}
            adapter = CapabilityPolicyAsgiAdapter(
                _downstream_recorder(downstream_state),
                runtime_posture="ios_external_beta_readonly",
                observability_sink=events.append,
            )
            receive_probe = ReceiveProbe()

            _run(
                adapter(
                    _scope(
                        method=method,
                        path=path,
                        headers=headers,
                    ),
                    receive_probe,
                    _send_collector(messages),
                )
            )

            _assert_receive_boundary_was_not_consumed(
                downstream_state,
                receive_probe,
            )
            assert messages[0]["status"] == 204
            assert events[0]["route_template"] == "/assets/{path:path}"
            assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
            assert events[0]["reason_code"] == (
                CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
            )
            assert events[0]["deny_category"] is None
            assert events[0]["pre_body_denied"] is False
            assert "candidate_deny_category" not in events[0]


def test_observability_redacts_token_bearing_path_observations() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
    )
    path = "/api/media/hls/media-123/segment/raw-token/segment-001.ts"
    receive_probe = ReceiveProbe()

    _run(
        adapter(
            _scope(method="GET", path=f"{path}?ignored=true"),
            receive_probe,
            _send_collector(messages),
        )
    )

    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    expected_template = "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"
    assert events[0]["path_observed"] == expected_template
    assert events[0]["route_template"] == expected_template
    serialized_event = json.dumps(events[0], default=list)
    assert "raw-token" not in serialized_event
    assert "media-123" not in serialized_event
    assert "segment-001.ts" not in serialized_event
    assert not set(events[0]) & FORBIDDEN_EVENT_FIELDS


def test_observability_redacts_unmatched_hls_segment_like_paths() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
    )
    path = "/api/media/hls/media-123/segment/raw-token/segment-001.ts/extra"
    receive_probe = ReceiveProbe()

    _run(
        adapter(
            _scope(method="GET", path=path),
            receive_probe,
            _send_collector(messages),
        )
    )

    expected_template = "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"
    serialized_event = json.dumps(events[0], default=list)
    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert events[0]["route_template"] is None
    assert events[0]["path_observed"] == expected_template
    assert "raw-token" not in serialized_event
    assert "media-123" not in serialized_event
    assert "segment-001.ts" not in serialized_event
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    assert "candidate_deny_category" not in events[0]


def test_observability_redacts_invitation_token_path_families() -> None:
    cases = (
        (
            "/invitations/raw-invite-token/entry",
            "/invitations/{token}/entry",
            "/invitations/{token}/entry",
        ),
        (
            "/invitations/raw-invite-token/entry/extra",
            None,
            "/invitations/{token}/entry/...",
        ),
        (
            "/invite/raw-invite-token",
            None,
            "/invite/{token}",
        ),
        (
            "/invite/raw-invite-token/extra",
            None,
            "/invite/{token}/...",
        ),
    )

    for path, expected_template, expected_observed_path in cases:
        messages: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        downstream_state: dict[str, Any] = {}
        adapter = CapabilityPolicyAsgiAdapter(
            _downstream_recorder(downstream_state),
            runtime_posture="canonical_production_web",
            observability_sink=events.append,
        )
        receive_probe = ReceiveProbe()

        _run(
            adapter(
                _scope(method="GET", path=path),
                receive_probe,
                _send_collector(messages),
            )
        )

        serialized_event = json.dumps(events[0], default=list)
        _assert_receive_boundary_was_not_consumed(
            downstream_state,
            receive_probe,
        )
        assert events[0]["route_template"] == expected_template
        assert events[0]["path_observed"] == expected_observed_path
        assert "raw-invite-token" not in serialized_event
        assert not set(events[0]) & FORBIDDEN_EVENT_FIELDS


def test_observability_keeps_non_sensitive_path_observations_visible() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
    )
    receive_probe = ReceiveProbe()

    _run(
        adapter(
            _scope(method="PATCH", path="/profiles/me?ignored=true"),
            receive_probe,
            _send_collector(messages),
        )
    )

    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert events[0]["path_observed"] == "/profiles/me"
    assert events[0]["route_template"] == "/profiles/me"
    assert not set(events[0]) & FORBIDDEN_EVENT_FIELDS


def test_unknown_route_passes_through_and_hard_deny_is_unavailable() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive_probe = ReceiveProbe()

    _run(
        adapter(
            _scope(method="POST", path="/not-mounted"),
            receive_probe,
            _send_collector(messages),
        )
    )

    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert messages[0]["status"] == 204
    assert events[0]["route_template"] is None
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["reason_code"] == CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    assert events[0]["deny_category"] is None
    assert events[0]["pre_body_denied"] is False
    assert "candidate_deny_category" not in events[0]


def test_shadow_would_deny_event_is_non_authoritative_candidate_signal() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
        telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    )
    receive_probe = ReceiveProbe()

    _run(adapter(_scope(), receive_probe, _send_collector(messages)))

    event = events[0]
    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert messages[0]["status"] == 204
    assert event["decision"] == PASS_THROUGH_NO_DECISION
    assert event["runtime_decision"] == PASS_THROUGH_NO_DECISION
    assert event["deny_category"] is None
    assert event["reason_code"] == CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE
    assert event["safe_response_category"] == "pass_through_no_response"
    assert event["pre_body_denied"] is False
    assert event["candidate_deny_category"] == "deny_beta_write"
    assert event["candidate_reason_code"] == "capability_policy_posture_deny"
    assert event["candidate_safe_response_category"] == "forbidden"
    _assert_shadow_envelope(
        event,
        runtime_posture="ios_external_beta_readonly",
        would_deny_not_enforced=True,
    )
    assert SHADOW_CANDIDATE_EVENT_FIELDS <= set(event)
    assert not set(event) & FORBIDDEN_EVENT_FIELDS


def test_observability_event_is_safe_and_not_evaluator_input(monkeypatch) -> None:
    events: list[dict[str, Any]] = []
    captured: dict[str, Any] = {}
    original = capability_policy_asgi.evaluate_capability_policy

    def spy(evaluation_input: CapabilityPolicyEvaluationInput):
        captured["input"] = evaluation_input
        return original(evaluation_input)

    monkeypatch.setattr(capability_policy_asgi, "evaluate_capability_policy", spy)
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder({}),
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(adapter(_scope(), _receive_raises, _send_collector([])))

    assert set(events[0]) == SAFE_OBSERVABILITY_FIELDS
    assert not set(events[0]) & FORBIDDEN_EVENT_FIELDS
    assert "observability_event" not in {
        field.name for field in fields(CapabilityPolicyEvaluationInput)
    }
    assert isinstance(captured["input"], CapabilityPolicyEvaluationInput)


def test_observability_failure_does_not_change_deny_or_pass_through_outcomes() -> None:
    def failing_sink(_event: dict[str, Any]) -> None:
        raise RuntimeError("observability unavailable")

    deny_messages: list[dict[str, Any]] = []
    deny_adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder({}),
        runtime_posture="ios_external_beta_readonly",
        observability_sink=failing_sink,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )
    _run(deny_adapter(_scope(), _receive_raises, _send_collector(deny_messages)))
    assert deny_messages[0]["status"] == 403

    pass_messages: list[dict[str, Any]] = []
    downstream_state: dict[str, Any] = {}
    pass_adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture="canonical_production_web",
        observability_sink=failing_sink,
    )
    receive_probe = ReceiveProbe()
    _run(pass_adapter(_scope(), receive_probe, _send_collector(pass_messages)))
    _assert_receive_boundary_was_not_consumed(downstream_state, receive_probe)
    assert pass_messages[0]["status"] == 204


def test_beta_runtime_modules_are_not_imported_or_called() -> None:
    source_text = Path("backend/app/capability_policy_asgi.py").read_text().lower()

    assert "beta_policy" not in source_text
    assert "beta_route_registry" not in source_text
    assert "beta_route_dependencies" not in source_text
    assert "x-aveli-build-channel" not in source_text


def test_adapter_has_no_business_authority_decision_states() -> None:
    source_text = Path("backend/app/capability_policy_asgi.py").read_text()
    tree = ast.parse(source_text)
    response_body = DENIAL_RESPONSE_BODY.decode("utf-8").lower()

    string_literals = {
        node.value.lower()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    for forbidden in FORBIDDEN_DECISION_STATE_TERMS:
        assert forbidden not in string_literals
        assert forbidden not in response_body
    assert DENY == "deny"
