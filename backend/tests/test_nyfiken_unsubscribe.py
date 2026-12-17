from __future__ import annotations

import asyncio
import importlib
import json
from uuid import uuid4

import pytest
import psycopg
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


class MemorySuppressionRepository:
    def __init__(self) -> None:
        self.links: dict[tuple[str, str], str] = {}
        self.suppressions: set[tuple[str, str]] = set()

    async def create_link(self, *, token_digest, address_digest, purpose):
        self.links[(token_digest, purpose)] = address_digest

    async def record_opt_out(self, *, token_digest, purpose):
        address_digest = self.links.get((token_digest, purpose))
        if address_digest is None:
            return False
        self.suppressions.add((address_digest, purpose))
        return True

    async def find_suppressed(self, *, address_digests, purpose):
        return frozenset(
            digest
            for digest in address_digests
            if (digest, purpose) in self.suppressions
        )


def _address() -> str:
    return f"nyfiken-{uuid4().hex}" + chr(64) + "example.invalid"


def _service(repository=None):
    module = importlib.import_module("app.services.nyfiken_unsubscribe_service")
    return module, module.NyfikenUnsubscribeService(
        repository=repository or MemorySuppressionRepository()
    )


@pytest.mark.anyio
async def test_opt_out_without_account_survives_service_reload_and_recomputation():
    repository = MemorySuppressionRepository()
    module, service = _service(repository)
    first, second = _address(), _address()
    link = await service.issue_link(first)
    assert await service.opt_out(link.token)
    assert await service.opt_out(link.token)
    reloaded = module.NyfikenUnsubscribeService(repository=repository)
    candidates = {str(uuid4()): first.upper(), str(uuid4()): second}
    assert await reloaded.suppressed_account_ids(candidates) == frozenset(
        [next(iter(candidates))]
    )
    with pytest.raises(module.NyfikenUnsubscribeError, match="RECIPIENT_SUPPRESSED"):
        await reloaded.require_eligible_recipient(first)
    await reloaded.require_eligible_recipient(second)


@pytest.mark.anyio
async def test_link_cannot_opt_out_other_recipient_or_reactivate_existing_opt_out():
    repository = MemorySuppressionRepository()
    _, service = _service(repository)
    first, second = _address(), _address()
    first_link = await service.issue_link(first)
    second_link = await service.issue_link(second)
    assert first_link.token != second_link.token
    assert await service.opt_out(first_link.token)
    assert not await service.is_suppressed(second)
    replacement_link = await service.issue_link(first)
    assert await service.is_suppressed(first)
    assert await service.opt_out(replacement_link.token)
    assert len(repository.suppressions) == 1
    assert all(len(digest) == 64 for digest, _ in repository.links)
    assert first not in repr(repository.links)
    assert first_link.token not in repr(repository.links)
    assert first_link.token not in repr(first_link)


@pytest.mark.anyio
async def test_invalid_token_does_not_change_suppression():
    repository = MemorySuppressionRepository()
    _, service = _service(repository)
    for invalid in ("", "short", "x" * 43, "x" * 1000, _address()):
        assert not await service.opt_out(invalid)
    assert repository.suppressions == set()


@pytest.mark.anyio
async def test_public_route_requires_explicit_action_and_does_not_echo_identity():
    _, service = _service()
    routes = importlib.import_module("app.routes.nyfiken_unsubscribe")
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_unsubscribe_service] = lambda: service
    address = _address()
    link = await service.issue_link(address)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        page = await client.get("/communication/nyfiken-unsubscribe")
        assert page.status_code == 200
        assert 'lang="sv"' in page.text
        assert "Avregistrera" in page.text
        assert "location.hash" in page.text
        assert "no-store" in page.headers["cache-control"]
        assert page.headers["referrer-policy"] == "no-referrer"
        assert not await service.is_suppressed(address)
        for _ in range(2):
            result = await client.post(
                "/communication/nyfiken-unsubscribe", json={"token": link.token}
            )
            assert result.status_code == 200
            assert "avregistrerad" in result.json()["message"]
            assert address not in result.text
            assert link.token not in result.text
        assert await service.is_suppressed(address)


