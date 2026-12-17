import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app, fastapi_app


pytestmark = pytest.mark.anyio("asyncio")

_ALLOWED_ORIGIN = settings.cors_allow_origins[0]


def _cors_header_values(response, header_name: str) -> set[str]:
    raw = response.headers.get(header_name, "")
    return {value.strip().lower() for value in raw.split(",") if value.strip()}


async def test_cors_exposes_observability_headers_to_browser_clients():
    async def etag_response(response: Response):
        response.headers["ETag"] = '"cors-test-etag"'
        return {"ok": True}

    original_routes = list(fastapi_app.router.routes)
    fastapi_app.add_api_route(
        "/__tests__/cors-etag",
        etag_response,
        methods=["GET"],
        include_in_schema=False,
    )

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get(
                "/__tests__/cors-etag",
                headers={"Origin": _ALLOWED_ORIGIN},
            )
    finally:
        fastapi_app.router.routes[:] = original_routes
        fastapi_app.openapi_schema = None

    assert response.status_code == 200
    assert response.headers.get("etag") == '"cors-test-etag"'
    assert response.headers.get("access-control-allow-origin") == _ALLOWED_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    exposed_headers = _cors_header_values(response, "access-control-expose-headers")
    assert {
        "etag",
        "x-request-id",
        "x-aveli-backend-duration-ms",
        "x-aveli-payload-bytes",
    }.issubset(exposed_headers)


async def test_cors_header_present_on_error():
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/non-existent-route",
            headers={"Origin": _ALLOWED_ORIGIN},
        )

    assert response.status_code == 404
    assert response.headers.get("access-control-allow-origin") == _ALLOWED_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert response.headers.get("access-control-allow-methods")
    assert response.headers.get("access-control-allow-headers")


async def test_cors_header_present_on_unauthorized_response():
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/courses/me",
            headers={"Origin": _ALLOWED_ORIGIN},
        )

    assert response.status_code == 401
    assert response.headers.get("access-control-allow-origin") == _ALLOWED_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert response.headers.get("access-control-allow-methods")
    assert response.headers.get("access-control-allow-headers")


async def test_cors_header_present_on_internal_server_error():
    async def explode():
        raise RuntimeError("boom")

    original_routes = list(fastapi_app.router.routes)
    fastapi_app.add_api_route(
        "/__tests__/cors-boom",
        explode,
        methods=["GET"],
        include_in_schema=False,
    )

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get(
                "/__tests__/cors-boom",
                headers={"Origin": _ALLOWED_ORIGIN},
            )
    finally:
        fastapi_app.router.routes[:] = original_routes
        fastapi_app.openapi_schema = None

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == _ALLOWED_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert response.headers.get("access-control-allow-methods")
    assert response.headers.get("access-control-allow-headers")
