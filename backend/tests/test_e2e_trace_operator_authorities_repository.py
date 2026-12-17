from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from app.repositories import e2e_trace_operator_authorities as repo

pytestmark = pytest.mark.anyio("asyncio")


class _AsyncContext:
    def __init__(self, value: Any) -> None:
        self._value = value

    async def __aenter__(self) -> Any:
        return self._value

    async def __aexit__(self, *_args: object) -> bool:
        return False


class _FakeCursor:
    def __init__(self, *, row: dict[str, Any] | None = None) -> None:
        self.row = row
        self.query: str | None = None
        self.params: tuple[Any, ...] | None = None

    async def execute(self, query: str, params: tuple[Any, ...]) -> None:
        self.query = query
        self.params = params

    async def fetchone(self) -> dict[str, Any] | None:
        return self.row


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor
        self.committed = False

    def cursor(self, **_kwargs: Any) -> _AsyncContext:
        return _AsyncContext(self._cursor)

    async def commit(self) -> None:
        self.committed = True


class _FakePool:
    def __init__(self, cursor: _FakeCursor) -> None:
        self.connection_obj = _FakeConnection(cursor)

    def connection(self) -> _AsyncContext:
        return _AsyncContext(self.connection_obj)


async def _active_lookup(
    monkeypatch: pytest.MonkeyPatch,
    *,
    user_id: str,
    environment: str | None,
) -> tuple[dict[str, Any] | None, _FakeCursor]:
    row = {"id": str(uuid4()), "environment": "production"}
    cursor = _FakeCursor(row=row)
    monkeypatch.setattr(repo, "pool", _FakePool(cursor), raising=True)

    result = await repo.get_active_operator_authority_for_user(
        user_id,
        environment=environment,
    )

    assert cursor.query is not None
    assert cursor.params is not None
    return result, cursor


async def test_active_operator_lookup_without_environment_uses_any_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = str(uuid4())

    result, cursor = await _active_lookup(
        monkeypatch,
        user_id=user_id,
        environment=None,
    )

    assert result is not None
    assert result["environment"] == "production"
    assert "%s IS NULL" not in cursor.query
    assert "environment = %s" not in cursor.query
    assert cursor.params == (user_id, "e2e_trace_management")


async def test_active_operator_lookup_with_environment_requires_exact_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = str(uuid4())

    result, cursor = await _active_lookup(
        monkeypatch,
        user_id=user_id,
        environment=" Production ",
    )

    assert result is not None
    assert "AND environment = %s" in cursor.query
    assert "%s IS NULL" not in cursor.query
    assert cursor.params == (user_id, "e2e_trace_management", "production")


async def test_active_operator_lookup_keeps_scope_and_closed_state_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = str(uuid4())

    _result, cursor = await _active_lookup(
        monkeypatch,
        user_id=user_id,
        environment=None,
    )

    assert "AND scope = %s" in cursor.query
    assert "AND status = 'active'" in cursor.query
    assert "AND revoked_at IS NULL" in cursor.query
    assert "AND expires_at > now()" in cursor.query
    assert cursor.params == (user_id, "e2e_trace_management")


async def test_bind_operator_authority_sql_keeps_active_and_single_trace_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority_id = str(uuid4())
    trace_run_id = str(uuid4())
    row = {"id": authority_id, "bound_trace_run_id": trace_run_id}
    cursor = _FakeCursor(row=row)
    fake_pool = _FakePool(cursor)
    monkeypatch.setattr(repo, "pool", fake_pool, raising=True)

    result = await repo.bind_operator_authority_to_trace(
        authority_id=authority_id,
        trace_run_id=trace_run_id,
    )

    assert result == row
    assert fake_pool.connection_obj.committed is True
    assert cursor.query is not None
    assert cursor.params == (
        trace_run_id,
        authority_id,
        "e2e_trace_management",
        trace_run_id,
    )
    assert "AND scope = %s" in cursor.query
    assert "AND status = 'active'" in cursor.query
    assert "AND revoked_at IS NULL" in cursor.query
    assert "AND expires_at > now()" in cursor.query
    assert "bound_trace_run_id IS NULL" in cursor.query
    assert "OR bound_trace_run_id = %s::uuid" in cursor.query
