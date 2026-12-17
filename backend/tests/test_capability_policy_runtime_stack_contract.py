from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
import pytest

from app.capability_policy import PASS_THROUGH_NO_DECISION
from app.capability_policy_asgi import (
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    DENIAL_RESPONSE_BODY,
    DENIAL_RESPONSE_STATUS,
    CapabilityPolicyAsgiAdapter,
)
from app.middleware.request_context import RequestContextMiddleware


Message = dict[str, Any]
Scope = dict[str, Any]


class ReadinessLikeLayer:
    """Faithful test double for main.ReadinessMiddleware without mutating READY."""

    def __init__(self, app, *, ready: bool = True) -> None:
        self.app = app
        self.ready = ready

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope.get("type") == "http"
            and not self.ready
            and scope.get("path") not in {"/healthz", "/readyz"}
        ):
            await send(
                {
                    "type": "http.response.start",
                    "status": 503,
                    "headers": ((b"content-type", b"application/json"),),
                }
            )
            await send(
                {
                    "type": "http.response.body",
                    "body": b'{"detail":"Service not ready"}',
                }
            )
            return

        await self.app(scope, receive, send)


class RecordingCapabilityPolicyAsgiAdapter(CapabilityPolicyAsgiAdapter):
    seen_receives: list[Any] = []

    async def __call__(self, scope, receive, send) -> None:
        self.seen_receives.append(receive)
        await super().__call__(scope, receive, send)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _production_cors_configuration() -> tuple[type, dict[str, Any]]:
    from app.main import LoggedCORSMiddleware, app as production_app

    for middleware in production_app.user_middleware:
        if middleware.cls is LoggedCORSMiddleware:
            return LoggedCORSMiddleware, dict(middleware.kwargs)
    raise AssertionError("production CORS middleware configuration not found")


def _scope(
    *,
    method: str = "GET",
    path: str = "/entry-state",
    headers: tuple[tuple[bytes, bytes], ...] = (),
    scope_type: str = "http",
    query_string: bytes = b"",
) -> Scope:
    return {
        "type": scope_type,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "query_string": query_string,
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }


def _response_start(messages: list[Message]) -> Message:
    return next(message for message in messages if message["type"] == "http.response.start")


def _response_headers(messages: list[Message]) -> dict[bytes, bytes]:
    start = _response_start(messages)
    return {name.lower(): value for name, value in tuple(start.get("headers", ()))}


def _response_body(messages: list[Message]) -> bytes:
    return b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )


def _send_collector(messages: list[Message]):
    async def send(message: Message) -> None:
        messages.append(message)

    return send


async def _receive_empty() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


def _receive_raises_with_state() -> tuple[Any, dict[str, int]]:
    state = {"calls": 0}

    async def receive() -> Message:
        state["calls"] += 1
        raise AssertionError("runtime stack must not read the request body")

    return receive, state


def _chunked_receive(*chunks: bytes) -> tuple[Any, dict[str, int]]:
    messages = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]
    state = {"calls": 0}

    async def receive() -> Message:
        state["calls"] += 1
        if messages:
            return messages.pop(0)
        return {"type": "http.request", "body": b"", "more_body": False}

    return receive, state


async def _call_asgi(app, scope: Scope, receive) -> list[Message]:
    messages: list[Message] = []
    await app(scope, receive, _send_collector(messages))
    return messages


def _prepare_assets(tmp_path: Path) -> Path:
    assets_root = tmp_path / "assets"
    uploads_root = assets_root / "uploads"
    uploads_root.mkdir(parents=True, exist_ok=True)
    (uploads_root / "example.png").write_bytes(b"png-bytes")
    (assets_root / "index.txt").write_bytes(b"asset-index")
    return assets_root


