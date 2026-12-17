from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import importlib
import json
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

import backend.bootstrap.run_server as run_server_module
from app import main as app_main


def _load_run_server():
    return importlib.reload(run_server_module)


def test_mcp_gate_process_runs_with_passthrough_output(monkeypatch) -> None:
    recorded: dict[str, object] = {}

    def fake_run(command, *, cwd, check):
        recorded["command"] = command
        recorded["cwd"] = cwd
        recorded["check"] = check
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(app_main.sys, "platform", "win32")
    monkeypatch.setattr(app_main.subprocess, "run", fake_run)

    app_main._run_mcp_bootstrap_gate(("mcp:aveli-logs",))

    assert recorded == {
        "command": [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(app_main.MCP_BOOTSTRAP_GATE_PATH),
            "-RequiredCapability",
            "mcp:aveli-logs",
        ],
        "cwd": str(app_main.ROOT_DIR),
        "check": False,
    }


def test_mcp_gate_nonzero_exit_records_bootstrap_failure(monkeypatch) -> None:
    monkeypatch.setattr(app_main.sys, "platform", "win32")
    monkeypatch.setattr(
        app_main.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1),
    )

    with pytest.raises(RuntimeError) as exc:
        app_main._run_mcp_bootstrap_gate(("mcp:aveli-logs",))

    assert "exit code 1" in str(exc.value)


def test_mcp_gate_fails_on_non_windows_when_powershell_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(app_main.sys, "platform", "darwin")
    monkeypatch.setattr(app_main.shutil, "which", lambda _name: None)

    def fail_run(*_args, **_kwargs):
        raise AssertionError("subprocess.run should not be called")

    monkeypatch.setattr(app_main.subprocess, "run", fail_run)

    with pytest.raises(RuntimeError) as exc:
        app_main._run_mcp_bootstrap_gate(("mcp:aveli-logs",))

    assert "requires PowerShell" in str(exc.value)


def test_mcp_gate_uses_pwsh_on_non_windows(monkeypatch) -> None:
    recorded: dict[str, object] = {}

    def fake_run(command, *, cwd, check):
        recorded["command"] = command
        recorded["cwd"] = cwd
        recorded["check"] = check
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(app_main.sys, "platform", "darwin")
    monkeypatch.setattr(
        app_main.shutil,
        "which",
        lambda name: "/usr/local/bin/pwsh" if name == "pwsh" else None,
    )
    monkeypatch.setattr(app_main.subprocess, "run", fake_run)

    app_main._run_mcp_bootstrap_gate(("mcp:aveli-logs",))

    assert recorded == {
        "command": [
            "/usr/local/bin/pwsh",
            "-NoProfile",
            "-File",
            str(app_main.MCP_BOOTSTRAP_GATE_PATH),
            "-RequiredCapability",
            "mcp:aveli-logs",
        ],
        "cwd": str(app_main.ROOT_DIR),
        "check": False,
    }


def test_main_starts_uvicorn_without_pre_bind_checks(monkeypatch) -> None:
    run_server = _load_run_server()
    calls: list[tuple[str, object | None]] = []

    for key in ("APP_ENV", "ENVIRONMENT", "ENV", "FLY_APP_NAME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(run_server, "_port", lambda: 8080)
    monkeypatch.setattr(
        run_server,
        "_apply_windows_selector_policy",
        lambda: calls.append(("selector_policy", None)),
    )
    monkeypatch.setattr(
        run_server,
        "ensure_gate",
        lambda *args, **kwargs: calls.append(("preflight", (args, kwargs))),
    )
    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        SimpleNamespace(run=lambda *args, **kwargs: calls.append(("uvicorn", kwargs))),
    )

    run_server.main()

    assert [name for name, _ in calls] == ["preflight", "selector_policy", "uvicorn"]
    assert calls[0][1][0] == ("backend_startup",)
    assert calls[-1][1]["app_dir"] == str(run_server.BACKEND_DIR)
    assert calls[-1][1]["host"] == "0.0.0.0"
    assert calls[-1][1]["port"] == 8080
    assert calls[-1][1]["reload"] is False


