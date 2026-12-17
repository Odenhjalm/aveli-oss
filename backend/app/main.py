import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from typing import Any, Awaitable, BinaryIO, Callable
from urllib.parse import parse_qsl, urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import psycopg
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.bootstrap.baseline_v2 import verify_v2_runtime
from backend.scripts.bootstrap_gate import ensure_runtime_execution_ready
from tools.verification.capability_router import (
    CapabilityDeclarationError,
    parse_capability_csv,
)

try:  # pragma: no cover - optional dependency for metrics
    from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
except (
    ImportError
):  # pragma: no cover - graceful fallback in dev/test without prometheus_client
    CONTENT_TYPE_LATEST = "text/plain"

    def generate_latest() -> bytes:
        return b""


from .config import backend_test_process_active, settings
from .stripe_account_guard import StripeAccountVerificationError, warm_account_verification
from .fastapi_compat import AveliFastAPI
from .auth_onboarding_failures import (
    canonical_error_response,
    canonical_http_error_response,
    is_auth_onboarding_request,
    validation_error_response,
)
from .db import pool
from .logging_utils import setup_logging
from .middleware.request_context import (
    BACKEND_DURATION_HEADER,
    PAYLOAD_BYTES_HEADER,
    RequestContextMiddleware,
)
from .routes import (
    account_deletion,
    acquisition,
    admin,
    admin_ops,
    app_review_diagnostics,
    app_store_server_notifications,
    assessments,
    api_checkout,
    gift_cards,
    api_notifications,
    auth,
    billing,
    marketing_signals,
    marketing_attribution,
    canonical_observatory,
    classrooms,
    community,
    playback,
    course_bundles,
    courses,
    credentials,
    dev_operator_observability_mcp,
    discovery,
    domain_observability_mcp,
    email_verification,
    email_unsubscribe,
    entry_state,
    home,
    invitations,
    landing,
    live_conversation_socket,
    logs_mcp,
    media_hls,
    media_control_plane_mcp,
    native_payments,
    nyfiken_unsubscribe,
    netlify_observability_mcp,
    operator,
    profiles,
    profile_avatar,
    referrals,
    render_inputs,
    social_previews,
    special_offers,
    stripe_observability_mcp,
    stripe_webhooks,
    studio,
    studio_assessments,
    operator_assessment_completion,
    teacher_offer_campaigns,
    supabase_observability_mcp,
    teacher_operations,
    teacher_presence_assets,
    teacher_identities,
    verification_mcp,
)
from .media_control_plane.routes import media_admin_router
from .services import (
    teacher_student_import_audience_worker,
    gathering_recording_artifact_worker,
    gathering_recording_media_worker,
    gathering_recording_worker,
    learner_replay_delivery_composition,
    learner_replay_surface_service,
    live_conversation_backplane,
    media_transcode_worker,
    membership_expiry_warnings,
    meta_capi_worker,
    notifications_dispatcher_worker,
    practice_response_worker,
    practice_report_purge_worker,
    seller_listing_lifecycle_worker,
    pro_activation_consumer,
    connect_worker,
    safe_removal_worker,
    studio_home_player_text_catalog,
)
from .services.special_offer_composition_service import (
    validate_special_offer_composition_assets,
)

ASSETS_ROOT = Path(__file__).resolve().parents[1] / "assets"
UPLOADS_ROOT = ASSETS_ROOT / "uploads"
ROOT_DIR = Path(__file__).resolve().parents[2]
MCP_BOOTSTRAP_GATE_PATH = Path(__file__).resolve().parents[1] / "bootstrap" / "check_mcp.ps1"
EXECUTION_CAPABILITIES_ENV_KEY = "AVELI_REQUIRES_CAPABILITIES"

setup_logging()

logger = logging.getLogger(__name__)

_CORS_ALLOW_METHOD_NAMES = ("GET", "POST", "PUT", "OPTIONS", "PATCH", "DELETE", "HEAD")
_CORS_ALLOW_HEADER_NAMES = (
    "Authorization",
    "Content-Type",
    "Content-Range",
    "X-Aveli-Upload-Session",
    "X-Aveli-Chunk-Sha256",
    "X-Aveli-Startup-Trace-ID",
    "X-Aveli-Startup-Session-ID",
    "X-Aveli-Boot-Attempt-ID",
    "If-Match",
    "X-Request-ID",
    "X-Test-Session-ID",
    "Accept",
    "Range",
    # The client's diploma, practice, Pro, account and session reads ask for no-store on
    # every request. A browser asks leave for the header first; without it here the
    # preflight is refused and the whole surface is unreadable on web.
    "Cache-Control",
)
_CORS_ALLOW_METHODS = ", ".join(_CORS_ALLOW_METHOD_NAMES)
_CORS_ALLOW_HEADERS = ", ".join(_CORS_ALLOW_HEADER_NAMES)
_CORS_EXPOSE_HEADERS = (
    f"ETag, X-Request-ID, {BACKEND_DURATION_HEADER}, {PAYLOAD_BYTES_HEADER}, "
    "X-Aveli-Apple-Verify-Flow-ID, X-Aveli-Apple-Verify-Stage, "
    "X-Aveli-Apple-Verify-Detail"
)
CAPABILITY_POLICY_PRODUCTION_ENFORCE_RATIFIED = False
CAPABILITY_POLICY_MOUNT_MODE_OFF = "off"
CAPABILITY_POLICY_MOUNT_MODE_SHADOW = "shadow"
CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY = "capability_policy_startup_metadata"
CAPABILITY_POLICY_MIDDLEWARE_ORDER_VERIFIED = (
    "capability_policy_middleware_order_verified"
)
CAPABILITY_POLICY_ADAPTER_MISSING = "capability_policy_adapter_missing"
CAPABILITY_POLICY_ADAPTER_DUPLICATE = "capability_policy_adapter_duplicate"
CAPABILITY_POLICY_ADAPTER_ORDER_MISMATCH = "capability_policy_adapter_order_mismatch"
CAPABILITY_POLICY_ADAPTER_AMBIGUOUS = "capability_policy_adapter_ambiguous"
CAPABILITY_POLICY_ADAPTER_REGISTRATION_AMBIGUOUS = (
    "capability_policy_adapter_registration_ambiguous"
)
CAPABILITY_POLICY_MIDDLEWARE_ORDER_UNVERIFIED = (
    "capability_policy_middleware_order_unverified"
)
CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILED = (
    "capability_policy_mounted_metadata_storage_failed"
)
CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER = (
    "ReadinessMiddleware",
    "LoggedCORSMiddleware",
    "RequestContextMiddleware",
    "CapabilityPolicyAsgiAdapter",
)
_WorkerStop = Callable[[], Awaitable[None]]
_WorkerStart = Callable[..., Awaitable[None]]
DB_POOL_OPEN_TIMEOUT_SECONDS = 10
BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS = 90
BASELINE_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS = 10
BASELINE_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS = 15_000
BASELINE_RUNTIME_VERIFY_LOCK_TIMEOUT_MS = 15_000
BASELINE_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS = 120_000
# The /readyz probe must stay well under the Fly health-check timeout (5s in
# fly.toml) even when the database is unreachable: 2s connect + 1s statement.
READYZ_DB_PROBE_CONNECT_TIMEOUT_SECONDS = 2
READYZ_DB_PROBE_STATEMENT_TIMEOUT_MS = 1_000
READINESS_MIDDLEWARE_EXEMPT_PATHS = frozenset({"/healthz", "/readyz"})
# The ASGI extension that lets a websocket handshake be answered with an
# ordinary HTTP response instead of an upgrade. Advertised in `scope["extensions"]`
# by servers that support it (uvicorn does).
WEBSOCKET_DENIAL_RESPONSE_EXTENSION = "websocket.http.response"
# Use a retryable refusal when the server cannot send a denial response.
READINESS_WEBSOCKET_CLOSE_CODE = 1013
READY = False
BOOTSTRAP_PHASE = "not_started"
BOOTSTRAP_ERROR: str | None = None
BOOTSTRAP_DETAILS: dict[str, Any] = {}
_BOOTSTRAP_TASK: asyncio.Task[None] | None = None
_STARTED_WORKERS: list[tuple[str, _WorkerStop]] = []