def _build_real_middleware_test_app(
    tmp_path: Path,
    *,
    runtime_posture: str = "canonical_production_web",
    observability_sink=None,
    ready: bool = True,
    include_adapter: bool = True,
    adapter_class: type = CapabilityPolicyAsgiAdapter,
    adapter_mount_mode: str = CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
) -> FastAPI:
    app = FastAPI()
    app.state.downstream_receive = None

    app.mount("/assets", StaticFiles(directory=_prepare_assets(tmp_path)), name="assets")

    @app.get("/entry-state")
    async def entry_state():
        return Response(status_code=204)

    @app.patch("/profiles/me")
    async def patch_profile():
        return Response(status_code=204)

    @app.get("/metrics")
    async def metrics():
        return Response(
            content=b"metric_count 1\n",
            media_type="text/plain; version=0.0.4",
        )

    @app.get("/healthz")
    async def healthz():
        return Response(content=b"healthy", media_type="text/plain")

    @app.get("/readyz")
    async def readyz():
        if not ready:
            return Response(
                content=(
                    b'{"ok":false,"ready":false,"phase":"test_bootstrap",'
                    b'"error":null,"details":{}}'
                ),
                status_code=503,
                media_type="application/json",
            )
        return Response(content=b"ready", media_type="text/plain")

    @app.post("/api/stripe/webhook")
    async def stripe_webhook_like(request: Request):
        app.state.downstream_receive = request._receive
        return Response(
            content=await request.body(),
            media_type="application/octet-stream",
        )

    @app.put("/api/media-assets/{media_asset_id}/upload-bytes")
    async def upload_bytes_like(media_asset_id: str, request: Request):
        app.state.downstream_receive = request._receive
        chunks = [chunk async for chunk in request.stream()]
        return Response(
            content=b"".join(chunks),
            media_type="application/octet-stream",
        )

    @app.post("/receive-probe")
    async def receive_probe(request: Request):
        app.state.downstream_receive = request._receive
        await request.body()
        return Response(content=b"receive-probed")

    @app.get("/boom")
    async def boom():
        raise RuntimeError("downstream failure")

    # Starlette applies middleware in reverse registration order. The adapter is
    # added first so it is innermost, after RequestContextMiddleware and inside
    # CORS/Readiness: Readiness -> CORS -> RequestContext -> Adapter -> app.
    if include_adapter:
        app.add_middleware(
            adapter_class,
            runtime_posture=runtime_posture,
            observability_sink=observability_sink,
            mount_mode=adapter_mount_mode,
        )
    app.add_middleware(RequestContextMiddleware)
    cors_class, cors_kwargs = _production_cors_configuration()
    app.add_middleware(cors_class, **cors_kwargs)
    app.add_middleware(ReadinessLikeLayer, ready=ready)
    return app


def _build_real_asgi_stack(
    downstream_app,
    *,
    tmp_path: Path,
    runtime_posture: str = "canonical_production_web",
    observability_sink=None,
    ready: bool = True,
):
    app = CapabilityPolicyAsgiAdapter(
        downstream_app,
        runtime_posture=runtime_posture,
        observability_sink=observability_sink,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )
    app = RequestContextMiddleware(app)
    cors_class, cors_kwargs = _production_cors_configuration()
    app = cors_class(app, **cors_kwargs)
    app = ReadinessLikeLayer(app, ready=ready)
    return app


def _middleware_names(app: FastAPI) -> list[str]:
    return [getattr(middleware.cls, "__name__", str(middleware.cls)) for middleware in app.user_middleware]


def _status(messages: list[Message]) -> int:
    return int(_response_start(messages)["status"])


def test_production_app_still_has_no_capability_policy_middleware_mounted() -> None:
    from app.main import app

    middleware_names = _middleware_names(app)

    assert middleware_names == [
        "ReadinessMiddleware",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
    ]
    assert not {
        name
        for name in middleware_names
        if "Capability" in name or "Policy" in name or "Registry" in name
    }


def test_real_middleware_test_stack_models_intended_future_order(tmp_path: Path) -> None:
    app = _build_real_middleware_test_app(tmp_path)

    assert _middleware_names(app) == [
        "ReadinessLikeLayer",
        "LoggedCORSMiddleware",
        "RequestContextMiddleware",
        "CapabilityPolicyAsgiAdapter",
    ]