def test_main_uses_production_startup_authority_gate(monkeypatch) -> None:
    run_server = _load_run_server()
    calls: list[tuple[str, object | None]] = []

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(run_server, "_port", lambda: 8080)
    monkeypatch.setattr(
        run_server,
        "_apply_windows_selector_policy",
        lambda: calls.append(("selector_policy", None)),
    )
    monkeypatch.setattr(
        run_server,
        "ensure_gate",
        lambda *args, **kwargs: calls.append(("preflight", (args, kwargs))),
    )
    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        SimpleNamespace(run=lambda *args, **kwargs: calls.append(("uvicorn", kwargs))),
    )

    run_server.main()

    gate_args, gate_kwargs = calls[0][1]
    live_options = gate_kwargs["live_options"]
    assert gate_args == ("production_backend_startup",)
    assert live_options.allow_live_readonly is True
    assert live_options.live_authorities == ("startup_database",)
    assert live_options.target == "production"
    assert live_options.expected_fly_app == "aveli"
    assert [name for name, _ in calls] == ["preflight", "selector_policy", "uvicorn"]


def test_main_uses_staging_startup_authority_gate(monkeypatch) -> None:
    run_server = _load_run_server()
    calls: list[tuple[str, object | None]] = []

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("FLY_APP_NAME", "aveli-apple-sandbox")
    monkeypatch.setenv("SUPABASE_PROJECT_REF", "stage-ref")
    monkeypatch.setattr(run_server, "_port", lambda: 8080)
    monkeypatch.setattr(
        run_server,
        "_apply_windows_selector_policy",
        lambda: calls.append(("selector_policy", None)),
    )
    monkeypatch.setattr(
        run_server,
        "ensure_gate",
        lambda *args, **kwargs: calls.append(("preflight", (args, kwargs))),
    )
    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        SimpleNamespace(run=lambda *args, **kwargs: calls.append(("uvicorn", kwargs))),
    )

    run_server.main()

    gate_args, gate_kwargs = calls[0][1]
    live_options = gate_kwargs["live_options"]
    assert gate_args == ("staging_backend_startup",)
    assert live_options.allow_live_readonly is True
    assert live_options.live_authorities == ("startup_database",)
    assert live_options.target == "staging"
    assert live_options.expected_fly_app == "aveli-apple-sandbox"
    assert live_options.expected_supabase_project_ref == "stage-ref"
    assert [name for name, _ in calls] == ["preflight", "selector_policy", "uvicorn"]


@pytest.mark.anyio("asyncio")
async def test_run_bootstrap_checks_executes_deferred_gates(monkeypatch) -> None:
    calls: list[str] = []

    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("AVELI_REQUIRES_CAPABILITIES", "mcp:aveli-logs")
    monkeypatch.setattr(
        app_main,
        "_run_mcp_bootstrap_gate",
        lambda capabilities: calls.append(f"mcp_gate:{capabilities[0]}"),
    )
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: calls.append("runtime_gate"),
    )
    monkeypatch.setattr(
        app_main,
        "validate_special_offer_composition_assets",
        lambda: calls.append("composition_assets"),
    )

    def fake_verify_v2_runtime(*, connect_timeout, connect_options, progress):
        calls.append("baseline_verify")
        assert connect_timeout == app_main.BASELINE_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS
        assert "statement_timeout" in connect_options
        progress("runtime_verify.schema.readonly_verify.start", None)
        progress("runtime_verify.schema.readonly_verify.complete", 0.123)
        return {
            "mode": "runtime",
            "profile": "local_dev",
            "state": "verified",
            "timeout_guc_proof": {
                "checked": True,
                "startup_options_effective": True,
                "session_fallback_applied": False,
                "expected_ms": {"statement_timeout": 15000},
            },
            "schema_hash": "hash123",
        }

    async def fake_pool_open(*args, **kwargs):
        calls.append("pool_open")

    async def fake_start_workers():
        calls.append("workers_start")
        return []

    from app.routes import seller_directory
    from app.services import practice_report_retention

    @asynccontextmanager
    async def fake_connection():
        yield object()

    monkeypatch.setattr(
        practice_report_retention,
        "require_practice_terms_erasure_ready",
        AsyncMock(side_effect=lambda conn: calls.append("terms_erasure")),
    )
    for flag in ("MEMBER_READ_LIT", "MEMBER_WRITE_LIT", "PRIVACY_WITHDRAW_LIT"):
        monkeypatch.setattr(seller_directory, flag, False)
    monkeypatch.setattr(
        app_main.live_conversation_backplane,
        "start_backplane",
        AsyncMock(side_effect=lambda: calls.append("backplane")),
    )
    for name in (
        "practice_response_worker",
        "practice_report_purge_worker",
        "seller_listing_lifecycle_worker",
        "pro_activation_consumer",
        "connect_worker",
    ):
        monkeypatch.setattr(
            getattr(app_main, name),
            "start_worker",
            AsyncMock(
                side_effect=lambda *, verification_mode, label=name: calls.append(label)
            ),
        )
    monkeypatch.setattr(app_main, "verify_v2_runtime", fake_verify_v2_runtime)
    monkeypatch.setattr(
        app_main,
        "pool",
        SimpleNamespace(closed=True, open=fake_pool_open, connection=fake_connection),
    )
    monkeypatch.setattr(app_main, "_start_local_background_workers", fake_start_workers)

    app_main._set_bootstrap_state(ready=False, phase="not_started")
    await app_main.run_bootstrap_checks()

    assert calls == [
        "mcp_gate:mcp:aveli-logs",
        "runtime_gate",
        "composition_assets",
        "baseline_verify",
        "pool_open",
        "terms_erasure",
        "backplane",
        "practice_response_worker",
        "practice_report_purge_worker",
        "seller_listing_lifecycle_worker",
        "pro_activation_consumer",
        "connect_worker",
        "workers_start",
    ]
    assert app_main.READY is True
    assert app_main.BOOTSTRAP_PHASE == "ready"
    assert app_main.BOOTSTRAP_DETAILS["schema_hash"] == "hash123"
    assert (
        app_main.BOOTSTRAP_DETAILS["runtime_verification"][
            "last_runtime_verify_step"
        ]
        == "runtime_verify.schema.readonly_verify.complete"
    )
    assert (
        app_main.BOOTSTRAP_DETAILS["runtime_verification"]["runtime_verify_status"]
        == "verified"
    )


