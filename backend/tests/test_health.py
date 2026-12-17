import time

import pytest
from httpx import ASGITransport, AsyncClient
from psycopg_pool import PoolTimeout

from app import auth as auth_module
from app import db as app_db
from app import main
from app.routes import auth as auth_routes


@pytest.mark.anyio("asyncio")
async def test_healthz(async_client):
    resp = await async_client.get("/healthz")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload.get("ok") is True


@pytest.mark.anyio("asyncio")
async def test_readyz(async_client):
    main._set_bootstrap_state(ready=True, phase="ready")
    resp = await async_client.get("/readyz")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload.get("database") == "ready"


@pytest.mark.anyio("asyncio")
async def test_readyz_returns_503_until_bootstrap_completes(async_client):
    main._set_bootstrap_state(ready=False, phase="baseline_runtime_verification")
    resp = await async_client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {
        "ok": False,
        "ready": False,
        "phase": "baseline_runtime_verification",
        "error": None,
        "details": {},
    }


@pytest.mark.anyio("asyncio")
async def test_readiness_middleware_allows_healthz_while_not_ready():
    main._set_bootstrap_state(ready=False, phase="database_pool_open")
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/healthz")
    finally:
        main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 200
    assert resp.json()["ok"] is True


@pytest.mark.anyio("asyncio")
async def test_readiness_middleware_allows_readyz_route_while_not_ready():
    main._set_bootstrap_state(
        ready=False,
        phase="database_pool_open",
        error="database pool open timed out after 10s",
        details={"baseline_state": "pending"},
    )
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/readyz")
    finally:
        main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 503
    assert resp.json() == {
        "ok": False,
        "ready": False,
        "phase": "database_pool_open",
        "error": "database pool open timed out after 10s",
        "details": {"baseline_state": "pending"},
    }


@pytest.mark.anyio("asyncio")
async def test_readiness_middleware_blocks_auth_login_before_ready(monkeypatch):
    called = False

    async def _fail_if_auth_route_executes(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("auth route executed before readiness")

    monkeypatch.setattr(
        auth_routes.models,
        "authenticate_user",
        _fail_if_auth_route_executes,
        raising=True,
    )
    main._set_bootstrap_state(ready=False, phase="database_pool_open")
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                "/auth/login",
                json={"email": "learner@example.com", "password": "Secret123!"},
            )
    finally:
        main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "Service not ready"}
    assert called is False


@pytest.mark.anyio("asyncio")
async def test_readiness_middleware_blocks_billing_before_route_logic():
    called = False

    async def _fail_if_auth_dependency_executes(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("billing auth dependency executed before readiness")

    main.app.dependency_overrides[auth_module.get_current_user] = (
        _fail_if_auth_dependency_executes
    )
    main._set_bootstrap_state(ready=False, phase="database_pool_open")
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                "/api/billing/create-subscription",
                json={"interval": "month"},
            )
    finally:
        main.app.dependency_overrides.pop(auth_module.get_current_user, None)
        main._set_bootstrap_state(ready=True, phase="ready")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "Service not ready"}
    assert called is False


@pytest.mark.anyio("asyncio")
async def test_readiness_middleware_allows_auth_login_after_ready(monkeypatch):
    async def _authenticate_user(email: str, password: str) -> str:
        return "00000000-0000-0000-0000-000000000001"

    async def _token_claims(user_id: str) -> dict[str, str]:
        return {"role": "learner"}

    async def _register_refresh_token(*args, **kwargs) -> None:
        return None

    async def _record_auth_event(*args, **kwargs) -> None:
        return None

    monkeypatch.setattr(
        auth_routes.models,
        "authenticate_user",
        _authenticate_user,
        raising=True,
    )
    monkeypatch.setattr(auth_routes, "_token_claims", _token_claims, raising=True)
    monkeypatch.setattr(
        auth_routes.models,
        "register_refresh_token",
        _register_refresh_token,
        raising=True,
    )
    monkeypatch.setattr(
        auth_routes,
        "_record_auth_event",
        _record_auth_event,
        raising=True,
    )
    main._set_bootstrap_state(ready=True, phase="ready")
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/auth/login",
            json={"email": "learner@example.com", "password": "Secret123!"},
        )

    assert resp.status_code == 200
    assert set(resp.json()) == {"access_token", "token_type", "refresh_token"}


@pytest.mark.anyio("asyncio")
async def test_readyz_handles_db_failure_after_bootstrap(async_client, monkeypatch):
    async def _broken_probe():
        raise RuntimeError("db down")

    main._set_bootstrap_state(ready=True, phase="ready")
    monkeypatch.setattr("app.main._readyz_database_probe", _broken_probe)
    resp = await async_client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "database unavailable"


@pytest.mark.anyio("asyncio")
async def test_readyz_stays_ready_when_request_pool_is_exhausted(
    async_client, monkeypatch
):
    def _exhausted_pool_connection(*args, **kwargs):
        raise PoolTimeout("request pool exhausted")

    main._set_bootstrap_state(ready=True, phase="ready")
    monkeypatch.setattr(app_db.pool, "connection", _exhausted_pool_connection)

    started = time.monotonic()
    resp = await async_client.get("/readyz")
    elapsed = time.monotonic() - started

    assert resp.status_code == 200
    assert resp.json()["database"] == "ready"
    # Probe budget (2s connect + 1s statement) must keep readiness well under
    # the 5s Fly health-check timeout even while the request pool is starved.
    assert elapsed < 4.0