def test_denial_under_real_stack_does_not_read_body_or_call_route(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="PATCH",
                path="/profiles/me",
                headers=((b"origin", b"http://localhost:3000"),),
            ),
            receive,
        )
    )

    assert receive_state["calls"] == 0
    assert _status(messages) == DENIAL_RESPONSE_STATUS
    assert _response_body(messages) == DENIAL_RESPONSE_BODY
    assert events[0]["decision"] == "deny"


def test_adapter_adds_no_receive_wrapper_inside_real_request_context(
    tmp_path: Path,
) -> None:
    RecordingCapabilityPolicyAsgiAdapter.seen_receives = []
    app = _build_real_middleware_test_app(
        tmp_path,
        adapter_class=RecordingCapabilityPolicyAsgiAdapter,
    )
    receive, _receive_state = _chunked_receive(b"probe-body")

    messages = _run(
        _call_asgi(
            app,
            _scope(method="POST", path="/receive-probe"),
            receive,
        )
    )

    assert _status(messages) == 200
    assert _response_body(messages) == b"receive-probed"
    assert RecordingCapabilityPolicyAsgiAdapter.seen_receives
    assert app.state.downstream_receive is RecordingCapabilityPolicyAsgiAdapter.seen_receives[0]
    assert app.state.downstream_receive is not receive


def test_webhook_request_body_is_preserved_through_real_stack(tmp_path: Path) -> None:
    app = _build_real_middleware_test_app(tmp_path)
    body_chunks = (b"{", b'"event":true', b"}")
    receive, receive_state = _chunked_receive(*body_chunks)

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="POST",
                path="/api/stripe/webhook",
                headers=((b"content-type", b"application/json"),),
            ),
            receive,
        )
    )

    assert _status(messages) == 200
    assert _response_body(messages) == b"".join(body_chunks)
    assert receive_state["calls"] >= len(body_chunks)


def test_upload_stream_body_is_preserved_through_real_stack(tmp_path: Path) -> None:
    app = _build_real_middleware_test_app(tmp_path)
    body_chunks = (b"part-1", b"part-2")
    receive, receive_state = _chunked_receive(*body_chunks)

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="PUT",
                path="/api/media-assets/media-123/upload-bytes",
                headers=((b"content-type", b"application/octet-stream"),),
            ),
            receive,
        )
    )

    assert _status(messages) == 200
    assert _response_body(messages) == b"".join(body_chunks)
    assert receive_state["calls"] >= len(body_chunks)


def test_allowed_cors_preflight_is_handled_before_adapter(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="OPTIONS",
                path="/profiles/me",
                headers=(
                    (b"origin", b"http://localhost:3000"),
                    (b"access-control-request-method", b"PATCH"),
                    (b"access-control-request-headers", b"content-type,x-request-id"),
                ),
            ),
            receive,
        )
    )

    assert receive_state["calls"] == 0
    assert events == []
    assert _status(messages) == 200
    assert _response_body(messages) == b"OK"
    assert _response_headers(messages)[b"access-control-allow-origin"] == (
        b"http://localhost:3000"
    )


def test_disallowed_cors_preflight_is_handled_before_adapter(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="OPTIONS",
                path="/profiles/me",
                headers=(
                    (b"origin", b"https://evil.example"),
                    (b"access-control-request-method", b"PATCH"),
                ),
            ),
            receive,
        )
    )

    assert receive_state["calls"] == 0
    assert events == []
    assert _status(messages) == 400
    assert b"Disallowed CORS" in _response_body(messages)


def test_denied_response_gets_real_cors_headers_when_adapter_is_inside_cors(
    tmp_path: Path,
) -> None:
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
    )
    receive, _receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="PATCH",
                path="/profiles/me",
                headers=((b"origin", b"http://localhost:3000"),),
            ),
            receive,
        )
    )

    headers = _response_headers(messages)
    assert _status(messages) == 403
    assert headers[b"access-control-allow-origin"] == b"http://localhost:3000"
    assert headers[b"access-control-allow-credentials"] == b"true"
    assert headers[b"vary"] == b"Origin"