@pytest.mark.anyio("asyncio")
async def test_ordinary_bootstrap_skips_mcp_when_capability_is_not_declared(
    monkeypatch,
) -> None:
    monkeypatch.setenv("AVELI_REQUIRES_CAPABILITIES", "")
    monkeypatch.setattr(
        app_main,
        "_run_mcp_bootstrap_gate",
        lambda _capabilities: pytest.fail("MCP gate must not run"),
    )
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: (_ for _ in ()).throw(RuntimeError("stop after MCP decision")),
    )

    with pytest.raises(RuntimeError, match="stop after MCP decision"):
        await app_main.run_bootstrap_checks()


def test_app_runtime_idle_transaction_timeout_exceeds_wall_timeout() -> None:
    assert (
        app_main.BASELINE_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS
        > app_main.BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS * 1_000
    )


@pytest.mark.anyio("asyncio")
async def test_run_bootstrap_checks_baseline_runtime_verification_timeout_fails_loud(
    monkeypatch,
) -> None:
    """REGRESSION GUARD: a stalled verification fails readiness and terminates."""
    calls: list[str] = []

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(app_main, "BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: calls.append("runtime_gate"),
    )
    monkeypatch.setattr(
        app_main,
        "validate_special_offer_composition_assets",
        lambda: calls.append("composition_assets"),
    )

    def fake_verify_v2_runtime(*, connect_timeout, connect_options, progress):
        calls.append("baseline_verify")
        progress("runtime_verify.database.connect.start", None)

    original_to_thread = asyncio.to_thread

    async def stalled_verification_bridge(func, /, *args, **kwargs):
        if func is fake_verify_v2_runtime:
            func(*args, **kwargs)
            # Test the timeout, not whether the OS starts a worker thread in
            # 10 ms. The real wait_for still cancels this stalled operation.
            await asyncio.Event().wait()
        return await original_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(app_main.asyncio, "to_thread", stalled_verification_bridge)

    async def fail_if_pool_opens(*args, **kwargs):
        calls.append("pool_open")
        raise AssertionError("pool should not open after runtime verification timeout")

    monkeypatch.setattr(app_main, "verify_v2_runtime", fake_verify_v2_runtime)
    monkeypatch.setattr(
        app_main,
        "pool",
        SimpleNamespace(closed=True, open=fail_if_pool_opens),
    )

    app_main._set_bootstrap_state(ready=True, phase="ready")
    exit_codes: list[int] = []
    monkeypatch.setattr(app_main.os, "_exit", lambda code: exit_codes.append(code))
    bootstrap_task = asyncio.create_task(app_main.run_bootstrap_checks())
    with pytest.raises(
        RuntimeError,
        match="baseline runtime verification timed out after 0.01s",
    ):
        await bootstrap_task

    app_main._terminate_process_on_bootstrap_failure(bootstrap_task)
    assert exit_codes == [1]

    assert calls == ["runtime_gate", "composition_assets", "baseline_verify"]
    assert app_main.READY is False
    assert app_main.BOOTSTRAP_PHASE == "failed"
    assert app_main.BOOTSTRAP_ERROR == (
        "baseline runtime verification timed out after 0.01s"
    )

    transport = ASGITransport(app=app_main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/readyz")
    finally:
        app_main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 503
    payload = resp.json()
    assert payload["phase"] == "failed"
    assert payload["error"] == "baseline runtime verification timed out after 0.01s"


@pytest.mark.anyio("asyncio")
async def test_run_bootstrap_checks_baseline_runtime_verification_exception_fails_loud(
    monkeypatch,
) -> None:
    calls: list[str] = []

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: calls.append("runtime_gate"),
    )
    monkeypatch.setattr(
        app_main,
        "validate_special_offer_composition_assets",
        lambda: calls.append("composition_assets"),
    )

    def fake_verify_v2_runtime(*, connect_timeout, connect_options, progress):
        calls.append("baseline_verify")
        progress("runtime_verify.schema.readonly_verify.start", None)
        raise RuntimeError("db unavailable password=supersecret")

    async def fail_if_pool_opens(*args, **kwargs):
        calls.append("pool_open")
        raise AssertionError("pool should not open after runtime verification failure")

    monkeypatch.setattr(app_main, "verify_v2_runtime", fake_verify_v2_runtime)
    monkeypatch.setattr(
        app_main,
        "pool",
        SimpleNamespace(closed=True, open=fail_if_pool_opens),
    )

    app_main._set_bootstrap_state(ready=True, phase="ready")
    with pytest.raises(
        RuntimeError,
        match="RuntimeError: db unavailable password=<redacted>",
    ):
        await app_main.run_bootstrap_checks()

    assert calls == ["runtime_gate", "composition_assets", "baseline_verify"]
    assert app_main.READY is False
    assert app_main.BOOTSTRAP_PHASE == "failed"
    assert app_main.BOOTSTRAP_ERROR == (
        "RuntimeError: db unavailable password=<redacted>"
    )

    transport = ASGITransport(app=app_main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/readyz")
    finally:
        app_main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 503
    payload = resp.json()
    assert payload["phase"] == "failed"
    assert payload["error"] == "RuntimeError: db unavailable password=<redacted>"


@pytest.mark.anyio("asyncio")
async def test_run_bootstrap_checks_records_failure(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: (_ for _ in ()).throw(RuntimeError("db unavailable")),
    )

    app_main._set_bootstrap_state(ready=True, phase="ready")
    with pytest.raises(RuntimeError, match="db unavailable"):
        await app_main.run_bootstrap_checks()

    assert app_main.READY is False
    assert app_main.BOOTSTRAP_PHASE == "failed"
    assert app_main.BOOTSTRAP_ERROR == "db unavailable"


@pytest.mark.anyio("asyncio")
async def test_run_bootstrap_checks_times_out_pool_open(monkeypatch) -> None:
    calls: list[str] = []

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(app_main, "DB_POOL_OPEN_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(
        app_main,
        "ensure_runtime_execution_ready",
        lambda: calls.append("runtime_gate"),
    )
    monkeypatch.setattr(
        app_main,
        "validate_special_offer_composition_assets",
        lambda: calls.append("composition_assets"),
    )

    def fake_verify_v2_runtime(*, connect_timeout, connect_options, progress):
        calls.append("baseline_verify")
        return {
            "mode": "runtime",
            "profile": "hosted_supabase",
            "state": "verified",
            "timeout_guc_proof": {
                "checked": True,
                "startup_options_effective": True,
                "session_fallback_applied": False,
                "expected_ms": {"statement_timeout": 15000},
            },
            "schema_hash": "hash123",
        }

    async def fake_pool_open(*args, **kwargs):
        calls.append("pool_open")
        await asyncio.sleep(3600)

    async def fail_if_workers_start():
        calls.append("workers_start")
        raise AssertionError("workers should not start after pool timeout")

    monkeypatch.setattr(app_main, "verify_v2_runtime", fake_verify_v2_runtime)
    monkeypatch.setattr(
        app_main,
        "pool",
        SimpleNamespace(closed=True, open=fake_pool_open),
    )
    monkeypatch.setattr(app_main, "_start_local_background_workers", fail_if_workers_start)

    app_main._set_bootstrap_state(ready=True, phase="ready")
    with pytest.raises(TimeoutError, match="database pool open timed out after 0.01s"):
        await app_main.run_bootstrap_checks()

    assert calls == [
        "runtime_gate",
        "composition_assets",
        "baseline_verify",
        "pool_open",
    ]
    assert app_main.READY is False
    assert app_main.BOOTSTRAP_PHASE == "failed"
    assert app_main.BOOTSTRAP_ERROR == "database pool open timed out after 0.01s"


@pytest.mark.anyio("asyncio")
async def test_bootstrap_task_failure_terminates_process(monkeypatch) -> None:
    exit_codes: list[int] = []

    async def failed_bootstrap() -> None:
        raise RuntimeError("pool open failed")

    def fake_exit(code: int) -> None:
        exit_codes.append(code)

    monkeypatch.setattr(app_main.os, "_exit", fake_exit)

    task = asyncio.create_task(failed_bootstrap())
    await asyncio.sleep(0)

    assert task.done()
    app_main._terminate_process_on_bootstrap_failure(task)

    assert exit_codes == [1]


def _local_process_profile(monkeypatch):
    for name in (
        "ENVIRONMENT",
        "ENV",
        "FLY_APP_NAME",
        "FLY_MACHINE_ID",
        "K_SERVICE",
        "AWS_EXECUTION_ENV",
        "DYNO",
        "AVELI_SETTINGS_ENV_FILE_PROFILE",
        "SUPABASE_DB_URL",
        "AVELI_TEST_DATABASE_URL",
        *app_main._WORKER_PIPE_KEYS,
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in {
        "APP_ENV": "local",
        "AVELI_ENV_SOURCE_AUTHORITY": "process",
        "BASELINE_MODE": "V2",
        "BASELINE_PROFILE": "local_dev",
        "DATABASE_URL": "postgresql://test@127.0.0.1:1/test",
        "AVELI_LOCAL_VERIFY_BIND": "127.0.0.1",
    }.items():
        monkeypatch.setenv(name, value)


def _declare_pipe(monkeypatch, fd):
    st = os.fstat(fd)
    monkeypatch.setattr(
        sys.modules["__main__"],
        "__spec__",
        SimpleNamespace(name="backend.bootstrap.run_server"),
    )
    monkeypatch.setenv("AVELI_LOCAL_WORKER_PIPE_FD", str(fd))
    monkeypatch.setenv("AVELI_LOCAL_WORKER_PIPE_ID", f"{st.st_dev}:{st.st_ino}")
    monkeypatch.setenv("AVELI_LOCAL_WORKER_PARENT_PID", str(os.getppid()))
    monkeypatch.setenv("AVELI_LOCAL_WORKER_RUN_ID", "0a" * 16)


@pytest.fixture
def local_pipe(monkeypatch):
    _local_process_profile(monkeypatch)
    read_fd, write_fd = os.pipe()
    # Model the single write end deliberately inherited by the canonical child.
    os.set_inheritable(write_fd, True)
    _declare_pipe(monkeypatch, write_fd)
    try:
        yield read_fd, write_fd
    finally:
        os.close(read_fd)
        with suppress(OSError):
            os.close(write_fd)


def test_local_loopback_uses_ordinary_startup_gate(monkeypatch):
    _local_process_profile(monkeypatch)
    calls = []
    monkeypatch.setattr(
        run_server_module,
        "ensure_gate",
        lambda gate, **opts: calls.append((gate, opts)),
    )
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **opts: calls.append((app, opts)))
    run_server_module.main()
    assert [name for name, _ in calls] == ["backend_startup", "app.main:app"]
    assert calls[0][1]["required_capabilities"] == (
        "local:database",
        "local:backend-runtime",
    )
    assert calls[1][1]["host"] == "127.0.0.1" and calls[1][1]["reload"] is False


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("AVELI_LOCAL_VERIFY_BIND", "0.0.0.0"),
        ("AVELI_LOCAL_VERIFY_BIND", "localhost"),
        ("APP_ENV", "staging"),
        ("APP_ENV", "production"),
        ("ENVIRONMENT", "production"),
        ("AVELI_ENV_SOURCE_AUTHORITY", ""),
        ("BASELINE_PROFILE", "production"),
        ("FLY_APP_NAME", "synthetic"),
        ("K_SERVICE", "synthetic"),
        ("AVELI_SETTINGS_ENV_FILE_PROFILE", "backend-local"),
        ("DATABASE_URL", "postgresql://test@example.invalid/test"),
        ("DATABASE_URL", "postgresql://test@127.0.0.1/test?host=example.invalid"),
        ("SUPABASE_DB_URL", "postgresql://test@example.invalid/test"),
    ],
)
def test_local_loopback_rejects_incompatible_profile(monkeypatch, key, value):
    _local_process_profile(monkeypatch)
    monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit, match="verification profile rejected"):
        run_server_module.main()