@dataclass(frozen=True)
class CapabilityPolicyMiddlewareOrderVerification:
    verified: bool
    adapter_present: bool
    adapter_count: int
    failure_code: str | None
    middleware_names: tuple[str, ...]


def _database_pool_log_fields() -> dict[str, Any]:
    parsed = urlsplit(settings.database_url.unicode_string())
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    return {
        "db_host": parsed.hostname,
        "db_port": parsed.port,
        "db_name": (parsed.path or "").lstrip("/") or None,
        "db_user": parsed.username,
        "db_sslmode": query.get("sslmode"),
        "db_query_keys": sorted(query),
        "pool_min_size": getattr(pool, "min_size", None),
        "pool_max_size": getattr(pool, "max_size", None),
        "timeout_seconds": DB_POOL_OPEN_TIMEOUT_SECONDS,
    }


class ReadinessMiddleware:

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        # Private staff and quality surfaces keep their cache/referrer boundary even when
        # readiness, auth or the capability adapter refuses before its handler.
        # This outer send wrapper grants no read right and never inspects input.
        path = str(scope.get("path", ""))
        if scope_type == "http" and (path.startswith("/practice/report-access/")
                or path == "/operator/practice/quality" or path.startswith("/operator/practice/quality/")):
            original_send = send

            async def private_report_send(message):
                if message.get("type") == "http.response.start":
                    message = dict(message)
                    message["headers"] = [
                        (key, value)
                        for key, value in message.get("headers", ())
                        if key.lower() not in (b"cache-control", b"referrer-policy")
                    ] + [
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                    ]
                await original_send(message)

            send = private_report_send
        if (
            not READY
            and scope_type in {"http", "websocket"}
            and scope.get("path") not in READINESS_MIDDLEWARE_EXEMPT_PATHS
        ):
            if scope_type == "http":
                response = JSONResponse(
                    status_code=503,
                    content={"detail": "Service not ready"},
                )
                await response(scope, receive, send)
                return
            await self._refuse_websocket(scope, receive, send)
            return

        await self.app(scope, receive, send)

    async def _refuse_websocket(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        # The spec's handshake dance: the server offers `websocket.connect` and
        # the application answers. Answering without having taken the offer is
        # what makes a refusal ambiguous to some servers, so it is taken first.
        message = await receive()
        if message.get("type") != "websocket.connect":
            return

        extensions = scope.get("extensions") or {}
        if WEBSOCKET_DENIAL_RESPONSE_EXTENSION in extensions:
            body = b'{"detail":"Service not ready"}'
            await send(
                {
                    "type": "websocket.http.response.start",
                    "status": 503,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"retry-after", b"1"),
                    ],
                }
            )
            await send({"type": "websocket.http.response.body", "body": body})
            return

        await send(
            {
                "type": "websocket.close",
                "code": READINESS_WEBSOCKET_CLOSE_CODE,
            }
        )


class LoggedCORSMiddleware(CORSMiddleware):
    def is_allowed_origin(self, origin: str) -> bool:
        allowed = super().is_allowed_origin(origin)
        logger.debug("CORS origin check origin=%s allowed=%s", origin, allowed)
        return allowed


async def _start_gathering_recording_worker(*, verification_mode: bool) -> None:
    await gathering_recording_worker.start_worker(
        enabled=settings.recording_provider_runtime_enabled,
        verification_mode=verification_mode,
        poll_interval_seconds=settings.recording_provider_worker_interval_seconds,
        batch_size=settings.recording_provider_worker_batch_size,
    )


async def _start_gathering_recording_artifact_worker(
    *, verification_mode: bool
) -> None:
    await gathering_recording_artifact_worker.start_worker(
        enabled=settings.recording_artifact_worker_enabled,
        verification_mode=verification_mode,
        poll_interval_seconds=settings.recording_artifact_worker_interval_seconds,
        batch_size=settings.recording_artifact_worker_batch_size,
    )


async def _start_gathering_recording_media_worker(
    *, verification_mode: bool
) -> None:
    await gathering_recording_media_worker.start_worker(
        enabled=settings.recording_media_worker_enabled,
        verification_mode=verification_mode,
        poll_interval_seconds=settings.recording_media_worker_interval_seconds,
        batch_size=settings.recording_media_worker_batch_size,
    )


def _local_background_workers() -> tuple[tuple[str, _WorkerStart, _WorkerStop], ...]:
    return (
        (
            "media_transcode",
            media_transcode_worker.start_worker,
            media_transcode_worker.stop_worker,
        ),
        (
            "membership_expiry_warnings",
            membership_expiry_warnings.start_worker,
            membership_expiry_warnings.stop_worker,
        ),
        (
            "notifications_dispatcher",
            notifications_dispatcher_worker.start_worker,
            notifications_dispatcher_worker.stop_worker,
        ),
        (
            "gathering_recording_provider",
            _start_gathering_recording_worker,
            gathering_recording_worker.stop_worker,
        ),
        (
            "gathering_recording_artifact",
            _start_gathering_recording_artifact_worker,
            gathering_recording_artifact_worker.stop_worker,
        ),
        (
            "gathering_recording_media",
            _start_gathering_recording_media_worker,
            gathering_recording_media_worker.stop_worker,
        ),
        (
            "teacher_student_import_audience",
            teacher_student_import_audience_worker.start_worker,
            teacher_student_import_audience_worker.stop_worker,
        ),
        (
            "safe_removal",
            safe_removal_worker.start_worker,
            safe_removal_worker.stop_worker,
        ),
        (
            "meta_capi",
            meta_capi_worker.start_worker,
            meta_capi_worker.stop_worker,
        ),
    )


async def _start_local_background_workers() -> list[tuple[str, _WorkerStop]]:
    if settings.cloud_runtime:
        logger.info("Skipping local background workers in cloud runtime")
        return []

    if not settings.mcp_workers_enabled:
        logger.info("Skipping local background workers because MCP mode disables them")
        return []

    verification_mode = bool(settings.runtime_verify_no_write)
    started_workers: list[tuple[str, _WorkerStop]] = []
    for name, start_worker, stop_worker in _local_background_workers():
        await start_worker(verification_mode=verification_mode)
        started_workers.append((name, stop_worker))
    return started_workers


async def _stop_local_background_workers(
    started_workers: list[tuple[str, _WorkerStop]],
) -> None:
    for _, stop_worker in reversed(started_workers):
        await stop_worker()