@pytest.mark.anyio
async def test_public_route_rejects_forgery_extra_identity_and_oversized_body():
    _, service = _service()
    routes = importlib.import_module("app.routes.nyfiken_unsubscribe")
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_unsubscribe_service] = lambda: service
    first, second = _address(), _address()
    link = await service.issue_link(first)
    invalid_bodies = (
        {"token": "x" * 43},
        {"token": link.token, "address": second},
        {"token": "x" * 4096},
        {"token": [link.token]},
        {},
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for body in invalid_bodies:
            response = await client.post("/communication/nyfiken-unsubscribe", json=body)
            assert response.status_code == 400
            assert first not in response.text and second not in response.text
            assert link.token not in response.text
            assert json.dumps(body) not in response.text
        assert not await service.is_suppressed(first)
        assert not await service.is_suppressed(second)


@pytest.mark.anyio
async def test_storage_failure_is_visible_and_does_not_claim_opt_out():
    class UnavailableRepository(MemorySuppressionRepository):
        async def record_opt_out(self, **kwargs):
            raise RuntimeError("storage unavailable")

    _, service = _service(UnavailableRepository())
    routes = importlib.import_module("app.routes.nyfiken_unsubscribe")
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_unsubscribe_service] = lambda: service
    link = await service.issue_link(_address())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = await client.post(
            "/communication/nyfiken-unsubscribe", json={"token": link.token}
        )
    assert result.status_code == 503
    assert "Försök igen" in result.json()["message"]
    assert link.token not in result.text


@pytest.mark.anyio
async def test_database_durability_concurrent_repeat_and_mounted_public_route(async_client):
    from app.db import pool
    from app.services.nyfiken_unsubscribe_service import (
        PURPOSE,
        NyfikenUnsubscribeService,
        address_digest,
    )

    service = NyfikenUnsubscribeService()
    first, second = _address(), _address()
    first_link = await service.issue_link(first)
    second_link = await service.issue_link(second)
    page = await async_client.get("/communication/nyfiken-unsubscribe")
    assert page.status_code == 200
    response = await async_client.post(
        "/communication/nyfiken-unsubscribe", json={"token": first_link.token}
    )
    assert response.status_code == 200
    async with pool.connection() as conn:
        before = await (
            await conn.execute(
                "select opted_out_at, source_token_digest from "
                "app.nyfiken_winback_suppressions where address_digest=%s and purpose=%s",
                (address_digest(first), PURPOSE),
            )
        ).fetchone()
    assert before is not None
    assert all(await asyncio.gather(*(service.opt_out(first_link.token) for _ in range(8))))
    replacement = await service.issue_link(first)
    assert await service.opt_out(replacement.token)
    async with pool.connection() as conn:
        after = await (
            await conn.execute(
                "select opted_out_at, source_token_digest from "
                "app.nyfiken_winback_suppressions where address_digest=%s and purpose=%s",
                (address_digest(first), PURPOSE),
            )
        ).fetchall()
    assert after == [before]
    reloaded = NyfikenUnsubscribeService()
    included_id, suppressed_id = str(uuid4()), str(uuid4())
    assert await reloaded.suppressed_account_ids(
        {suppressed_id: first.upper(), included_id: second}
    ) == frozenset([suppressed_id])
    assert not await reloaded.is_suppressed(second)
    assert await reloaded.opt_out(second_link.token)


@pytest.mark.anyio
async def test_database_rejects_cross_address_source_and_public_table_access():
    import hashlib

    from app.db import pool
    from app.services.nyfiken_unsubscribe_service import (
        PURPOSE,
        NyfikenUnsubscribeService,
        address_digest,
    )

    service = NyfikenUnsubscribeService()
    first, second = _address(), _address()
    link = await service.issue_link(first)
    await service.issue_link(second)
    digest = hashlib.sha256(link.token.encode("ascii")).hexdigest()
    async with pool.connection() as conn:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            async with conn.transaction():
                await conn.execute(
                    "insert into app.nyfiken_winback_suppressions "
                    "(address_digest,purpose,source_token_digest) values(%s,%s,%s)",
                    (address_digest(second), PURPOSE, digest),
                )
        for table in (
            "nyfiken_winback_unsubscribe_links",
            "nyfiken_winback_suppressions",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                async with conn.transaction():
                    await conn.execute("set local role anon")
                    await conn.execute(f"select count(*) from app.{table}")
        with pytest.raises(psycopg.errors.RaiseException, match="NYFIKEN_UNSUBSCRIBE_IMMUTABLE"):
            async with conn.transaction():
                await conn.execute(
                    "update app.nyfiken_winback_unsubscribe_links "
                    "set address_digest=%s where token_digest=%s",
                    (address_digest(second), digest),
                )
    assert await service.opt_out(link.token)
    async with pool.connection() as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="NYFIKEN_UNSUBSCRIBE_IMMUTABLE"):
            async with conn.transaction():
                await conn.execute(
                    "delete from app.nyfiken_winback_suppressions where address_digest=%s",
                    (address_digest(first),),
                )
    assert await service.is_suppressed(first)
    assert not await service.is_suppressed(second)