def test_local_worker_observation_off_by_default(monkeypatch):
    _local_process_profile(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(
            app_main.os, "fstat", lambda _: pytest.fail("unexpected descriptor access")
        )
        assert app_main._open_local_worker_observation() is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("AVELI_LOCAL_VERIFY_BIND", None),
        ("AVELI_LOCAL_WORKER_PARENT_PID", "0"),
        ("AVELI_LOCAL_WORKER_PIPE_ID", "stale"),
        ("AVELI_LOCAL_WORKER_RUN_ID", "invalid"),
        ("AVELI_LOCAL_WORKER_PIPE_FD", "1"),
        ("AVELI_LOCAL_WORKER_PIPE_FD", None),
    ],
)
def test_local_worker_observation_rejects_bad_binding(
    local_pipe, monkeypatch, key, value
):
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit, match="arbetarobservationen avvisades"):
        app_main._open_local_worker_observation()


def test_local_worker_observation_requires_canonical_child(local_pipe, monkeypatch):
    monkeypatch.setattr(sys.modules["__main__"], "__spec__", None)
    with pytest.raises(SystemExit, match="arbetarobservationen avvisades"):
        app_main._open_local_worker_observation()


def test_local_worker_observation_rejects_wrong_descriptor(
    local_pipe, tmp_path, monkeypatch
):
    from socket import socketpair

    read_end, write_end = local_pipe
    first, second = socketpair()
    with (tmp_path / "destination").open("wb") as file, first as unused_socket, second:
        fifo = tmp_path / "fifo"
        os.mkfifo(fifo)
        rd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        wr = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        try:
            for fd in (read_end, file.fileno(), unused_socket.fileno(), wr):
                os.set_inheritable(fd, True)
                _declare_pipe(monkeypatch, fd)
                with pytest.raises(SystemExit, match="arbetarobservationen avvisades"):
                    app_main._open_local_worker_observation()
            _declare_pipe(monkeypatch, write_end)
            os.set_inheritable(write_end, False)
            with pytest.raises(SystemExit, match="arbetarobservationen avvisades"):
                app_main._open_local_worker_observation()
        finally:
            os.close(rd)
            os.close(wr)