def _set_bootstrap_state(
    *,
    ready: bool,
    phase: str,
    error: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    global READY, BOOTSTRAP_PHASE, BOOTSTRAP_ERROR, BOOTSTRAP_DETAILS

    READY = ready
    BOOTSTRAP_PHASE = phase
    BOOTSTRAP_ERROR = error
    BOOTSTRAP_DETAILS = details or {}


def _set_bootstrap_details(details: dict[str, Any]) -> None:
    global BOOTSTRAP_DETAILS

    BOOTSTRAP_DETAILS = details


def _baseline_runtime_verify_connect_options() -> str:
    return " ".join(
        (
            f"-c statement_timeout={BASELINE_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS}",
            f"-c lock_timeout={BASELINE_RUNTIME_VERIFY_LOCK_TIMEOUT_MS}",
            "-c "
            "idle_in_transaction_session_timeout="
            f"{BASELINE_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS}",
        )
    )


_URL_PASSWORD_RE = re.compile(r"([a-z][a-z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(password|token|secret|key|apikey|api_key)=([^\s&]+)"
)


def _sanitize_bootstrap_text(value: object) -> str:
    text = str(value)
    text = _URL_PASSWORD_RE.sub(r"\1<redacted>\3", text)
    return _SECRET_ASSIGNMENT_RE.sub(r"\1=<redacted>", text)


def _format_bootstrap_exception(exc: BaseException) -> str:
    message = _sanitize_bootstrap_text(exc)
    if message:
        return f"{type(exc).__name__}: {message}"
    return type(exc).__name__


def _runtime_verify_details(
    *,
    status: str,
    started_at: float,
    last_step: str,
    last_step_elapsed_seconds: float | None,
    error: BaseException | None = None,
    baseline_status: dict[str, object] | None = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "runtime_verify_status": status,
        "last_runtime_verify_step": last_step,
        "elapsed_seconds": round(time.monotonic() - started_at, 6),
        "timeout_seconds": BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS,
        "connect_timeout_seconds": BASELINE_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS,
    }
    if last_step_elapsed_seconds is not None:
        details["last_runtime_verify_step_elapsed_seconds"] = round(
            last_step_elapsed_seconds,
            6,
        )
    if error is not None:
        details["error_type"] = type(error).__name__
    if baseline_status is not None:
        details.update(
            {
                "baseline_mode": baseline_status.get("mode"),
                "baseline_profile": baseline_status.get("profile"),
                "baseline_state": baseline_status.get("state"),
                "schema_hash": baseline_status.get("schema_hash"),
            }
        )
        timeout_guc_proof = baseline_status.get("timeout_guc_proof")
        if isinstance(timeout_guc_proof, dict):
            details["runtime_timeout_guc_proof"] = {
                "checked": timeout_guc_proof.get("checked"),
                "startup_options_effective": timeout_guc_proof.get(
                    "startup_options_effective"
                ),
                "session_fallback_applied": timeout_guc_proof.get(
                    "session_fallback_applied"
                ),
                "expected_ms": timeout_guc_proof.get("expected_ms"),
            }
    return details


async def _run_startup_baseline_runtime_verification() -> dict[str, object] | None:
    started_at = time.monotonic()
    last_step = "runtime_verify.enter"
    last_step_elapsed_seconds: float | None = None
    terminal = False

    def record_progress(checkpoint: str, elapsed_seconds: float | None) -> None:
        nonlocal last_step, last_step_elapsed_seconds
        if terminal:
            return
        last_step = checkpoint
        last_step_elapsed_seconds = elapsed_seconds
        details = _runtime_verify_details(
            status="running",
            started_at=started_at,
            last_step=last_step,
            last_step_elapsed_seconds=last_step_elapsed_seconds,
        )
        _set_bootstrap_details(details)
        logger.info(
            "Runtime bootstrap baseline verification checkpoint",
            extra={
                "event": "baseline_runtime_verification_checkpoint",
                "phase": "baseline_runtime_verification",
                "checkpoint": checkpoint,
                "step_elapsed_seconds": elapsed_seconds,
                "elapsed_seconds": details["elapsed_seconds"],
            },
        )

    _set_bootstrap_state(
        ready=False,
        phase="baseline_runtime_verification",
        details=_runtime_verify_details(
            status="running",
            started_at=started_at,
            last_step=last_step,
            last_step_elapsed_seconds=last_step_elapsed_seconds,
        ),
    )

    try:
        baseline_status = await asyncio.wait_for(
            asyncio.to_thread(
                verify_v2_runtime,
                connect_timeout=BASELINE_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS,
                connect_options=_baseline_runtime_verify_connect_options(),
                progress=record_progress,
            ),
            timeout=BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS,
        )
    except asyncio.CancelledError:
        terminal = True
        raise
    except TimeoutError as exc:
        terminal = True
        message = (
            "baseline runtime verification timed out after "
            f"{BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS:g}s"
        )
        details = _runtime_verify_details(
            status="timeout",
            started_at=started_at,
            last_step=last_step,
            last_step_elapsed_seconds=last_step_elapsed_seconds,
            error=exc,
        )
        _set_bootstrap_state(
            ready=False,
            phase="baseline_runtime_verification",
            error=message,
            details=details,
        )
        logger.error(
            "Runtime bootstrap baseline verification timed out",
            extra={
                "event": "baseline_runtime_verification_timeout",
                "phase": "baseline_runtime_verification",
                "last_runtime_verify_step": last_step,
                "elapsed_seconds": details["elapsed_seconds"],
                "timeout_seconds": BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS,
            },
        )
        return None
    except Exception as exc:
        terminal = True
        message = _format_bootstrap_exception(exc)
        details = _runtime_verify_details(
            status="failed",
            started_at=started_at,
            last_step=last_step,
            last_step_elapsed_seconds=last_step_elapsed_seconds,
            error=exc,
        )
        _set_bootstrap_state(
            ready=False,
            phase="baseline_runtime_verification",
            error=message,
            details=details,
        )
        logger.error(
            "Runtime bootstrap baseline verification failed: %s",
            message,
            extra={
                "event": "baseline_runtime_verification_failed",
                "phase": "baseline_runtime_verification",
                "last_runtime_verify_step": last_step,
                "elapsed_seconds": details["elapsed_seconds"],
                "exception_type": type(exc).__name__,
            },
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return None

    terminal = True
    details = _runtime_verify_details(
        status="verified",
        started_at=started_at,
        last_step=last_step,
        last_step_elapsed_seconds=last_step_elapsed_seconds,
        baseline_status=baseline_status,
    )
    _set_bootstrap_state(
        ready=False,
        phase="baseline_runtime_verification",
        details=details,
    )
    logger.info(
        "Runtime bootstrap baseline verification complete",
        extra={
            "event": "baseline_runtime_verification_complete",
            "phase": "baseline_runtime_verification",
            "last_runtime_verify_step": last_step,
            "elapsed_seconds": details["elapsed_seconds"],
        },
    )
    return baseline_status


def _terminate_process_on_bootstrap_failure(task: asyncio.Task[None]) -> None:
    if task.cancelled():
        return

    exc = task.exception()
    if exc is None:
        return

    logger.critical(
        "Runtime bootstrap task failed; terminating process",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    os._exit(1)


def _declared_execution_capabilities() -> tuple[str, ...]:
    raw = os.environ.get(EXECUTION_CAPABILITIES_ENV_KEY, "")
    try:
        return parse_capability_csv(raw)
    except CapabilityDeclarationError as exc:
        raise RuntimeError("invalid execution capability declaration") from exc


def _run_mcp_bootstrap_gate(required_capabilities: tuple[str, ...]) -> None:
    mcp_capabilities = tuple(
        capability
        for capability in required_capabilities
        if capability.startswith("mcp:")
    )
    if not mcp_capabilities:
        raise RuntimeError("MCP bootstrap requires an exact MCP capability")

    if sys.platform == "win32":
        command = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(MCP_BOOTSTRAP_GATE_PATH),
            "-RequiredCapability",
            *mcp_capabilities,
        ]
    else:
        powershell = shutil.which("pwsh") or shutil.which("powershell.exe")
        if powershell is None:
            raise RuntimeError(
                "MCP bootstrap gate requires PowerShell (install pwsh or powershell.exe)"
            )
        command = [
            powershell,
            "-NoProfile",
            "-File",
            str(MCP_BOOTSTRAP_GATE_PATH),
            "-RequiredCapability",
            *mcp_capabilities,
        ]

    try:
        completed = subprocess.run(command, cwd=str(ROOT_DIR), check=False)
    except OSError as exc:
        raise RuntimeError("MCP bootstrap gate could not start") from exc

    if completed.returncode != 0:
        raise RuntimeError(
            f"MCP bootstrap gate failed with exit code {completed.returncode}"
        )


async def run_bootstrap_checks() -> None:
    global _STARTED_WORKERS

    _set_bootstrap_state(ready=False, phase="starting")
    try:
        required_capabilities = _declared_execution_capabilities()
        if any(
            capability.startswith("mcp:")
            for capability in required_capabilities
        ):
            _set_bootstrap_state(ready=False, phase="mcp_bootstrap_gate")
            await asyncio.to_thread(
                _run_mcp_bootstrap_gate,
                required_capabilities,
            )
        else:
            logger.info("MCP bootstrap is not required by the execution capability set")

        _set_bootstrap_state(ready=False, phase="runtime_execution_gate")
        await asyncio.to_thread(ensure_runtime_execution_ready)

        _set_bootstrap_state(ready=False, phase="special_offer_composition_assets")
        await asyncio.to_thread(validate_special_offer_composition_assets)
        logger.info(
            "Special Offer composition assets validated",
            extra={
                "event": "special_offer_composition_assets_validated",
                "phase": "special_offer_composition_assets",
            },
        )

        baseline_status = await _run_startup_baseline_runtime_verification()
        if baseline_status is None:
            raise RuntimeError(
                BOOTSTRAP_ERROR
                or "baseline runtime verification failed before runtime readiness"
            )
        logger.info(
            "[AVELI BASELINE] BASELINE_MODE=%s BASELINE_PROFILE=%s "
            "BASELINE_STATE=%s SCHEMA_HASH=%s",
            baseline_status["mode"],
            baseline_status["profile"],
            baseline_status["state"],
            baseline_status["schema_hash"],
        )

        baseline_runtime_details = dict(BOOTSTRAP_DETAILS)
        _set_bootstrap_state(
            ready=False,
            phase="database_pool_open",
            details=baseline_runtime_details,
        )
        if pool.closed:
            pool_open_started_at = time.monotonic()
            logger.info(
                "Runtime bootstrap database pool open starting",
                extra={
                    "event": "database_pool_open_start",
                    "phase": "database_pool_open",
                    **_database_pool_log_fields(),
                },
            )
            try:
                await asyncio.wait_for(
                    pool.open(wait=True),
                    timeout=DB_POOL_OPEN_TIMEOUT_SECONDS,
                )
            except TimeoutError as exc:
                elapsed_seconds = time.monotonic() - pool_open_started_at
                message = (
                    "database pool open timed out after "
                    f"{DB_POOL_OPEN_TIMEOUT_SECONDS:g}s"
                )
                _set_bootstrap_state(
                    ready=False,
                    phase="database_pool_timeout",
                    error=message,
                )
                logger.error(
                    "Runtime bootstrap database pool open timed out",
                    extra={
                        "event": "database_pool_open_timeout",
                        "phase": "database_pool_timeout",
                        "exception_type": type(exc).__name__,
                        "exception_repr": repr(exc),
                        "elapsed_seconds": elapsed_seconds,
                        **_database_pool_log_fields(),
                    },
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
                raise TimeoutError(message) from exc
            except Exception as exc:
                elapsed_seconds = time.monotonic() - pool_open_started_at
                logger.error(
                    "Runtime bootstrap database pool open failed",
                    extra={
                        "event": "database_pool_open_failed",
                        "phase": "database_pool_open",
                        "exception_type": type(exc).__name__,
                        "exception_repr": repr(exc),
                        "elapsed_seconds": elapsed_seconds,
                        **_database_pool_log_fields(),
                    },
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
                raise

            logger.info(
                "Runtime bootstrap database pool open complete",
                extra={
                    "event": "database_pool_open_complete",
                    "phase": "database_pool_open",
                    "elapsed_seconds": time.monotonic() - pool_open_started_at,
                    **_database_pool_log_fields(),
                },
            )

        from .services.practice_report_retention import require_practice_terms_erasure_ready

        _set_bootstrap_state(ready=False, phase="practice_terms_receipt_erasure_check")
        async with pool.connection() as conn:
            await require_practice_terms_erasure_ready(conn)

        # Read-only C6 admission precedes every worker. Dark surfaces need no
        # restore configuration; a future opening must consume current external
        # attempt/checkpoint authority, never a restored database's own ready row.
        from .routes import seller_directory
        from .services.seller_listing_lifecycle import require_opening_ready

        if any((
            seller_directory.MEMBER_READ_LIT,
            seller_directory.MEMBER_WRITE_LIT,
            seller_directory.PRIVACY_WITHDRAW_LIT,
        )):
            _set_bootstrap_state(ready=False, phase="seller_listing_lifecycle_check")
            async with pool.connection() as conn:
                await require_opening_ready(conn)

        _set_bootstrap_state(ready=False, phase="conversation_backplane_start")
        await live_conversation_backplane.start_backplane()

        # M04 R→Q continuation is durable application processing in both local
        # and cloud serving processes. Database leases fence concurrent workers.
        # Verification retains its existing no-write posture.
        await practice_response_worker.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write)
        )
        # M11 consumes durable report cutoff/erasure rows in every serving
        # process. Canonical database locks and stable operation ids serialize it.
        await practice_report_purge_worker.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write)
        )
        await seller_listing_lifecycle_worker.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write)
        )
        await pro_activation_consumer.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write)
        )
        await connect_worker.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write)
        )

        _set_bootstrap_state(ready=False, phase="background_workers_start")
        _STARTED_WORKERS = await _start_local_background_workers()

        _set_bootstrap_state(
            ready=True,
            phase="ready",
            details={
                "baseline_mode": baseline_status["mode"],
                "baseline_profile": baseline_status["profile"],
                "baseline_state": baseline_status["state"],
                "schema_hash": baseline_status["schema_hash"],
                "runtime_verification": baseline_runtime_details,
            },
        )
        logger.info("[AVELI] Runtime bootstrap checks complete")
    except asyncio.CancelledError:
        _set_bootstrap_state(ready=False, phase="cancelled")
        raise
    except BaseException as exc:
        _set_bootstrap_state(ready=False, phase="failed", error=str(exc))
        logger.error(
            "Runtime bootstrap checks failed: %s",
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        raise


def _stripe_webhook_diagnostic(event, hint):
    # Attachments travel in the SDK envelope, outside the event itself.
    hint.pop("attachments", None)
    if event.get("type") == "transaction":
        return None

    level = event.get("level", "error")
    if level not in ("debug", "info", "warning", "error", "fatal"):
        level = "error"
    status = (event.get("tags") or {}).get("webhook.status")
    if status not in ("success", "rejected", "failed"):
        status = "failed" if level in ("error", "fatal") else "diagnostic"
    tags = {"webhook.provider": "stripe", "webhook.status": status}
    if status == "failed":
        tags["alert_kind"] = "webhook_failure"

    # Build a new event. Request bodies, exception messages, breadcrumbs and
    # tracing contexts can all carry the same customer or order reference.
    report = {
        "event_id": event["event_id"],  # Sentry's own generated envelope ID
        "platform": "python",
        "level": level,
        "message": "Betalningsbesked från Stripe",
        "tags": tags,
        "fingerprint": ["stripe-webhook", status],
    }
    if event.get("environment") in ("production", "staging", "local", "test"):
        report["environment"] = event["environment"]
    return report


def protect_booking_diagnostics(event, hint):
    """Keep delivery details and payment payloads out of diagnostics."""
    uri = (event.get("request") or {}).get("url") or ""
    for target in (uri, event.get("transaction") or ""):
        path = target.split("?", 1)[0].rstrip("/")
        if "/api/company-sessions/" in path and path.endswith(("/checkout", "/contact", "/actions", "/preparation", "/performer-details")):
            return None
        if path.endswith("/api/stripe/webhook"):
            return _stripe_webhook_diagnostic(event, hint)
    if (event.get("tags") or {}).get("webhook.provider") == "stripe":
        return _stripe_webhook_diagnostic(event, hint)
    return event


def setup_sentry() -> None:
    if backend_test_process_active():
        return
    if not settings.sentry_dsn:
        return
    environment = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
    )
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=environment,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        include_local_variables=False,
        before_send=protect_booking_diagnostics,
        before_send_transaction=protect_booking_diagnostics,
        integrations=[FastApiIntegration(), StarletteIntegration()],
    )