def test_real_request_context_generates_request_id_on_denied_response(
    tmp_path: Path,
) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, _receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(method="PATCH", path="/profiles/me"),
            receive,
        )
    )

    request_id = _response_headers(messages).get(b"x-request-id")
    assert request_id
    assert len(request_id) == 32
    assert events[0]["request_id"] is None
    assert events[0]["decision"] == "deny"


def test_real_request_context_preserves_incoming_request_id_on_denied_response(
    tmp_path: Path,
) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )
    receive, _receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="PATCH",
                path="/profiles/me",
                headers=((b"x-request-id", b"request-123"),),
            ),
            receive,
        )
    )

    assert _response_headers(messages)[b"x-request-id"] == b"request-123"
    assert events[0]["request_id"] == "request-123"
    assert events[0]["decision"] == "deny"


def test_request_id_and_beta_headers_do_not_drive_adapter_posture(
    tmp_path: Path,
) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="canonical_production_web",
        observability_sink=events.append,
    )

    messages = _run(
        _call_asgi(
            app,
            _scope(
                method="PATCH",
                path="/profiles/me",
                headers=(
                    (b"x-request-id", b"request-123"),
                    (b"x-aveli-build-channel", b"testflight_beta"),
                    (b"x-aveli-reviewer-mode", b"true"),
                ),
            ),
            _receive_empty,
        )
    )

    assert _status(messages) == 204
    assert events[0]["runtime_posture"] == "canonical_production_web"
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION


def test_readiness_like_outer_gate_preserves_health_and_readyz_behavior(
    tmp_path: Path,
) -> None:
    not_ready_app = _build_real_middleware_test_app(tmp_path, ready=False)

    readyz_messages = _run(
        _call_asgi(not_ready_app, _scope(path="/readyz"), _receive_empty)
    )
    assert _status(readyz_messages) == 503
    assert json.loads(_response_body(readyz_messages)) == {
        "ok": False,
        "ready": False,
        "phase": "test_bootstrap",
        "error": None,
        "details": {},
    }

    health_messages = _run(
        _call_asgi(not_ready_app, _scope(path="/healthz"), _receive_empty)
    )
    assert _status(health_messages) == 200
    assert _response_body(health_messages) == b"healthy"

    ready_app = _build_real_middleware_test_app(tmp_path, ready=True)
    ready_messages = _run(
        _call_asgi(ready_app, _scope(path="/readyz"), _receive_empty)
    )
    assert _status(ready_messages) == 200
    assert _response_body(ready_messages) == b"ready"


def test_metrics_passes_through_unchanged_under_canonical_and_reduced_postures(
    tmp_path: Path,
) -> None:
    for posture in ("canonical_production_web", "ios_external_beta_readonly"):
        events: list[dict[str, Any]] = []
        app = _build_real_middleware_test_app(
            tmp_path,
            runtime_posture=posture,
            observability_sink=events.append,
        )

        messages = _run(
            _call_asgi(app, _scope(path="/metrics"), _receive_empty)
        )

        headers = _response_headers(messages)
        assert _status(messages) == 200
        assert _response_body(messages) == b"metric_count 1\n"
        assert headers[b"content-type"].startswith(b"text/plain")
        assert events[0]["route_template"] == "/metrics"
        assert events[0]["decision"] == PASS_THROUGH_NO_DECISION


def test_real_staticfiles_behavior_is_unchanged_by_adapter(tmp_path: Path) -> None:
    cases = (
        ("GET", "/assets", ()),
        ("GET", "/assets/", ()),
        ("GET", "/assets/uploads/example.png", ()),
        ("HEAD", "/assets/uploads/example.png", ()),
        ("GET", "/assets/uploads/example.png", ((b"range", b"bytes=0-2"),)),
    )

    baseline = _build_real_middleware_test_app(tmp_path, include_adapter=False)
    with_adapter = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        include_adapter=True,
    )

    for method, path, headers in cases:
        baseline_messages = _run(
            _call_asgi(
                baseline,
                _scope(method=method, path=path, headers=headers),
                _receive_empty,
            )
        )
        adapter_messages = _run(
            _call_asgi(
                with_adapter,
                _scope(method=method, path=path, headers=headers),
                _receive_empty,
            )
        )

        assert _status(adapter_messages) == _status(baseline_messages)
        assert _response_body(adapter_messages) == _response_body(baseline_messages)
        assert _response_headers(adapter_messages).get(b"content-type") == (
            _response_headers(baseline_messages).get(b"content-type")
        )