def _private_test_health():
    return {
        "worker_health": {
            name: {
                "status": "ok",
                "worker_running": True,
                "last_error": "private test marker",
            }
            for name in app_main.LOCAL_OBSERVED_WORKERS
        },
        "other": "unrelated metadata",
    }


def test_local_worker_observation_after_bootstrap_one_private_frame(
    local_pipe, monkeypatch, tmp_path
):
    from app.services import (
        logs_observability,
        live_conversation_moderation_delivery_service,
    )

    read_fd, write_fd = local_pipe
    os.set_blocking(read_fd, False)
    monkeypatch.setattr(app_main, "UPLOADS_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(app_main.settings, "media_root", tmp_path / "media")
    monkeypatch.setattr(app_main, "backend_test_process_active", lambda: True)
    monkeypatch.setattr(app_main, "pool", SimpleNamespace(closed=True))
    monkeypatch.setattr(app_main, "_STARTED_WORKERS", [])
    monkeypatch.setattr(app_main, "READY", False)
    monkeypatch.setattr(
        app_main.learner_replay_surface_service,
        "install_delivery_provider",
        lambda provider: None,
    )
    monkeypatch.setattr(
        app_main.learner_replay_delivery_composition,
        "build_learner_replay_delivery_provider",
        lambda: None,
    )
    monkeypatch.setattr(app_main, "_stop_local_background_workers", AsyncMock())
    for name in (
        "connect_worker",
        "pro_activation_consumer",
        "seller_listing_lifecycle_worker",
        "practice_report_purge_worker",
        "practice_response_worker",
    ):
        monkeypatch.setattr(getattr(app_main, name), "stop_worker", AsyncMock())
    monkeypatch.setattr(
        app_main.live_conversation_backplane, "stop_backplane", AsyncMock()
    )
    monkeypatch.setattr(
        live_conversation_moderation_delivery_service,
        "drain_pending_moderation_deliveries",
        AsyncMock(),
    )

    async def scenario():
        bootstrap_can_finish = asyncio.Event()
        observed = asyncio.Event()

        async def fake_bootstrap():
            await bootstrap_can_finish.wait()
            app_main._set_bootstrap_state(ready=True, phase="ready")

        async def metrics():
            assert app_main.READY and app_main._BOOTSTRAP_TASK.done()
            observed.set()
            return _private_test_health()

        monkeypatch.setattr(app_main, "run_bootstrap_checks", fake_bootstrap)
        collector = AsyncMock(side_effect=metrics)
        monkeypatch.setattr(logs_observability, "get_worker_health", collector)
        started = time.time_ns()
        async with app_main.lifespan(app_main.app):
            await asyncio.sleep(0)
            assert not collector.called and os.get_inheritable(write_fd) is False
            assert app_main._open_local_worker_observation() is None
            with pytest.raises(BlockingIOError):
                os.read(read_fd, 512)
            bootstrap_can_finish.set()
            await asyncio.wait_for(observed.wait(), 1)
            raw = os.read(read_fd, 513)
            assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and len(raw) <= 512
            assert os.read(read_fd, 1) == b""
            frame = json.loads(raw)
            assert set(frame) == {"pid", "run_id", "observed_at_ns", "workers"}
            assert frame["pid"] == os.getpid() and frame["run_id"] == "0a" * 16
            assert started <= frame["observed_at_ns"] <= time.time_ns()
            assert frame["workers"] == {
                k: {"running": True, "status": "ok"}
                for k in app_main.LOCAL_OBSERVED_WORKERS
            }
            collector.assert_awaited_once()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "failure",
    ["bootstrap", "not_ready", "changed_parent", "metrics", "bad_status", "cancel"],
)
def test_local_worker_observation_closes_without_valid_evidence(
    local_pipe, monkeypatch, failure
):
    from app.services import logs_observability

    read_fd, _ = local_pipe
    observation = app_main._open_local_worker_observation()
    monkeypatch.setattr(app_main, "READY", failure != "not_ready")

    async def scenario():
        future = asyncio.get_running_loop().create_future()

        async def snapshot():
            if failure == "metrics":
                raise ValueError("private marker")
            health = _private_test_health()
            if failure == "bad_status":
                health["worker_health"]["notifications_dispatcher"]["status"] = (
                    "private marker"
                )
            if failure == "changed_parent":
                monkeypatch.setattr(os, "getppid", lambda: 0)
            return health

        call = AsyncMock(side_effect=snapshot)
        monkeypatch.setattr(logs_observability, "get_worker_health", call)
        observer = asyncio.create_task(
            app_main._observe_workers_after_bootstrap(future, observation)
        )
        await asyncio.sleep(0)
        if failure == "cancel":
            observer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await observer
            assert not future.cancelled()
            future.cancel()
        else:
            if failure == "bootstrap":
                future.set_exception(ValueError("failed bootstrap"))
            else:
                future.set_result(None)
            await observer
        if failure in ("bootstrap", "not_ready", "cancel"):
            call.assert_not_awaited()
        assert observation.stream.closed and os.read(read_fd, 512) == b""

    asyncio.run(scenario())


def test_local_worker_observation_rejects_stdio_alias(local_pipe, monkeypatch):
    _, fd = local_pipe
    actual_fstat = os.fstat
    monkeypatch.setattr(
        os, "fstat", lambda other: actual_fstat(fd if other == 2 else other)
    )
    with pytest.raises(SystemExit, match="arbetarobservationen avvisades"):
        app_main._open_local_worker_observation()