setup_sentry()


def _enforce_windows_selector_runtime() -> None:
    if sys.platform != "win32":
        return

    loop = asyncio.get_running_loop()
    selector_loop_type = getattr(asyncio, "SelectorEventLoop", None)
    if selector_loop_type is not None and isinstance(loop, selector_loop_type):
        return

    raise RuntimeError(
        "Windows backend startup requires a selector-compatible asyncio event loop. "
        "Direct uvicorn usage is forbidden. Start the backend with "
        "'.\\.venv\\Scripts\\python.exe -m backend.bootstrap.run_server'."
    )


_WORKER_PIPE_KEYS = (
    "AVELI_LOCAL_WORKER_PIPE_FD",
    "AVELI_LOCAL_WORKER_PIPE_ID",
    "AVELI_LOCAL_WORKER_PARENT_PID",
    "AVELI_LOCAL_WORKER_RUN_ID",
)
LOCAL_OBSERVED_WORKERS = (
    "media_transcode",
    "membership_expiry_warnings",
    "notifications_dispatcher",
    "safe_removal",
)
_LOCAL_HEALTH_STATES = {"ok", "stopped", "disabled", "degraded"}
LOCAL_SNAPSHOT_MAX_BYTES = 512


@dataclass
class _WorkerObservation:
    stream: BinaryIO
    pid: int
    parent_pid: int
    run_id: str

    def current_process(self) -> bool:
        return os.getpid() == self.pid and os.getppid() == self.parent_pid

    def write_health(self, health: dict[str, Any], observed_at_ns: int) -> None:
        if self.stream.closed:
            return
        with self.stream:
            self._write_frame(health, observed_at_ns)

    def _write_frame(self, health: dict[str, Any], observed_at_ns: int) -> None:
        if not self.current_process():
            return
        workers = {}
        for name in LOCAL_OBSERVED_WORKERS:
            row = health["worker_health"][name]
            running, status = row["worker_running"], row["status"]
            if type(running) is not bool or status not in _LOCAL_HEALTH_STATES:
                return
            workers[name] = {"running": running, "status": status}
        data = {
            "pid": self.pid,
            "run_id": self.run_id,
            "observed_at_ns": observed_at_ns,
            "workers": workers,
        }
        frame = json.dumps(data, separators=(",", ":")).encode("ascii") + b"\n"
        if len(frame) <= LOCAL_SNAPSHOT_MAX_BYTES:
            self.stream.write(frame)


