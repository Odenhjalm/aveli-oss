from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from ..config import settings
from ..services import logs_observability

router = APIRouter()

_DEFAULT_PROTOCOL_VERSION = "2025-11-25"
_FALLBACK_PROTOCOL_VERSION = "2025-03-26"
_PROTOCOL_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_ALLOWED_WINDOWS = ["1h", "6h", "24h", "7d"]
_TOOL_DEFINITIONS = [
    {
        "name": "get_recent_errors",
        "description": (
            "Return a bounded list of the most recent backend errors across logs and durable failure tables."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_media_failures",
        "description": (
            "Return normalized media pipeline failures from media assets, resolution telemetry, and related log events."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {
                    "type": "string",
                    "description": "Optional media asset UUID to scope the failure view.",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_cleanup_activity",
        "description": (
            "Return recent cleanup activity from the in-memory observability buffer for a bounded time window."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "window": {
                    "type": "string",
                    "enum": _ALLOWED_WINDOWS,
                    "default": "24h",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_worker_health",
        "description": (
            "Return current health snapshots for the media transcode worker, LiveKit webhook worker, and membership"
            " warning worker."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "replay_flow",
        "description": (
            "Reconstruct an observability-only execution timeline from existing events for a single flow_id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "flow_id": {
                    "type": "string",
                    "description": "StoreKit/App Review diagnostic flow identifier.",
                }
            },
            "required": ["flow_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "build_app_review_explanation",
        "description": (
            "Build a deterministic App Review explanation object from existing observability events for one flow_id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "flow_id": {
                    "type": "string",
                    "description": "StoreKit/App Review diagnostic flow identifier.",
                }
            },
            "required": ["flow_id"],
            "additionalProperties": False,
        },
    },
]
_MCP_SERVER_NAME = "aveli-logs-mcp"


def _client_is_local(request: Request) -> bool:
    client_host = (request.client.host if request.client else "") or ""
    return client_host in _LOCAL_HOSTS


def _origin_is_local(origin: str | None) -> bool:
    if not origin:
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return (parsed.hostname or "").strip().lower() in _LOCAL_HOSTS


def _ensure_access_allowed(request: Request) -> None:
    if not settings.logs_mcp_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not _client_is_local(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Logs MCP is restricted to local clients",
        )
    if not _origin_is_local(request.headers.get("origin")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Logs MCP rejected the supplied Origin header",
        )


def _resolve_protocol_version(
    request: Request, initialize_version: str | None = None
) -> str:
    candidate = initialize_version or request.headers.get("MCP-Protocol-Version")
    if not candidate:
        return (
            _DEFAULT_PROTOCOL_VERSION
            if initialize_version
            else _FALLBACK_PROTOCOL_VERSION
        )
    normalized = str(candidate).strip()
    if not _PROTOCOL_DATE_RE.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid MCP-Protocol-Version header",
        )
    return normalized


def _response_headers(protocol_version: str) -> dict[str, str]:
    return {"MCP-Protocol-Version": protocol_version}


def _contract_response(
    *, status: str, data: dict[str, Any], query: str | None
) -> dict[str, Any]:
    source = {
        "server": _MCP_SERVER_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if query:
        source["query"] = query
    return {
        "status": status,
        "data": data,
        "source": source,
    }


def _jsonrpc_result(
    request_id: Any, result: dict[str, Any], *, protocol_version: str
) -> JSONResponse:
    return JSONResponse(
        content={"jsonrpc": "2.0", "id": request_id, "result": result},
        headers=_response_headers(protocol_version),
    )


def _jsonrpc_error(
    request_id: Any,
    *,
    code: int,
    message: str,
    protocol_version: str,
    http_status: int = status.HTTP_200_OK,
) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content={
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        },
        headers=_response_headers(protocol_version),
    )


def _tool_success(payload: dict[str, Any]) -> dict[str, Any]:
    return _contract_response(
        status="ok",
        data=payload,
        query=None,
    ) | {"confidence": "high"}


def _tool_error(message: str) -> dict[str, Any]:
    return _contract_response(
        status="error",
        data={"error": message},
        query=None,
    ) | {"confidence": "low"}


def _unexpected_keys(arguments: dict[str, Any], allowed: set[str]) -> set[str]:
    return {key for key in arguments if key not in allowed}


def _coerce_limit(value: Any) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise ValueError("limit must be an integer")
    return value


def _coerce_optional_string(value: Any, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    return value


def _coerce_required_string(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


async def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "get_recent_errors":
        unexpected = _unexpected_keys(arguments, {"limit"})
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.get_recent_errors(
            limit=_coerce_limit(arguments.get("limit"))
        )

    if name == "get_media_failures":
        unexpected = _unexpected_keys(arguments, {"asset_id"})
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.get_media_failures(
            asset_id=_coerce_optional_string(
                arguments.get("asset_id"), field="asset_id"
            )
        )

    if name == "get_cleanup_activity":
        unexpected = _unexpected_keys(arguments, {"window"})
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.get_cleanup_activity(
            window=_coerce_optional_string(arguments.get("window"), field="window")
        )

    if name == "get_worker_health":
        unexpected = _unexpected_keys(arguments, set())
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.get_worker_health()

    if name == "replay_flow":
        unexpected = _unexpected_keys(arguments, {"flow_id"})
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.replay_flow(
            _coerce_required_string(arguments.get("flow_id"), field="flow_id")
        )

    if name == "build_app_review_explanation":
        unexpected = _unexpected_keys(arguments, {"flow_id"})
        if unexpected:
            raise ValueError(f"Unexpected arguments: {', '.join(sorted(unexpected))}")
        return await logs_observability.build_app_review_explanation(
            _coerce_required_string(arguments.get("flow_id"), field="flow_id")
        )

    raise KeyError(name)


@router.get("/mcp/logs")
async def logs_mcp_stream(request: Request) -> Response:
    _ensure_access_allowed(request)
    return JSONResponse(
        content=_contract_response(
            status="ok",
            data={},
            query="GET /mcp/logs",
        )
        | {"confidence": "low"},
        headers=_response_headers(_FALLBACK_PROTOCOL_VERSION),
    )


@router.post("/mcp/logs")
async def logs_mcp_endpoint(request: Request) -> Response:
    _ensure_access_allowed(request)
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return _jsonrpc_error(
            None,
            code=-32700,
            message="Parse error",
            protocol_version=_FALLBACK_PROTOCOL_VERSION,
            http_status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(payload, dict):
        return _jsonrpc_error(
            None,
            code=-32600,
            message="Batch requests are not supported",
            protocol_version=_FALLBACK_PROTOCOL_VERSION,
            http_status=status.HTTP_400_BAD_REQUEST,
        )

    method = payload.get("method")
    request_id = payload.get("id")

    if "id" not in payload:
        return Response(
            status_code=status.HTTP_202_ACCEPTED,
            headers=_response_headers(_FALLBACK_PROTOCOL_VERSION),
        )

    if not isinstance(method, str) or not method.strip():
        return _jsonrpc_error(
            request_id,
            code=-32600,
            message="Invalid request",
            protocol_version=_FALLBACK_PROTOCOL_VERSION,
        )

    params = payload.get("params") or {}
    if not isinstance(params, dict):
        return _jsonrpc_error(
            request_id,
            code=-32602,
            message="Request params must be an object",
            protocol_version=_FALLBACK_PROTOCOL_VERSION,
        )

    protocol_version = _resolve_protocol_version(
        request,
        initialize_version=(
            str(params.get("protocolVersion"))
            if method == "initialize" and params.get("protocolVersion") is not None
            else None
        ),
    )

    if method == "initialize":
        return _jsonrpc_result(
            request_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "aveli-logs-mcp", "version": "0.1.0"},
            },
            protocol_version=protocol_version,
        )

    if method == "notifications/initialized":
        return _jsonrpc_result(
            request_id,
            {},
            protocol_version=protocol_version,
        )

    if method == "tools/list":
        return _jsonrpc_result(
            request_id,
            {"tools": _TOOL_DEFINITIONS},
            protocol_version=protocol_version,
        )

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not tool_name.strip():
            return _jsonrpc_result(
                request_id,
                _tool_error("Tool name is required"),
                protocol_version=protocol_version,
            )
        tool_name = tool_name.strip("'\"")
        if not tool_name:
            return _jsonrpc_result(
                request_id,
                _tool_error("Tool name is required"),
                protocol_version=protocol_version,
            )
        if not isinstance(arguments, dict):
            return _jsonrpc_result(
                request_id,
                _tool_error("Tool arguments must be an object"),
                protocol_version=protocol_version,
            )
        try:
            payload = await _call_tool(name=tool_name, arguments=arguments)
        except KeyError:
            return _jsonrpc_result(
                request_id,
                _tool_error(f"Unknown tool: {tool_name}"),
                protocol_version=protocol_version,
            )
        except ValueError as exc:
            return _jsonrpc_result(
                request_id,
                _tool_error(str(exc)),
                protocol_version=protocol_version,
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            return _jsonrpc_result(
                request_id,
                _tool_error(str(exc)),
                protocol_version=protocol_version,
            )
        return _jsonrpc_result(
            request_id,
            _tool_success(payload),
            protocol_version=protocol_version,
        )

    return _jsonrpc_error(
        request_id,
        code=-32601,
        message=f"Method not found: {method}",
        protocol_version=protocol_version,
    )