def test_unknown_routes_keep_real_fastapi_404_shape(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=events.append,
    )

    messages = _run(
        _call_asgi(
            app,
            _scope(method="POST", path="/not-mounted"),
            _receive_empty,
        )
    )

    assert _status(messages) == 404
    assert json.loads(_response_body(messages)) == {"detail": "Not Found"}
    assert events[0]["route_template"] is None
    assert events[0]["reason_code"] == "capability_policy_unknown_route_no_decision"


def test_downstream_exception_propagates_through_real_stack(tmp_path: Path) -> None:
    app = _build_real_middleware_test_app(tmp_path)

    with pytest.raises(RuntimeError, match="downstream failure"):
        _run(_call_asgi(app, _scope(path="/boom"), _receive_empty))


def test_non_http_scopes_pass_through_real_middleware_chain(tmp_path: Path) -> None:
    downstream_state: dict[str, Any] = {}
    receive, receive_state = _receive_raises_with_state()

    async def terminal_app(scope, receive, send) -> None:
        downstream_state["scope"] = scope
        downstream_state["receive"] = receive

    stack = _build_real_asgi_stack(terminal_app, tmp_path=tmp_path)
    scope = _scope(scope_type="websocket", path="/ws")

    _run(stack(scope, receive, _send_collector([])))

    assert downstream_state["scope"] is scope
    assert callable(downstream_state["receive"])
    assert receive_state["calls"] == 0


def test_observability_failure_does_not_change_real_stack_outcomes(
    tmp_path: Path,
) -> None:
    def failing_sink(_event: dict[str, Any]) -> None:
        raise RuntimeError("telemetry unavailable")

    deny_app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
        observability_sink=failing_sink,
    )
    deny_receive, _deny_receive_state = _receive_raises_with_state()
    deny_messages = _run(
        _call_asgi(
            deny_app,
            _scope(method="PATCH", path="/profiles/me"),
            deny_receive,
        )
    )
    assert _status(deny_messages) == 403

    pass_app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="canonical_production_web",
        observability_sink=failing_sink,
    )
    pass_messages = _run(
        _call_asgi(pass_app, _scope(path="/entry-state"), _receive_empty)
    )
    assert _status(pass_messages) == 204


def test_beta_modules_are_not_imported_by_adapter() -> None:
    source_text = Path("backend/app/capability_policy_asgi.py").read_text()
    tree = ast.parse(source_text)
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_names.add(node.module)

    assert not {
        imported
        for imported in imported_names
        if imported
        in {
            "app.beta_policy",
            "app.beta_route_registry",
            "app.beta_route_dependencies",
            "backend.app.beta_policy",
            "backend.app.beta_route_registry",
            "backend.app.beta_route_dependencies",
        }
    }


def test_denial_body_remains_fixed_and_non_leaky_under_real_stack(
    tmp_path: Path,
) -> None:
    app = _build_real_middleware_test_app(
        tmp_path,
        runtime_posture="ios_external_beta_readonly",
    )
    receive, _receive_state = _receive_raises_with_state()

    messages = _run(
        _call_asgi(
            app,
            _scope(method="PATCH", path="/profiles/me"),
            receive,
        )
    )

    assert _status(messages) == 403
    assert _response_body(messages) == b'{"detail":"forbidden"}'
    body = _response_body(messages).decode("utf-8").lower()
    for forbidden in (
        "capabil",
        "risk",
        "contract",
        "provider",
        "account",
        "payment",
        "auth",
        "reason",
        "internal",
    ):
        assert forbidden not in body
    assert json.loads(_response_body(messages)) == {"detail": "forbidden"}