def _anonymous_write_pipe(fd: int, expected: str) -> bool:
    if fd <= 2 or sys.platform not in ("darwin", "linux"):
        return False
    import fcntl

    info = os.fstat(fd)
    if not stat.S_ISFIFO(info.st_mode) or expected != f"{info.st_dev}:{info.st_ino}":
        return False
    if (
        fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE
    ) != os.O_WRONLY or not os.get_inheritable(fd):
        return False
    for other in (0, 1, 2):
        try:
            if os.path.samestat(info, os.fstat(other)):
                return False
        except OSError:
            continue
    if sys.platform == "darwin":
        # XNU's pipe fileops use a pseudo-device, without a filesystem link.
        return info.st_dev == 0 and info.st_nlink == 0
    return os.readlink(f"/proc/self/fd/{fd}") == f"pipe:[{info.st_ino}]"


def _open_local_worker_observation() -> _WorkerObservation | None:
    if not any(k in os.environ for k in _WORKER_PIPE_KEYS):
        return None
    try:
        from backend.bootstrap.run_server import _local_verification_host

        if _local_verification_host() != "127.0.0.1":
            raise ValueError
        fd_text, pipe_id, parent, run_id = (os.environ[k] for k in _WORKER_PIPE_KEYS)
        spec = getattr(sys.modules["__main__"], "__spec__", None)
        if (
            getattr(spec, "name", None) != "backend.bootstrap.run_server"
            or parent != str(os.getppid())
            or not re.fullmatch(r"[a-f0-9]{32}", run_id)
            or not re.fullmatch(r"[1-9][0-9]{0,8}", fd_text)
        ):
            raise ValueError
        fd = int(fd_text)
        if not _anonymous_write_pipe(fd, pipe_id):
            raise ValueError
        os.set_inheritable(fd, False)
        os.set_blocking(fd, False)
        observation = _WorkerObservation(
            os.fdopen(fd, "wb", buffering=0), os.getpid(), int(parent), run_id
        )
        # Later subprocesses receive neither this descriptor nor its selectors.
        for key in _WORKER_PIPE_KEYS:
            del os.environ[key]
        return observation
    except (KeyError, ValueError, OSError, OverflowError):
        raise SystemExit("[AVELI] Den lokala arbetarobservationen avvisades") from None


async def _observe_workers_after_bootstrap(
    bootstrap: asyncio.Future[None], observation: _WorkerObservation
) -> None:
    try:
        # Diagnostic cancellation must never cancel or change normal bootstrap.
        await asyncio.shield(bootstrap)
        if READY and observation.current_process():
            from .services.logs_observability import get_worker_health

            health = await get_worker_health()
            observation.write_health(health, time.time_ns())
    except Exception:
        # An absent complete frame fails the private verifier. The main
        # bootstrap task retains its normal failure handler and diagnostics.
        pass
    finally:
        observation.stream.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _BOOTSTRAP_TASK, _STARTED_WORKERS

    Path(settings.media_root).mkdir(parents=True, exist_ok=True)
    UPLOADS_ROOT.mkdir(parents=True, exist_ok=True)
    for sub in ("users", "courses", "lessons"):
        (UPLOADS_ROOT / sub).mkdir(parents=True, exist_ok=True)
    _enforce_windows_selector_runtime()
    learner_replay_surface_service.install_delivery_provider(
        learner_replay_delivery_composition.build_learner_replay_delivery_provider()
    )
    # All execs in the preceding canonical preflight use close_fds by default.
    # Take the channel before scheduling any bootstrap, worker or diagnostics.
    observation = _open_local_worker_observation()
    _BOOTSTRAP_TASK = asyncio.create_task(
        run_bootstrap_checks(),
        name="aveli-runtime-bootstrap",
    )
    _BOOTSTRAP_TASK.add_done_callback(_terminate_process_on_bootstrap_failure)
    observation_task = None
    if observation is not None:
        observation_task = asyncio.create_task(
            _observe_workers_after_bootstrap(_BOOTSTRAP_TASK, observation),
            name="aveli-local-worker-observation",
        )
    stripe_account_task = None
    if not backend_test_process_active():
        stripe_account_task = asyncio.create_task(
            asyncio.to_thread(warm_account_verification),
            name="aveli-stripe-account-verification",
        )
    try:
        yield
    finally:
        if observation_task is not None:
            observation_task.cancel()
            with suppress(asyncio.CancelledError):
                await observation_task
            observation.stream.close()
        if stripe_account_task is not None:
            if not stripe_account_task.done():
                stripe_account_task.cancel()
            with suppress(asyncio.CancelledError):
                await stripe_account_task
        _set_bootstrap_state(ready=False, phase="stopping")
        if _BOOTSTRAP_TASK and not _BOOTSTRAP_TASK.done():
            _BOOTSTRAP_TASK.cancel()
            with suppress(asyncio.CancelledError):
                await _BOOTSTRAP_TASK
        await _stop_local_background_workers(_STARTED_WORKERS)
        _STARTED_WORKERS = []
        # Before the pool closes, because a dispatch in flight reads the
        # substrate. `stop_backplane` never raises, so a transport that is
        # already gone cannot hold up the shutdown SIGTERM started.
        await connect_worker.stop_worker()
        await pro_activation_consumer.stop_worker()
        await seller_listing_lifecycle_worker.stop_worker()
        await practice_report_purge_worker.stop_worker()
        await practice_response_worker.stop_worker()
        await live_conversation_backplane.stop_backplane()
        # Same reason, same place: a scheduled moderation delivery in flight
        # reads one projection per held socket. Bounded so a shutdown is never
        # held open by a socket that stopped answering; whatever is not drained
        # is a register that is behind, which the durable poll closes.
        from .services import live_conversation_moderation_delivery_service

        await (
            live_conversation_moderation_delivery_service
            .drain_pending_moderation_deliveries(timeout=5.0)
        )
        if not pool.closed:
            await pool.close()
        _set_bootstrap_state(ready=False, phase="stopped")


def _origin_is_allowed(origin: str | None) -> bool:
    if not origin:
        logger.debug("CORS origin check origin=<missing> allowed=False")
        return False
    allowed = False
    if origin in settings.cors_allow_origins:
        allowed = True
    else:
        pattern = settings.cors_allow_origin_regex
        allowed = bool(pattern and re.fullmatch(pattern, origin))
    logger.debug("CORS origin check origin=%s allowed=%s", origin, allowed)
    return allowed


def _cors_error_headers(request: Request) -> dict[str, str]:
    origin = request.headers.get("origin")
    if not _origin_is_allowed(origin):
        return {}

    requested_headers = (
        request.headers.get("access-control-request-headers") or _CORS_ALLOW_HEADERS
    )
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Methods": _CORS_ALLOW_METHODS,
        "Access-Control-Allow-Headers": requested_headers,
        "Access-Control-Expose-Headers": _CORS_EXPOSE_HEADERS,
        "Vary": "Origin",
    }


def _safe_middleware_class_name(middleware_class: Any) -> str:
    raw_name = getattr(middleware_class, "__name__", None)
    if not isinstance(raw_name, str):
        return "unknown_middleware"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", raw_name):
        return "unknown_middleware"
    return raw_name


def _raw_middleware_class_name(middleware_class: Any) -> str:
    raw_name = getattr(middleware_class, "__name__", "")
    if not isinstance(raw_name, str):
        return ""
    return raw_name


def _verify_capability_policy_middleware_order(
    app: FastAPI,
) -> CapabilityPolicyMiddlewareOrderVerification:
    try:
        from .capability_policy_asgi import CapabilityPolicyAsgiAdapter

        middleware = tuple(app.user_middleware)
        middleware_classes = tuple(
            getattr(middleware_entry, "cls", None) for middleware_entry in middleware
        )
        middleware_names = tuple(
            _safe_middleware_class_name(middleware_class)
            for middleware_class in middleware_classes
        )
    except Exception:
        return CapabilityPolicyMiddlewareOrderVerification(
            verified=False,
            adapter_present=False,
            adapter_count=0,
            failure_code=CAPABILITY_POLICY_ADAPTER_AMBIGUOUS,
            middleware_names=(),
        )

    adapter_count = sum(
        1
        for middleware_class in middleware_classes
        if middleware_class is CapabilityPolicyAsgiAdapter
    )
    adapter_like_count = sum(
        1
        for middleware_class in middleware_classes
        if middleware_class is not CapabilityPolicyAsgiAdapter
        and (
            "CapabilityPolicy" in _raw_middleware_class_name(middleware_class)
            or _raw_middleware_class_name(middleware_class).endswith(
                "PolicyAsgiAdapter"
            )
        )
    )

    if adapter_like_count:
        return CapabilityPolicyMiddlewareOrderVerification(
            verified=False,
            adapter_present=adapter_count > 0,
            adapter_count=adapter_count,
            failure_code=CAPABILITY_POLICY_ADAPTER_AMBIGUOUS,
            middleware_names=middleware_names,
        )
    if adapter_count > 1:
        return CapabilityPolicyMiddlewareOrderVerification(
            verified=False,
            adapter_present=True,
            adapter_count=adapter_count,
            failure_code=CAPABILITY_POLICY_ADAPTER_DUPLICATE,
            middleware_names=middleware_names,
        )
    if adapter_count == 0:
        return CapabilityPolicyMiddlewareOrderVerification(
            verified=False,
            adapter_present=False,
            adapter_count=0,
            failure_code=CAPABILITY_POLICY_ADAPTER_MISSING,
            middleware_names=middleware_names,
        )

    expected_classes = (
        ReadinessMiddleware,
        LoggedCORSMiddleware,
        RequestContextMiddleware,
        CapabilityPolicyAsgiAdapter,
    )
    if middleware_classes != expected_classes:
        return CapabilityPolicyMiddlewareOrderVerification(
            verified=False,
            adapter_present=True,
            adapter_count=adapter_count,
            failure_code=CAPABILITY_POLICY_ADAPTER_ORDER_MISMATCH,
            middleware_names=middleware_names,
        )

    return CapabilityPolicyMiddlewareOrderVerification(
        verified=True,
        adapter_present=True,
        adapter_count=adapter_count,
        failure_code=None,
        middleware_names=middleware_names,
    )


def _capability_policy_startup_failure_code(
    verification: CapabilityPolicyMiddlewareOrderVerification,
) -> str:
    if verification.failure_code in {
        CAPABILITY_POLICY_ADAPTER_AMBIGUOUS,
        CAPABILITY_POLICY_ADAPTER_DUPLICATE,
    }:
        return CAPABILITY_POLICY_ADAPTER_REGISTRATION_AMBIGUOUS
    return CAPABILITY_POLICY_MIDDLEWARE_ORDER_UNVERIFIED


def _capability_policy_existing_startup_metadata(app: FastAPI) -> Any | None:
    from .capability_policy_asgi import CapabilityPolicyStartupMetadata

    try:
        safe_metadata = getattr(
            app.state,
            CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
        )
        if not isinstance(safe_metadata, dict):
            return None
        return CapabilityPolicyStartupMetadata(**dict(safe_metadata))
    except Exception:
        return None


def _store_capability_policy_adapter_registration_rollback_metadata(
    app: FastAPI,
) -> bool:
    from .capability_policy_asgi import (
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
        build_capability_policy_startup_metadata,
    )

    try:
        metadata = build_capability_policy_startup_metadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture=settings.capability_policy_runtime_posture,
            telemetry_mode=settings.capability_policy_telemetry_mode,
            adapter_should_mount=False,
            adapter_mounted=False,
            blockers=(CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,),
            no_mount_reason=(
                CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED
            ),
        )
    except Exception:
        return False
    return _store_capability_policy_startup_metadata(app, metadata)


def _finalize_capability_policy_mounted_metadata(app: FastAPI) -> None:
    from .capability_policy_asgi import (
        CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        capability_policy_startup_metadata_mark_mounted,
    )

    verification = _verify_capability_policy_middleware_order(app)
    if not verification.verified:
        raise RuntimeError(_capability_policy_startup_failure_code(verification))

    startup_metadata = _capability_policy_existing_startup_metadata(app)
    if startup_metadata is None:
        raise RuntimeError(CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILED)

    mounted_metadata = capability_policy_startup_metadata_mark_mounted(startup_metadata)
    mounted_payload = mounted_metadata.as_safe_dict()
    if (
        mounted_payload.get("effective_mode")
        != CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
        or mounted_payload.get("adapter_mounted") is not True
    ):
        raise RuntimeError(CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILED)

    if not _store_capability_policy_startup_metadata(app, mounted_metadata):
        raise RuntimeError(CAPABILITY_POLICY_MOUNTED_METADATA_STORAGE_FAILED)


def _configure_middleware(app: FastAPI) -> None:
    # Starlette applies middleware in reverse registration order. Readiness is
    # added last so it is the outermost gate during bootstrap.
    capability_policy_adapter_kwargs = _capability_policy_adapter_kwargs_for_app(app)
    capability_policy_adapter_registered = False
    if capability_policy_adapter_kwargs is not None:
        from .capability_policy_asgi import CapabilityPolicyAsgiAdapter

        try:
            app.add_middleware(
                CapabilityPolicyAsgiAdapter,
                **capability_policy_adapter_kwargs,
            )
        except Exception:
            verification = _verify_capability_policy_middleware_order(app)
            if verification.failure_code == CAPABILITY_POLICY_ADAPTER_MISSING:
                _store_capability_policy_adapter_registration_rollback_metadata(app)
            else:
                raise RuntimeError(
                    CAPABILITY_POLICY_ADAPTER_REGISTRATION_AMBIGUOUS
                ) from None
        else:
            capability_policy_adapter_registered = True
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        LoggedCORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_origin_regex=settings.cors_allow_origin_regex,
        allow_credentials=True,
        allow_methods=list(_CORS_ALLOW_METHOD_NAMES),
        allow_headers=list(_CORS_ALLOW_HEADER_NAMES),
        expose_headers=[_CORS_EXPOSE_HEADERS],
    )
    app.add_middleware(ReadinessMiddleware)
    if capability_policy_adapter_registered:
        _finalize_capability_policy_mounted_metadata(app)


def _capability_policy_mounted_dynamic_route_keys(
    app: FastAPI,
) -> tuple[tuple[str, str], ...]:
    from .capability_policy_asgi import FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS

    expected_route_keys = set(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)
    mounted: list[tuple[str, str]] = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if methods is None or path is None or "{" not in path:
            continue
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            route_key = (method, path)
            if route_key in expected_route_keys:
                mounted.append(route_key)
    return tuple(mounted)


def _capability_policy_mount_readiness_for_app(app: FastAPI):
    from .capability_policy_asgi import evaluate_capability_policy_mount_readiness

    mounted_dynamic_route_keys = None
    if settings.capability_policy_mount_mode != CAPABILITY_POLICY_MOUNT_MODE_OFF:
        mounted_dynamic_route_keys = _capability_policy_mounted_dynamic_route_keys(app)
    return evaluate_capability_policy_mount_readiness(
        mount_mode=settings.capability_policy_mount_mode,
        runtime_posture=settings.capability_policy_runtime_posture,
        telemetry_mode=settings.capability_policy_telemetry_mode,
        mounted_dynamic_route_keys=mounted_dynamic_route_keys,
        production_enforce_ratified=CAPABILITY_POLICY_PRODUCTION_ENFORCE_RATIFIED,
    )


def _capability_policy_adapter_kwargs_for_app(
    app: FastAPI,
) -> dict[str, Any] | None:
    if settings.capability_policy_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
        return None

    from .capability_policy_asgi import (
        capability_policy_adapter_kwargs_from_mount_readiness,
    )

    try:
        readiness = _capability_policy_mount_readiness_for_app(app)
    except Exception:
        if settings.capability_policy_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_SHADOW:
            return None
        raise
    if readiness.startup_should_block:
        blockers = ",".join(readiness.self_check_blockers) or "unknown"
        raise RuntimeError(f"capability policy mount blocked: {blockers}")
    if not readiness.adapter_should_mount:
        return None
    return dict(capability_policy_adapter_kwargs_from_mount_readiness(readiness))


def _store_capability_policy_startup_metadata(app: FastAPI, metadata: Any) -> bool:
    try:
        safe_metadata = dict(metadata.as_safe_dict())
        setattr(
            app.state,
            CAPABILITY_POLICY_STARTUP_METADATA_APP_STATE_KEY,
            safe_metadata,
        )
    except Exception:
        return False
    return True


def _configure_capability_policy_startup_metadata(app: FastAPI) -> None:
    if settings.capability_policy_mount_mode not in {
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    }:
        return

    try:
        from .capability_policy_asgi import (
            CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
            build_capability_policy_startup_metadata,
            capability_policy_startup_metadata_from_mount_readiness,
        )

        readiness = _capability_policy_mount_readiness_for_app(app)
    except Exception:
        if settings.capability_policy_mount_mode != CAPABILITY_POLICY_MOUNT_MODE_SHADOW:
            return
        try:
            metadata = build_capability_policy_startup_metadata(
                requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
                runtime_posture=settings.capability_policy_runtime_posture,
                telemetry_mode=settings.capability_policy_telemetry_mode,
                adapter_should_mount=False,
                adapter_mounted=False,
                blockers=(CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,),
                no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
            )
        except Exception:
            return
    else:
        try:
            metadata = capability_policy_startup_metadata_from_mount_readiness(
                readiness
            )
        except Exception:
            return

    _store_capability_policy_startup_metadata(app, metadata)


def _include_routers(app: FastAPI) -> None:
    if settings.ku90_reporter_reads_enabled:
        from .ku90.reporter_service import reporter_application

        app.mount("/ku90", reporter_application(settings.ku90_reporter_key_file))
    app.include_router(auth.router, prefix="/auth")
    app.include_router(account_deletion.router)
    app.include_router(acquisition.router)
    app.include_router(entry_state.router)
    app.include_router(email_verification.router)
    app.include_router(profiles.router)
    app.include_router(credentials.router)
    app.include_router(community.window_router)
    app.include_router(referrals.router)
    app.include_router(invitations.router)
    app.include_router(admin.router)
    app.include_router(admin_ops.router)
    app.include_router(operator.router)
    app.include_router(studio_assessments.operator_router)
    app.include_router(operator_assessment_completion.router)
    app.include_router(special_offers.router)
    app.include_router(teacher_offer_campaigns.router)
    app.include_router(social_previews.router)
    app.include_router(render_inputs.router)
    app.include_router(discovery.router)
    app.include_router(home.router)
    app.include_router(landing.router)
    app.include_router(playback.router)
    app.include_router(profile_avatar.router)
    app.include_router(teacher_identities.router)
    app.include_router(classrooms.router)
    app.include_router(classrooms.studio_router)
    app.include_router(classrooms.gathering_studio_router)
    app.add_api_websocket_route(
        live_conversation_socket.LIVE_CONVERSATION_SOCKET_ROUTE_TEMPLATE,
        live_conversation_socket.live_conversation_socket,
        name=live_conversation_socket.LIVE_CONVERSATION_SOCKET_ROUTE_NAME,
    )
    app.include_router(courses.router)
    # After the course routes on purpose: `/courses/{course_id}/assessments` must
    # not shadow `/courses/by-slug/{slug}` or `/courses/lessons/{lesson_id}`.
    from .routes import diploma_requirements, practice_bookings, practice_quality, practice_reports
    app.include_router(diploma_requirements.router)
    app.include_router(practice_bookings.router)
    app.include_router(practice_reports.router)
    app.include_router(practice_quality.router)
    from .routes import pro as pro_routes
    app.include_router(pro_routes.router)
    app.include_router(pro_routes.operator_router)
    from .routes import connect_account as connect_routes
    from .routes import stripe_account_webhooks
    app.include_router(connect_routes.router)
    app.include_router(connect_routes.operator_router)
    app.include_router(stripe_account_webhooks.router)
    from .routes import stripe_session_webhooks
    app.include_router(stripe_session_webhooks.router)
    from .routes import company_sessions
    app.include_router(company_sessions.router)
    from .routes import teacher_sessions
    app.include_router(teacher_sessions.router)  # TS03: dark until lit
    from .routes import session_bookings
    app.include_router(session_bookings.router)  # TS04: dark until lit
    from .routes import marketplace_calendar
    app.include_router(marketplace_calendar.router)  # TS03: dark until lit
    from .routes import seller_directory
    app.include_router(seller_directory.router)
    app.include_router(assessments.router)
    app.include_router(courses.api_router)
    app.include_router(teacher_presence_assets.router)
    app.include_router(billing.router)
    app.include_router(api_checkout.router)
    app.include_router(gift_cards.router)
    app.include_router(marketing_signals.router)
    app.include_router(marketing_attribution.router)
    app.include_router(marketing_attribution.admin_router)
    # Use a separate router because reading the ledger requires administrator access.
    app.include_router(marketing_signals.admin_router)
    app.include_router(api_notifications.router)
    app.include_router(nyfiken_unsubscribe.router)
    app.include_router(email_unsubscribe.router)
    app.include_router(native_payments.router)
    app.include_router(app_review_diagnostics.router)
    app.include_router(canonical_observatory.router)
    app.include_router(app_store_server_notifications.router)
    app.include_router(stripe_webhooks.router)
    app.include_router(course_bundles.router)
    app.include_router(studio.router)
    app.include_router(studio_assessments.router)
    app.include_router(studio.course_lesson_router)
    app.include_router(teacher_operations.router)
    app.include_router(studio.media_pipeline_router)
    app.include_router(studio.lesson_media_router)
    app.include_router(media_admin_router.router)
    app.include_router(media_hls.router)
    app.include_router(logs_mcp.router)
    app.include_router(media_control_plane_mcp.router)
    app.include_router(domain_observability_mcp.router)
    app.include_router(verification_mcp.router)
    app.include_router(supabase_observability_mcp.router)
    app.include_router(stripe_observability_mcp.router)
    app.include_router(netlify_observability_mcp.router)
    app.include_router(dev_operator_observability_mcp.router)


app = AveliFastAPI(title="Aveli Local Backend", version="0.1.0", lifespan=lifespan)


@app.exception_handler(StarletteHTTPException)
async def cors_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if is_auth_onboarding_request(request):
        response = canonical_http_error_response(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=exc.headers,
        )
        for key, value in _cors_error_headers(request).items():
            response.headers.setdefault(key, value)
        return response
    if studio_home_player_text_catalog.is_home_player_request(request):
        response = studio_home_player_text_catalog.canonical_home_player_error_response(
            request=request,
            status_code=exc.status_code,
            headers=exc.headers,
        )
        for key, value in _cors_error_headers(request).items():
            response.headers.setdefault(key, value)
        return response
    response = await http_exception_handler(request, exc)
    if exc.status_code == 410:
        # Chrome keeps a 410 without cache headers for good, so a surface that opens
        # later would stay closed for everyone who met it dark.
        response.headers.setdefault("Cache-Control", "no-store")
    for key, value in _cors_error_headers(request).items():
        response.headers.setdefault(key, value)
    return response


@app.exception_handler(StripeAccountVerificationError)
async def stripe_account_verification_exception_handler(
    request: Request, exc: StripeAccountVerificationError
):
    return await cors_http_exception_handler(
        request,
        HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "30"}),
    )


@app.exception_handler(RequestValidationError)
async def auth_onboarding_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    if request.url.path.startswith("/api/company-sessions/"):
        return JSONResponse(status_code=422, content={"detail": "Kontrollera beställningens uppgifter och försök igen."},
                            headers={**_cors_error_headers(request), "Cache-Control": "private, no-store"})
    if is_auth_onboarding_request(request):
        response = validation_error_response(exc, headers=_cors_error_headers(request))
        for key, value in _cors_error_headers(request).items():
            response.headers.setdefault(key, value)
        return response
    if studio_home_player_text_catalog.is_home_player_request(request):
        response = (
            studio_home_player_text_catalog.home_player_validation_error_response(
                request=request,
                headers=_cors_error_headers(request),
            )
        )
        for key, value in _cors_error_headers(request).items():
            response.headers.setdefault(key, value)
        return response
    response = await request_validation_exception_handler(request, exc)
    for key, value in _cors_error_headers(request).items():
        response.headers.setdefault(key, value)
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    if is_auth_onboarding_request(request):
        return canonical_error_response(
            status_code=500,
            error_code="internal_error",
            headers=_cors_error_headers(request),
        )
    if studio_home_player_text_catalog.is_home_player_request(request):
        return studio_home_player_text_catalog.canonical_home_player_error_response(
            request=request,
            status_code=500,
            headers=_cors_error_headers(request),
        )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error"},
        headers=_cors_error_headers(request),
    )


app.mount("/assets", StaticFiles(directory=ASSETS_ROOT), name="assets")

_include_routers(app)
_configure_capability_policy_startup_metadata(app)


@app.get("/healthz")
async def healthz():
    return {
        "ok": True,
        "message": "Backend responding",
        "surface": "canonical-runtime",
    }


async def _readyz_database_probe() -> None:
    # Readiness must prove database readiness without borrowing from the shared
    # request pool: under load the pool can be fully checked out while the
    # database itself is healthy, and a pool-wait here would turn saturation
    # into failed Fly health checks and machine restarts.
    async with await psycopg.AsyncConnection.connect(
        settings.database_url.unicode_string(),  # type: ignore[union-attr]
        autocommit=True,
        connect_timeout=READYZ_DB_PROBE_CONNECT_TIMEOUT_SECONDS,
        options=f"-c statement_timeout={READYZ_DB_PROBE_STATEMENT_TIMEOUT_MS}",
    ) as conn:
        async with conn.cursor() as cur:
            await cur.execute("select 1")
            await cur.fetchone()


@app.get("/readyz")
async def readyz():
    if not READY:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "ready": False,
                "phase": BOOTSTRAP_PHASE,
                "error": BOOTSTRAP_ERROR,
                "details": BOOTSTRAP_DETAILS,
            },
        )

    try:
        await _readyz_database_probe()
    except Exception as exc:  # pragma: no cover - surfaced in tests
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"ok": True, "database": "ready", "bootstrap": BOOTSTRAP_DETAILS}


@app.get("/metrics")
def metrics_endpoint():
    payload = generate_latest()
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)


_configure_middleware(app)

fastapi_app = app
