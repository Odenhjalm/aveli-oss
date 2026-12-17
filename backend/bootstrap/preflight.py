from __future__ import annotations

import argparse
import ast
import base64
import io
import hashlib
import importlib.util
import json
import os
import re
import socket
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from tools.verification.capability_router import (
    CapabilityDeclarationError,
    build_plan as build_verification_plan,
)


SCHEMA_VERSION = 1
SUPPORTED_MODES = {"audit"}
SUPPORTED_FORMATS = {"ci", "json", "summary"}
CANONICAL_STATES = {
    "PASS",
    "FAIL",
    "DEGRADED",
    "OFFLINE",
    "UNKNOWN",
    "NOT_REQUIRED",
}
SUPPORTED_GATES = {
    "mcp_bootstrap",
    "backend_startup",
    "production_backend_startup",
    "staging_backend_startup",
    "baseline_replay",
    "deployment",
    "ci_validate",
    "live_authority_readonly",
    "capability_policy_mount",
    "capability_policy_shadow_readiness",
}

ROOT_DIR = Path(__file__).resolve().parents[2]
STAGING_ENV_VALUES = {"stage", "staging"}
EXPECTED_APPLE_SANDBOX_FLY_APP = "aveli-apple-sandbox"

AUTHORITY_KEYS = (
    "shell",
    "repo",
    "python",
    "environment",
    "runtime",
    "database",
    "mcp",
    "supabase",
    "stripe",
    "baseline",
    "fly",
    "remote_database",
    "provider",
    "release",
    "deployment",
    "production",
    "ci",
    "offline",
)

TRACKED_ENV_KEYS = (
    "APP_ENV",
    "ENV",
    "ENVIRONMENT",
    "MCP_MODE",
    "DATABASE_URL",
    "SUPABASE_DB_URL",
    "SUPABASE_URL",
    "SUPABASE_PROJECT_REF",
    "SUPABASE_PAT",
    "SUPABASE_PUBLISHABLE_API_KEY",
    "SUPABASE_PUBLIC_API_KEY",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SECRET_API_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_KEY",
    "MCP_PRODUCTION_DATABASE_URL",
    "MCP_PRODUCTION_SUPABASE_DB_URL",
    "BASELINE_PROFILE",
    "BASELINE_RESET_CLASS",
    "ALLOW_HOSTED_BASELINE_REPLAY",
    "AVELI_ALLOW_REMOTE_DB",
    "ENABLE_TEST_SESSION_HEADERS",
    "FLY_APP_NAME",
    "STRIPE_KEYSET",
    "APP_ENV_MODE",
    "STRIPE_SECRET_KEY",
    "STRIPE_LIVE_SECRET_KEY",
    "STRIPE_TEST_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "STRIPE_LIVE_WEBHOOK_SECRET",
    "STRIPE_TEST_WEBHOOK_SECRET",
    "FRONTEND_BASE_URL",
    "FRONTEND_URL",
    "CORS_ALLOW_ORIGINS",
    "FLUTTER_API_BASE_URL",
    "FLUTTER_STRIPE_PUBLISHABLE_KEY",
    "FLUTTER_OAUTH_REDIRECT_WEB",
    "FLUTTER_SUBSCRIPTIONS_ENABLED",
    "FLUTTER_AVELI_PURCHASES_ENABLED",
    "FLUTTER_ACCOUNT_DELETION_FRONTEND_ENABLED",
    "FLUTTER_ACCOUNT_DELETION_PRODUCTION_AUTHORITY",
    "FLUTTER_SUPABASE_URL",
    "FLUTTER_SUPABASE_PUBLIC_API_KEY",
    "API_BASE_URL",
    "STRIPE_PUBLISHABLE_KEY",
    "OAUTH_REDIRECT_MOBILE",
    "SUBSCRIPTIONS_ENABLED",
    "AVELI_BUILD_CHANNEL",
    "AVELI_RELEASE_POSTURE",
    "AVELI_IOS_BETA",
    "AVELI_PURCHASES_ENABLED",
    "NEXT_PUBLIC_SUPABASE_URL",
    "NEXT_PUBLIC_SUPABASE_ANON_KEY",
    "ACCOUNT_DELETION_EXECUTOR_ENABLED",
    "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED",
    "ACCOUNT_DELETION_SELF_SERVICE_EXECUTE_ENABLED",
    "ACCOUNT_DELETION_BILLING_EXECUTION_ENABLED",
    "ACCOUNT_DELETION_PRODUCTION_AUTHORITY",
    "HOME_PLAYER_DIRECT_STORAGE_UPLOADS_ENABLED",
    "HOME_PLAYER_DIRECT_STORAGE_UPLOADS_SUBJECT_ALLOWLIST",
    "HOME_PLAYER_DIRECT_STORAGE_PRODUCTION_AUTHORITY",
    "CI",
    "CAPABILITY_POLICY_MOUNT_MODE",
    "CAPABILITY_POLICY_RUNTIME_POSTURE",
    "CAPABILITY_POLICY_TELEMETRY_MODE",
)

DB_URL_KEYS = (
    "DATABASE_URL",
    "SUPABASE_DB_URL",
    "MCP_PRODUCTION_DATABASE_URL",
    "MCP_PRODUCTION_SUPABASE_DB_URL",
)

PRODUCTION_ENV_VALUES = {"prod", "production", "live"}
EXPECTED_PRODUCTION_FLY_APP = "aveli"
EXPECTED_PRODUCTION_API_BASE_URL = "https://service.example.invalid"
EXPECTED_PRODUCTION_FRONTEND_ORIGINS = {"https://example.invalid", "https://example.invalid"}
ACCOUNT_DELETION_PRODUCTION_AUTHORITY_VALUE = "ratified"
DIRECT_STORAGE_PRODUCTION_AUTHORITY_VALUE = "verified"
LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "host.docker.internal"}
SUPABASE_HOST_PATTERNS = (
    ".supabase.co",
    ".supabase.com",
    ".pooler.supabase.com",
)

PLACEHOLDER_RE = re.compile(r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)\}")
SLOT_RE = re.compile(r"^V2_(?P<slot>\d{4})_.+\.sql$")

SUPPORTED_LIVE_AUTHORITIES = {
    "runtime_http",
    "startup_database",
    "local_mcp_http",
    "semantic_mcp",
    "fly",
}
SUPPORTED_TARGETS = {"local", "staging", "production"}
SUPPORTED_DEPLOYMENT_ENV_MODES = {"all", "process-only"}
DEFAULT_LIVE_TIMEOUT_MS = 5_000
MAX_LIVE_TIMEOUT_MS = 20_000
LOCAL_HTTP_HOSTS = {"localhost", "127.0.0.1", "::1"}
LIVE_FAILURE_CLASSES = {
    "timeout",
    "auth_failure",
    "permission_failure",
    "network_failure",
    "target_mismatch",
    "unsafe_target",
    "read_only_enforcement_failed",
    "protocol_failure",
    "unexpected_response",
    "dependency_missing",
}
ARTIFACT_MANIFEST_FILENAME = "preflight-manifest.json"
ARTIFACT_SUMMARY_FILENAME = "preflight-summary.md"
REMEDIATION_HINTS = {
    "auth_failure": "Verify credentials out-of-band; do not print or paste secrets.",
    "authorities_missing": "Regenerate the canonical preflight manifest with the repository root available.",
    "authority_class_missing": "Restore the canonical preflight authority inventory before relying on the manifest.",
    "authority_state_invalid": "Fix the authority classifier to emit only canonical states.",
    "baseline_replay_requires_local_database_authority": (
        "Use the local baseline target before replay; do not replay against hosted or ambiguous DB authority."
    ),
    "database_authority_conflict": (
        "Inspect env authority classification and separate local versus hosted DB variables."
    ),
    "database_authority_unsafe_for_ci": (
        "Fix DB target classification before CI validation; conflicts and invalid DB classes fail closed."
    ),
    "dependency_missing": "Install or expose the required local tool, or use an OFFLINE-compatible workflow.",
    "live_authority_not_requested": (
        "Request a specific live authority with explicit read-only flags when live verification is required."
    ),
    "live_authority_results_missing": "Re-run preflight with the selected live authority and required target flags.",
    "live_manifest_invalid": "Regenerate the manifest; live verification metadata is malformed.",
    "manifest_schema_invalid": "Regenerate the manifest with the supported preflight schema version.",
    "mcp_authority_fail": "Fix invalid MCP configuration before using MCP-dependent workflows.",
    "mcp_authority_offline": "Configure MCP or choose a workflow that does not require MCP authority.",
    "mcp_server_fail": "Inspect the named MCP server config; fix malformed transport or missing command evidence.",
    "mutation_policy_violation": "Stop and restore preflight read-only policy before continuing.",
    "network_failure": "Verify network reachability for the explicitly selected target without changing authority.",
    "permission_failure": "Verify permissions out-of-band; do not bypass the selected gate.",
    "protocol_failure": "Check the expected read-only protocol shape for the selected authority.",
    "read_only_enforcement_failed": "Stop; the selected probe could not prove read-only enforcement.",
    "secret_diagnostics_violation": "Stop and remove secret values from diagnostics before sharing output.",
    "target_mismatch": "Verify the expected target flag and configured target identity.",
    "timeout": "Increase only within the bounded timeout or fix the selected authority's reachability.",
    "unexpected_response": "Inspect the target service out-of-band; do not promote ambiguous responses.",
    "unsafe_target": "Use only explicitly allowed local or expected production targets.",
}
SECRET_REDACTION_PATTERNS = (
    (re.compile(r"postgres(?:ql)?://\S+", re.IGNORECASE), "postgresql://[redacted]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE), "Bearer [redacted]"),
    (re.compile(r"\bsbp_[A-Za-z0-9_-]+\b"), "[redacted-supabase-token]"),
    (re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9_-]+\b"), "[redacted-stripe-secret]"),
    (re.compile(r"\bpk_(?:live|test)_[A-Za-z0-9_-]+\b"), "[redacted-stripe-key]"),
    (re.compile(r"\bwhsec_[A-Za-z0-9_-]+\b"), "[redacted-webhook-secret]"),
)


@dataclass(frozen=True)
class LiveReadOnlyOptions:
    allow_live_readonly: bool = False
    live_authorities: tuple[str, ...] = ()
    target: str | None = None
    api_base_url: str | None = None
    mcp_base_url: str | None = None
    expected_fly_app: str | None = None
    expected_supabase_project_ref: str | None = None
    timeout_ms: int = DEFAULT_LIVE_TIMEOUT_MS
    ci_live_readonly: bool = False
    deployment_env_mode: str = "all"
    ratified_release_artifact_root: Path | None = None


@dataclass(frozen=True)
class HttpProbeResponse:
    status_code: int
    json_payload: Any | None = None


@dataclass(frozen=True)
class CommandProbeResult:
    returncode: int


@dataclass(frozen=True)
class LiveProbeRunners:
    http_get: Callable[[str, int], HttpProbeResponse]
    http_post_json: Callable[[str, dict[str, Any], int], HttpProbeResponse]
    command: Callable[[Sequence[str], int], CommandProbeResult]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _state_weight(state: str) -> int:
    return {
        "FAIL": 5,
        "DEGRADED": 4,
        "UNKNOWN": 3,
        "OFFLINE": 2,
        "PASS": 1,
        "NOT_REQUIRED": 0,
    }.get(state, 5)


def _overall_state(authorities: dict[str, dict[str, Any]]) -> str:
    states = [str(item.get("state", "UNKNOWN")) for item in authorities.values()]
    if not states:
        return "UNKNOWN"
    return max(states, key=_state_weight)


def _finding(
    classification: str,
    message: str,
    *,
    evidence: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "classification": classification,
        "message": message,
        "evidence": evidence or [],
    }


def _gate(
    gate_id: str,
    state: str,
    *,
    required_for: list[str] | None = None,
    evidence: list[str] | None = None,
    blocking_reasons: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": gate_id,
        "state": state,
        "required_for": required_for or ["audit"],
        "evidence": evidence or [],
        "blocking_reasons": blocking_reasons or [],
    }


def _blocker(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _file_inventory(
    root: Path, required: Mapping[str, Path]
) -> dict[str, dict[str, Any]]:
    return {
        name: {"path": _rel(path, root), "present": path.is_file()}
        for name, path in required.items()
    }


def _inventory_state(files: Mapping[str, Mapping[str, Any]]) -> str:
    return (
        "PASS" if all(bool(item.get("present")) for item in files.values()) else "FAIL"
    )


def _command_present(command: str, root: Path) -> bool:
    if not command:
        return False
    normalized_command = command.replace("\\", "/")
    if normalized_command in {
        ".repo_index/.search_venv/Scripts/python.exe",
        ".repo_index/.search_venv/bin/python",
    }:
        return any(candidate.exists() for candidate in _search_python_candidates(root))
    candidate = Path(command)
    if candidate.is_absolute():
        return candidate.exists()
    if any(part in command for part in ("/", "\\")):
        return (root / command).exists()
    return shutil.which(command) is not None


def _command_kind(command: str) -> str:
    if not command:
        return "missing"
    candidate = Path(command)
    if candidate.is_absolute():
        return "absolute_path"
    if any(part in command for part in ("/", "\\")):
        return "relative_path"
    return "path_command"


def _search_python_candidates(root: Path) -> tuple[Path, ...]:
    windows_path = root / ".repo_index" / ".search_venv" / "Scripts" / "python.exe"
    unix_path = root / ".repo_index" / ".search_venv" / "bin" / "python"
    if sys.platform == "win32":
        return (windows_path, unix_path)
    return (unix_path, windows_path)


def _active_search_python(root: Path) -> Path:
    candidates = _search_python_candidates(root)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _read_json_response(response: Any) -> Any | None:
    content_type = str(response.headers.get("content-type") or "").lower()
    if "json" not in content_type:
        return None
    raw = response.read(65_536)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None


def _http_request(
    method: str,
    url: str,
    *,
    timeout_ms: int,
    payload: dict[str, Any] | None = None,
    parse_json: bool = False,
) -> HttpProbeResponse:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(request, timeout=timeout_ms / 1000.0) as response:
            parsed = _read_json_response(response) if parse_json else None
            return HttpProbeResponse(
                status_code=int(response.status), json_payload=parsed
            )
    except urllib.error.HTTPError as exc:
        parsed = _read_json_response(exc) if parse_json else None
        return HttpProbeResponse(status_code=int(exc.code), json_payload=parsed)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError | socket.timeout):
            raise TimeoutError from exc
        raise ConnectionError from exc
    except socket.timeout as exc:
        raise TimeoutError from exc


def _default_http_get(url: str, timeout_ms: int) -> HttpProbeResponse:
    return _http_request("GET", url, timeout_ms=timeout_ms)


def _default_http_post_json(
    url: str,
    payload: dict[str, Any],
    timeout_ms: int,
) -> HttpProbeResponse:
    return _http_request(
        "POST", url, timeout_ms=timeout_ms, payload=payload, parse_json=True
    )


def _default_command_runner(args: Sequence[str], timeout_ms: int) -> CommandProbeResult:
    completed = subprocess.run(
        list(args),
        capture_output=True,
        check=False,
        text=True,
        timeout=timeout_ms / 1000.0,
    )
    return CommandProbeResult(returncode=int(completed.returncode))


def default_live_probe_runners() -> LiveProbeRunners:
    return LiveProbeRunners(
        http_get=_default_http_get,
        http_post_json=_default_http_post_json,
        command=_default_command_runner,
    )


def _safe_timeout_ms(timeout_ms: int) -> int:
    if timeout_ms <= 0:
        return DEFAULT_LIVE_TIMEOUT_MS
    return min(timeout_ms, MAX_LIVE_TIMEOUT_MS)


def _duration_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))


def _status_class(status_code: int | None) -> str:
    if status_code is None:
        return "no_status"
    if 200 <= status_code <= 299:
        return "2xx"
    if 300 <= status_code <= 399:
        return "3xx"
    if status_code == 401:
        return "401"
    if status_code == 403:
        return "403"
    if 400 <= status_code <= 499:
        return "4xx"
    if 500 <= status_code <= 599:
        return "5xx"
    return "unexpected_status"


def _failure_class_for_status(status_code: int | None) -> str:
    if status_code == 401:
        return "auth_failure"
    if status_code == 403:
        return "permission_failure"
    if status_code is None:
        return "network_failure"
    return "unexpected_response"


def _target_class_for_url(value: str | None) -> str:
    if not value:
        return "missing"
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "invalid"
    host = parsed.hostname.strip().lower()
    if host in LOCAL_HTTP_HOSTS:
        return "local_http"
    return "remote_http"


def _url_matches_target(value: str, target: str | None) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").strip().lower()
    if target == "local":
        return host in LOCAL_HTTP_HOSTS
    if target in {"staging", "production"}:
        return parsed.scheme in {"http", "https"} and host not in LOCAL_HTTP_HOSTS
    return False


def _live_result(
    authority: str,
    state: str,
    *,
    probe_id: str,
    live_verified: bool,
    target_class: str,
    target_match: bool,
    failure_class: str | None,
    status_class: str | None,
    duration_ms: int,
    evidence: list[str] | None = None,
) -> dict[str, Any]:
    if failure_class is not None and failure_class not in LIVE_FAILURE_CLASSES:
        failure_class = "unexpected_response"
    return {
        "authority": authority,
        "state": state,
        "live_requested": True,
        "live_verified": live_verified,
        "probe_id": probe_id,
        "target_class": target_class,
        "target_match": target_match,
        "failure_class": failure_class,
        "status_class": status_class,
        "duration_ms": duration_ms,
        "evidence": evidence or [],
    }


def _live_failure(
    authority: str,
    *,
    probe_id: str,
    failure_class: str,
    target_class: str = "unknown",
    target_match: bool = False,
    status_class: str | None = None,
    duration_ms: int = 0,
    evidence: list[str] | None = None,
) -> dict[str, Any]:
    return _live_result(
        authority,
        "FAIL",
        probe_id=probe_id,
        live_verified=False,
        target_class=target_class,
        target_match=target_match,
        failure_class=failure_class,
        status_class=status_class,
        duration_ms=duration_ms,
        evidence=evidence,
    )


def _jsonrpc_payload(method: str, request_id: str) -> dict[str, Any]:
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "aveli-preflight", "version": "slice3"},
            },
        }
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": {}}


def _read_env_file(path: Path) -> tuple[dict[str, str], str | None]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return values, None
    except UnicodeDecodeError as exc:
        return values, f"decode_error:{exc.__class__.__name__}"

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].strip()
        key, raw_value = stripped.split("=", 1)
        key = key.strip()
        if not key or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        values[key] = raw_value.strip().strip('"').strip("'")
    return values, None


def classify_db_url(value: str | None) -> str:
    if not value:
        return "missing"
    parsed = urlparse(value)
    if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
        return "invalid"
    host = parsed.hostname.strip().lower()
    if host in LOCAL_DB_HOSTS:
        return "local"
    if host.endswith(SUPABASE_HOST_PATTERNS) or "pooler.supabase.com" in host:
        return "hosted_supabase"
    return "remote_other"


def classify_pooler_mode(value: str | None) -> str:
    if not value:
        return "missing"
    parsed = urlparse(value)
    if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
        return "invalid"
    host = parsed.hostname.strip().lower()
    try:
        port = parsed.port
    except ValueError:
        return "invalid"
    if "pooler.supabase.com" in host:
        if port == 6543:
            return "supabase_transaction_pooler"
        if port == 5432:
            return "supabase_session_pooler"
        return "supabase_pooler_unknown"
    if host.endswith(SUPABASE_HOST_PATTERNS):
        return "supabase_direct_db"
    if host in LOCAL_DB_HOSTS:
        return "local_direct_db"
    return "unknown"


def _is_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _normalized_env_value(value: str | None) -> str:
    return str(value or "").strip().lower()


def _classify_url(value: str | None) -> str:
    if not value:
        return "missing"
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "invalid"
    host = parsed.hostname.strip().lower()
    if host in LOCAL_HTTP_HOSTS:
        return "local"
    return "remote"


def _normalize_authority_url(value: str | None) -> str:
    if not value:
        return ""
    parsed = urlparse(value.strip())
    if not parsed.scheme or not parsed.netloc:
        return value.strip().rstrip("/")
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    return f"{scheme}://{netloc}{parsed.path.rstrip('/')}"


def _stripe_key_class(value: str | None) -> str:
    raw = str(value or "").strip()
    if raw.startswith("sk_live_") or raw.startswith("pk_live_"):
        return "live"
    if raw.startswith("sk_test_") or raw.startswith("pk_test_"):
        return "test"
    if not raw:
        return "missing"
    return "unknown"


def _derive_supabase_ref_from_url(value: str | None) -> str | None:
    parsed = urlparse(value or "")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None
    if host.endswith(".supabase.co"):
        return host.split(".", 1)[0] or None
    return None


def _derive_supabase_ref_from_db_url(value: str | None) -> str | None:
    parsed = urlparse(value or "")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None
    if host.startswith("db.") and host.endswith(".supabase.co"):
        parts = host.split(".")
        return parts[1] if len(parts) > 2 else None
    username = parsed.username or ""
    if "." in username:
        candidate = username.rsplit(".", 1)[-1].strip()
        return candidate or None
    return None


def _production_issue(code: str, surface: str, detail: str) -> dict[str, str]:
    return {"code": code, "surface": surface, "detail": detail}


def _is_backend_production_surface(label: str, values: Mapping[str, str]) -> bool:
    if label in {"root_env_production", "process"}:
        app_env = _normalized_env_value(
            values.get("APP_ENV") or values.get("ENVIRONMENT") or values.get("ENV")
        )
        if app_env in PRODUCTION_ENV_VALUES:
            return True
        if label == "process" and values.get("FLY_APP_NAME"):
            return True
    return False


def _is_frontend_production_surface(label: str, values: Mapping[str, str]) -> bool:
    if label not in {"frontend_env", "process"}:
        return False
    api_url = _normalize_authority_url(
        values.get("FLUTTER_API_BASE_URL") or values.get("API_BASE_URL")
    )
    context = _normalized_env_value(
        values.get("CONTEXT") or values.get("DEPLOY_CONTEXT")
    )
    return api_url == EXPECTED_PRODUCTION_API_BASE_URL or context == "production"


def _is_ios_production_surface(label: str, values: Mapping[str, str]) -> bool:
    if label not in {"ios_env_local", "process"}:
        return False
    posture = _normalized_env_value(
        values.get("AVELI_RELEASE_POSTURE") or values.get("AVELI_BUILD_CHANNEL")
    )
    beta = _normalized_env_value(values.get("AVELI_IOS_BETA"))
    return (
        posture in {"production", "app_store", "appstore", "release"} or beta == "false"
    )


def _explicit_local_backend_process_authority(root: Path) -> bool:
    app_env = _normalized_env_value(
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
    )
    mcp_mode = _normalized_env_value(os.environ.get("MCP_MODE"))
    if app_env != "local" or mcp_mode != "local":
        return False

    backend_env_file = (os.environ.get("BACKEND_ENV_FILE") or "").strip()
    if not backend_env_file:
        return False

    configured = Path(backend_env_file).expanduser()
    if not configured.is_absolute():
        configured = root / configured
    configured = Path(os.path.abspath(os.fspath(configured)))
    local_authority = Path(
        os.path.abspath(os.fspath(root / "backend" / ".env.local"))
    )
    return configured == local_authority


def _production_env_surfaces(
    parsed_files: Mapping[str, Mapping[str, str]],
) -> dict[str, Mapping[str, str]]:
    surfaces: dict[str, Mapping[str, str]] = {
        label: values for label, values in parsed_files.items() if values
    }
    process_values = {
        key: os.environ[key] for key in TRACKED_ENV_KEYS if key in os.environ
    }
    for key in ("CONTEXT", "DEPLOY_CONTEXT", "BRANCH", "HEAD", "PULL_REQUEST"):
        if key in os.environ:
            process_values[key] = os.environ[key]
    if process_values:
        surfaces["process"] = process_values
    return surfaces


def _account_deletion_enabled(values: Mapping[str, str]) -> bool:
    return any(
        _is_truthy(values.get(key))
        for key in (
            "ACCOUNT_DELETION_EXECUTOR_ENABLED",
            "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED",
            "ACCOUNT_DELETION_SELF_SERVICE_EXECUTE_ENABLED",
            "ACCOUNT_DELETION_BILLING_EXECUTION_ENABLED",
        )
    )


def _validate_backend_production_authority(
    label: str,
    values: Mapping[str, str],
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    app_env = _normalized_env_value(
        values.get("APP_ENV") or values.get("ENVIRONMENT") or values.get("ENV")
    )
    if app_env and app_env not in PRODUCTION_ENV_VALUES:
        issues.append(
            _production_issue(
                "production_backend_local_env_mixed",
                label,
                "production backend surface declares non-production app environment",
            )
        )

    db_url = values.get("DATABASE_URL") or values.get("SUPABASE_DB_URL")
    db_class = classify_db_url(db_url)
    if db_class in {"missing", "invalid", "local", "remote_other"}:
        issues.append(
            _production_issue(
                "production_database_authority_ambiguous",
                label,
                f"production database authority is {db_class}",
            )
        )
    if classify_pooler_mode(db_url) == "supabase_transaction_pooler":
        issues.append(
            _production_issue(
                "production_database_uses_transaction_pooler",
                label,
                "production database authority uses transaction pooling",
            )
        )

    declared_ref = str(values.get("SUPABASE_PROJECT_REF") or "").strip()
    url_ref = _derive_supabase_ref_from_url(values.get("SUPABASE_URL"))
    db_ref = _derive_supabase_ref_from_db_url(db_url)
    refs = {ref for ref in (declared_ref, url_ref, db_ref) if ref}
    if len(refs) > 1:
        issues.append(
            _production_issue(
                "production_supabase_project_ref_conflict",
                label,
                "Supabase project authority differs across URL, DB, or project ref",
            )
        )
    elif not refs:
        issues.append(
            _production_issue(
                "production_supabase_project_ref_missing",
                label,
                "production Supabase project authority is not machine-identifiable",
            )
        )

    if _normalized_env_value(values.get("STRIPE_KEYSET")) != "live":
        issues.append(
            _production_issue(
                "production_stripe_keyset_not_live",
                label,
                "production Stripe keyset must be live",
            )
        )
    if (
        values.get("APP_ENV_MODE")
        and _normalized_env_value(values.get("APP_ENV_MODE")) != "live"
    ):
        issues.append(
            _production_issue(
                "production_app_env_mode_not_live",
                label,
                "production app env mode must be live",
            )
        )

    stripe_classes = {
        key: _stripe_key_class(values.get(key))
        for key in (
            "STRIPE_SECRET_KEY",
            "STRIPE_LIVE_SECRET_KEY",
            "STRIPE_TEST_SECRET_KEY",
            "STRIPE_WEBHOOK_SECRET",
            "STRIPE_LIVE_WEBHOOK_SECRET",
            "STRIPE_TEST_WEBHOOK_SECRET",
        )
    }
    if any(value == "test" for value in stripe_classes.values()):
        issues.append(
            _production_issue(
                "production_stripe_test_secret_present",
                label,
                "production Stripe authority includes test-mode secret material",
            )
        )
    if "live" in stripe_classes.values() and "test" in stripe_classes.values():
        issues.append(
            _production_issue(
                "production_stripe_live_test_mixed",
                label,
                "production Stripe authority mixes live and test modes",
            )
        )

    frontend_url = values.get("FRONTEND_BASE_URL") or values.get("FRONTEND_URL")
    if frontend_url and _classify_url(frontend_url) != "remote":
        issues.append(
            _production_issue(
                "production_frontend_url_not_remote",
                label,
                "production frontend authority must be remote",
            )
        )
    cors_origins = str(values.get("CORS_ALLOW_ORIGINS") or "")
    if cors_origins and not any(
        origin in cors_origins for origin in EXPECTED_PRODUCTION_FRONTEND_ORIGINS
    ):
        issues.append(
            _production_issue(
                "production_cors_missing_expected_frontend_origin",
                label,
                "production CORS origins do not include expected frontend origin",
            )
        )

    if _account_deletion_enabled(values) and (
        values.get("ACCOUNT_DELETION_PRODUCTION_AUTHORITY")
        != ACCOUNT_DELETION_PRODUCTION_AUTHORITY_VALUE
    ):
        issues.append(
            _production_issue(
                "production_account_deletion_enabled_without_authority",
                label,
                "account deletion execution requires explicit production authority token",
            )
        )

    direct_storage = values.get("HOME_PLAYER_DIRECT_STORAGE_UPLOADS_ENABLED")
    if direct_storage and _normalized_env_value(direct_storage) not in {
        "1",
        "true",
        "yes",
        "on",
        "enabled",
        "0",
        "false",
        "no",
        "off",
        "disabled",
    }:
        issues.append(
            _production_issue(
                "production_direct_storage_flag_invalid",
                label,
                "direct-storage enablement flag must be a boolean value",
            )
        )
    if _is_truthy(direct_storage):
        if (
            values.get("HOME_PLAYER_DIRECT_STORAGE_PRODUCTION_AUTHORITY")
            != DIRECT_STORAGE_PRODUCTION_AUTHORITY_VALUE
        ):
            issues.append(
                _production_issue(
                    "production_direct_storage_enabled_without_authority",
                    label,
                    "direct-storage uploads require explicit production authority token",
                )
            )
        if not values.get("HOME_PLAYER_DIRECT_STORAGE_UPLOADS_SUBJECT_ALLOWLIST"):
            issues.append(
                _production_issue(
                    "production_direct_storage_allowlist_missing",
                    label,
                    "direct-storage production uploads require an explicit subject allowlist",
                )
            )
    return issues


def _validate_frontend_production_authority(
    label: str,
    values: Mapping[str, str],
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    api_url = _normalize_authority_url(
        values.get("FLUTTER_API_BASE_URL") or values.get("API_BASE_URL")
    )
    if api_url != EXPECTED_PRODUCTION_API_BASE_URL:
        issues.append(
            _production_issue(
                "production_frontend_api_base_url_mismatch",
                label,
                "production frontend API authority must target the canonical Fly backend",
            )
        )
    if (
        _stripe_key_class(
            values.get("FLUTTER_STRIPE_PUBLISHABLE_KEY")
            or values.get("STRIPE_PUBLISHABLE_KEY")
        )
        == "test"
    ):
        issues.append(
            _production_issue(
                "production_frontend_stripe_test_key_present",
                label,
                "production frontend Stripe publishable key must not be test-mode",
            )
        )
    if _is_truthy(values.get("FLUTTER_ACCOUNT_DELETION_FRONTEND_ENABLED")) and (
        values.get("FLUTTER_ACCOUNT_DELETION_PRODUCTION_AUTHORITY")
        != ACCOUNT_DELETION_PRODUCTION_AUTHORITY_VALUE
    ):
        issues.append(
            _production_issue(
                "production_frontend_account_deletion_enabled_without_authority",
                label,
                "frontend account deletion requires explicit production authority token",
            )
        )
    return issues


def _validate_ios_production_authority(
    label: str,
    values: Mapping[str, str],
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    api_url = values.get("API_BASE_URL") or values.get("FLUTTER_API_BASE_URL")
    if (
        _classify_url(api_url) != "remote"
        or _normalize_authority_url(api_url) != EXPECTED_PRODUCTION_API_BASE_URL
    ):
        issues.append(
            _production_issue(
                "production_ios_api_authority_invalid",
                label,
                "iOS production runtime must use the canonical remote API authority",
            )
        )
    if (
        _stripe_key_class(
            values.get("STRIPE_PUBLISHABLE_KEY")
            or values.get("FLUTTER_STRIPE_PUBLISHABLE_KEY")
        )
        != "live"
    ):
        issues.append(
            _production_issue(
                "production_ios_stripe_key_not_live",
                label,
                "iOS production runtime requires a live publishable Stripe key",
            )
        )
    supabase_url = (
        values.get("SUPABASE_URL")
        or values.get("FLUTTER_SUPABASE_URL")
        or values.get("NEXT_PUBLIC_SUPABASE_URL")
    )
    if _classify_url(supabase_url) != "remote":
        issues.append(
            _production_issue(
                "production_ios_supabase_url_missing",
                label,
                "iOS production runtime requires remote Supabase URL authority",
            )
        )
    if not (
        values.get("SUPABASE_PUBLISHABLE_API_KEY")
        or values.get("SUPABASE_PUBLIC_API_KEY")
        or values.get("SUPABASE_ANON_KEY")
        or values.get("SUPABASE_KEY")
        or values.get("FLUTTER_SUPABASE_PUBLIC_API_KEY")
        or values.get("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    ):
        issues.append(
            _production_issue(
                "production_ios_supabase_key_missing",
                label,
                "iOS production runtime requires public Supabase key authority",
            )
        )
    return issues


def _classify_production_env_authority(
    parsed_files: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    production_surfaces: list[str] = []
    surfaces = _production_env_surfaces(parsed_files)
    for label, values in surfaces.items():
        backend_surface = _is_backend_production_surface(label, values)
        frontend_surface = _is_frontend_production_surface(label, values)
        ios_surface = _is_ios_production_surface(label, values)
        if backend_surface:
            production_surfaces.append(f"{label}:backend")
            issues.extend(_validate_backend_production_authority(label, values))
        if frontend_surface:
            production_surfaces.append(f"{label}:frontend")
            issues.extend(_validate_frontend_production_authority(label, values))
        if ios_surface:
            production_surfaces.append(f"{label}:ios")
            issues.extend(_validate_ios_production_authority(label, values))

    if production_surfaces:
        app_env_classes = {
            "production"
            if _normalized_env_value(
                values.get("APP_ENV") or values.get("ENVIRONMENT") or values.get("ENV")
            )
            in PRODUCTION_ENV_VALUES
            else "non_production"
            for values in surfaces.values()
            if values.get("APP_ENV") or values.get("ENVIRONMENT") or values.get("ENV")
        }
        if app_env_classes == {"production", "non_production"}:
            issues.append(
                _production_issue(
                    "production_local_env_surface_present",
                    "repo",
                    "production and non-production app env authority coexist",
                )
            )

        db_classes = {
            classify_db_url(values.get(key))
            for values in surfaces.values()
            for key in ("DATABASE_URL", "SUPABASE_DB_URL")
            if values.get(key)
        }
        if (
            "hosted_supabase" in db_classes
            and {"local", "remote_other", "invalid"} & db_classes
        ):
            issues.append(
                _production_issue(
                    "production_database_authority_mixed_across_surfaces",
                    "repo",
                    "production DB authority is mixed with local, invalid, or non-Supabase DB authority",
                )
            )

        stripe_modes = {
            _normalized_env_value(
                values.get("STRIPE_KEYSET") or values.get("APP_ENV_MODE")
            )
            for values in surfaces.values()
            if values.get("STRIPE_KEYSET") or values.get("APP_ENV_MODE")
        }
        key_modes = {
            _stripe_key_class(values.get(key))
            for values in surfaces.values()
            for key in (
                "STRIPE_SECRET_KEY",
                "STRIPE_LIVE_SECRET_KEY",
                "STRIPE_TEST_SECRET_KEY",
                "FLUTTER_STRIPE_PUBLISHABLE_KEY",
                "STRIPE_PUBLISHABLE_KEY",
            )
            if values.get(key)
        }
        combined_modes = {
            mode
            for mode in stripe_modes | key_modes
            if mode not in {"", "missing", "unknown"}
        }
        if "live" in combined_modes and "test" in combined_modes:
            issues.append(
                _production_issue(
                    "production_stripe_mode_conflict_across_surfaces",
                    "repo",
                    "production Stripe authority is mixed with test-mode authority",
                )
            )

        frontend_api_classes = {
            "production"
            if _normalize_authority_url(
                values.get("FLUTTER_API_BASE_URL") or values.get("API_BASE_URL")
            )
            == EXPECTED_PRODUCTION_API_BASE_URL
            else _classify_url(
                values.get("FLUTTER_API_BASE_URL") or values.get("API_BASE_URL")
            )
            for values in surfaces.values()
            if values.get("FLUTTER_API_BASE_URL") or values.get("API_BASE_URL")
        }
        if (
            "production" in frontend_api_classes
            and {"local", "invalid"} & frontend_api_classes
        ):
            issues.append(
                _production_issue(
                    "production_frontend_api_authority_mixed_across_surfaces",
                    "repo",
                    "production frontend API authority is mixed with local or invalid API authority",
                )
            )

    return {
        "state": "FAIL" if issues else "PASS",
        "production_surfaces": sorted(set(production_surfaces)),
        "issue_count": len(issues),
        "issues": issues,
        "secret_values_printed": False,
    }


def _has_transaction_pooler_session_state_conflict(value: str | None) -> bool:
    return classify_pooler_mode(value) == "supabase_transaction_pooler"


def _sha256_lf(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _classify_shell(root: Path) -> dict[str, Any]:
    commands = {
        command: {"present": _command_present(command, root)}
        for command in (
            "powershell.exe",
            "pwsh",
            "bash",
            "docker",
            "psql",
            "supabase",
            "fly",
            "flyctl",
            "node",
            "npm",
            "npx",
            "git",
        )
    }
    powershell_present = bool(
        commands["powershell.exe"]["present"] or commands["pwsh"]["present"]
    )
    missing_core = []
    if not powershell_present:
        missing_core.append("powershell")
    if not commands.get("git", {}).get("present"):
        missing_core.append("git")
    state = "FAIL" if missing_core else "PASS"
    return {
        "state": state,
        "current_platform": sys.platform,
        "current_executable_kind": _command_kind(sys.executable),
        "commands": commands,
        "live_verification_performed": False,
    }


def _classify_repo(root: Path) -> dict[str, Any]:
    operator_required = {
        "operating_system": root / "aveli_os" / "AVELI_OPERATING_SYSTEM.md",
        "deterministic_bootstrap_contract": root
        / "contracts"
        / "contracts"
        / "deterministic_environment_bootstrap_contract.md",
        "mcp_config": root / ".vscode" / "mcp.json",
        "baseline_lock": root / "backend" / "supabase" / "baseline_v2_slots.lock.json",
        "backend_startup": root / "backend" / "bootstrap" / "run_server.py",
    }
    runtime_image_required = {
        "baseline_lock": root / "backend" / "supabase" / "baseline_v2_slots.lock.json",
        "backend_startup": root / "backend" / "bootstrap" / "run_server.py",
        "worker_startup": root / "backend" / "bootstrap" / "run_worker.py",
        "baseline_verifier": root / "backend" / "bootstrap" / "baseline_v2.py",
        "runtime_execution_gate": root / "backend" / "scripts" / "bootstrap_gate.py",
        "special_offer_logo": root / "backend" / "assets" / "loggo_clean.png",
        "special_offer_price_font": root
        / "backend"
        / "assets"
        / "fonts"
        / "NotoSans-Bold.ttf",
    }
    operator_files = _file_inventory(root, operator_required)
    runtime_image_files = _file_inventory(root, runtime_image_required)
    operator_state = _inventory_state(operator_files)
    runtime_image_state = _inventory_state(runtime_image_files)
    return {
        "state": operator_state,
        "profile": "operator",
        "required_files": operator_files,
        "operator": {
            "state": operator_state,
            "required_files": operator_files,
        },
        "runtime_image": {
            "state": runtime_image_state,
            "required_files": runtime_image_files,
        },
    }


BACKEND_RUNTIME_MODULES = ("fastapi", "psycopg", "uvicorn")
BACKEND_RUNTIME_IMAGE_CONTRACT = "DRIFT_T5_20261012:backend-runtime-image-v1"


def _runtime_image_marker_reasons() -> list[str]:
    """DRIFT_T5_20261012: only the explicit runtime image gets the non-venv
    exception. This static build marker scopes the exception; it is not an
    authenticity signature and never replaces the other deployment gates."""
    marker = Path(sys.prefix) / "share/aveli-build-evidence/backend_runtime_image.json"
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ["runtime_image_marker_missing"]
    except (OSError, UnicodeError, ValueError):
        return ["runtime_image_marker_invalid"]
    fields = {"contract_id", "platform", "interpreter", "prefix"}
    if (
        not isinstance(payload, dict)
        or set(payload) != fields
        or any(not isinstance(payload[key], str) or not payload[key] for key in fields)
        or payload["contract_id"] != BACKEND_RUNTIME_IMAGE_CONTRACT
    ):
        return ["runtime_image_marker_invalid"]
    reasons: list[str] = []
    if payload["platform"] != "linux" or sys.platform != "linux":
        reasons.append("runtime_image_platform_mismatch")
    try:
        interpreter, prefix = Path(payload["interpreter"]), Path(payload["prefix"])
        if (
            not interpreter.is_absolute()
            or not prefix.is_absolute()
            or interpreter.resolve() != Path(sys.executable).resolve()
            or prefix.resolve() != Path(sys.prefix).resolve()
        ):
            reasons.append("runtime_image_interpreter_mismatch")
    except (OSError, ValueError):
        reasons.append("runtime_image_interpreter_mismatch")
    return reasons


def _interpreter_inside_root(executable: Path, root: Path) -> bool:
    """True when the interpreter lies in the repository tree, judged by the
    path as invoked and by its resolved target (a symlink placed in the tree
    is inside it too)."""
    try:
        resolved_root = root.resolve()
        candidates = (executable.absolute(), executable.resolve())
    except (OSError, ValueError):
        return False
    for candidate in candidates:
        try:
            candidate.relative_to(resolved_root)
        except ValueError:
            continue
        return True
    return False


def _module_location(spec: Any) -> Path | None:
    origin = getattr(spec, "origin", None)
    if isinstance(origin, str) and origin not in ("built-in", "frozen"):
        return Path(origin)
    locations = list(getattr(spec, "submodule_search_locations", None) or [])
    return Path(str(locations[0])) if locations else None


def _missing_backend_runtime_modules() -> list[str]:
    """Names of the backend closure that the running interpreter cannot import
    from its own installation. A name counts as missing when nothing provides
    it, or when what provides it lies outside ``sys.prefix``: a bare directory
    or a stray module on ``sys.path`` (the working directory, PYTHONPATH, a
    user site) is not the runtime's closure. ``find_spec`` only locates; no
    module code runs here."""
    try:
        prefix = Path(sys.prefix).resolve()
    except (OSError, ValueError):
        return list(BACKEND_RUNTIME_MODULES)
    missing: list[str] = []
    for name in BACKEND_RUNTIME_MODULES:
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        location = _module_location(spec) if spec is not None else None
        if location is None:
            missing.append(name)
            continue
        try:
            location.resolve().relative_to(prefix)
        except (OSError, ValueError):
            missing.append(name)
    return missing


def _classify_current_backend_runtime(root: Path) -> dict[str, Any]:
    executable = Path(sys.executable)
    is_virtualenv = sys.prefix != sys.base_prefix
    reasons: list[str] = []
    if not executable.is_file():
        reasons.append("current_interpreter_missing")
    if _interpreter_inside_root(executable, root):
        reasons.append("current_interpreter_inside_repo")
    if is_virtualenv:
        reasons.append("current_interpreter_is_virtualenv")
    missing = _missing_backend_runtime_modules()
    if missing:
        reasons.append("backend_runtime_modules_missing:" + ",".join(missing))
    reasons.extend(_runtime_image_marker_reasons())
    return {
        "path": _rel(executable, root),
        "virtualenv": is_virtualenv,
        "runtime_modules": list(BACKEND_RUNTIME_MODULES),
        "verified": not reasons,
        "reasons": reasons,
    }


def _classify_python(
    root: Path,
    *,
    required_capabilities: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    backend_required = (
        required_capabilities is not None
        and "local:backend-runtime" in required_capabilities
    )
    search_not_required = backend_required and not any(
        capability.startswith("mcp:") for capability in required_capabilities or ()
    )
    candidates = {
        "current": Path(sys.executable),
        "repo_windows": root / ".venv" / "Scripts" / "python.exe",
        "repo_unix": root / ".venv" / "bin" / "python",
        "backend_windows": root / "backend" / ".venv" / "Scripts" / "python.exe",
        "backend_unix": root / "backend" / ".venv" / "bin" / "python",
        "search_windows": root
        / ".repo_index"
        / ".search_venv"
        / "Scripts"
        / "python.exe",
        "search_unix": root / ".repo_index" / ".search_venv" / "bin" / "python",
    }
    interpreters = {}
    for name, path in candidates.items():
        if search_not_required and name.startswith("search_"):
            interpreters[name] = {
                "path": _rel(path, root),
                "present": None,
                "required": False,
                "state": "NOT_REQUIRED",
            }
        else:
            interpreters[name] = {
                "path": _rel(path, root),
                "present": (
                    path.is_file()
                    if backend_required and name.startswith("backend_")
                    else path.exists()
                ),
            }
    repo_present = (
        interpreters["repo_windows"]["present"] or interpreters["repo_unix"]["present"]
    )
    backend_present = (
        interpreters["backend_windows"]["present"]
        or interpreters["backend_unix"]["present"]
    )
    if search_not_required:
        current_runtime: dict[str, Any] | None = None
        backend_source: str | None = None
        if backend_present:
            backend_source = "backend_venv"
        else:
            current_runtime = _classify_current_backend_runtime(root)
            if current_runtime["verified"]:
                backend_source = "current_runtime"
        state = "PASS" if backend_source else "FAIL"
        interpreters["current"]["runtime_verified"] = (
            None if current_runtime is None else current_runtime["verified"]
        )
        return {
            "state": state,
            "interpreters": interpreters,
            "required_surfaces": ["backend"],
            "surfaces": {
                "backend": {
                    "state": state,
                    "required": True,
                    "source": backend_source,
                },
                "search": {"state": "NOT_REQUIRED", "required": False},
            },
            "current_runtime": current_runtime,
        }
    search_present = (
        interpreters["search_windows"]["present"]
        or interpreters["search_unix"]["present"]
    )
    if backend_required and not backend_present:
        state = "FAIL"
    elif not repo_present and not backend_present:
        state = "DEGRADED" if interpreters["current"]["present"] else "FAIL"
    elif not search_present:
        state = "DEGRADED"
    else:
        state = "PASS"
    return {"state": state, "interpreters": interpreters}


def _classify_environment(
    root: Path,
    *,
    deployment_env_mode: str = "all",
    inspect_environment_files: bool = True,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    file_paths = {
        "root_env": root / ".env",
        "root_env_production": root / ".env.production",
        "backend_env_local": root / "backend" / ".env.local",
        "frontend_env": root / "frontend" / ".env",
        "frontend_env_local": root / "frontend" / ".env.local",
        "ios_env_local": root / "env" / "local" / "flutter.ios.env",
    }
    parsed_files: dict[str, dict[str, str]] = {}
    files: dict[str, Any] = {}
    ignore_env_file_authority = (
        deployment_env_mode == "process-only" or not inspect_environment_files
    )
    explicit_local_process_authority = _explicit_local_backend_process_authority(root)
    tracked: dict[str, dict[str, Any]] = {
        key: {"process": key in os.environ, "files": []} for key in TRACKED_ENV_KEYS
    }
    db_surfaces: list[dict[str, str]] = []

    for label, path in file_paths.items():
        file_authority_ignored = ignore_env_file_authority or explicit_local_process_authority
        if file_authority_ignored:
            values: dict[str, str] = {}
            error = None
        else:
            values, error = _read_env_file(path)
        parsed_files[label] = values
        display_path = (
            path.relative_to(root).as_posix()
            if not inspect_environment_files
            else _rel(path, root)
        )
        files[label] = {
            "path": display_path,
            "present": None if not inspect_environment_files else path.is_file(),
            "inspected": inspect_environment_files,
            "key_count": len(values),
            "parse_error": error,
            "authority_ignored": bool(file_authority_ignored),
        }
        if error:
            findings.append(
                _finding(
                    "proven",
                    f"Env file could not be parsed for key presence: {label}",
                    evidence=[_rel(path, root)],
                )
            )
        for key in TRACKED_ENV_KEYS:
            if key in values:
                tracked[key]["files"].append(label)
        for key in DB_URL_KEYS:
            db_surfaces.append(
                {
                    "source": label,
                    "key": key,
                    "class": classify_db_url(values.get(key)),
                    "pooler_mode": classify_pooler_mode(values.get(key)),
                }
            )

    for key in DB_URL_KEYS:
        db_surfaces.append(
            {
                "source": "process",
                "key": key,
                "class": classify_db_url(os.environ.get(key)),
                "pooler_mode": classify_pooler_mode(os.environ.get(key)),
            }
        )

    ignored_env_files = [
        str(item["path"]) for item in files.values() if item.get("authority_ignored")
    ]
    if ignored_env_files:
        message = "Environment files were not inspected under process-only authority"
        if explicit_local_process_authority:
            message = (
                "Legacy/root env files were ignored for explicit local backend "
                "process authority"
            )
        findings.append(
            _finding(
                "proven",
                message,
                evidence=sorted(ignored_env_files),
            )
        )

    state = "PASS"
    if any(item["parse_error"] for item in files.values()):
        state = "FAIL"
    elif not any(item["present"] for item in files.values()) and not any(
        item["process"] for item in tracked.values()
    ):
        state = "OFFLINE"

    production_authority = _classify_production_env_authority(parsed_files)

    return (
        {
            "state": state,
            "deployment_env_mode": deployment_env_mode,
            "env_files": files,
            "tracked_keys": tracked,
            "db_url_surfaces": db_surfaces,
            "production_authority": production_authority,
        },
        findings,
    )


def _classify_database(environment: dict[str, Any]) -> dict[str, Any]:
    surfaces = environment.get("db_url_surfaces", [])
    non_missing = sorted(
        {
            str(item["class"])
            for item in surfaces
            if item.get("class") not in {"missing"}
        }
    )
    invalid = "invalid" in non_missing
    material_classes = [item for item in non_missing if item != "invalid"]
    if invalid:
        overall_class = "invalid"
        state = "FAIL"
    elif not material_classes:
        overall_class = "missing"
        state = "OFFLINE"
    elif len(set(material_classes)) > 1:
        overall_class = "conflict"
        state = "DEGRADED"
    else:
        overall_class = material_classes[0]
        state = "PASS" if overall_class == "local" else "UNKNOWN"
    return {
        "state": state,
        "safe_class": overall_class,
        "surfaces": surfaces,
        "live_verification_performed": False,
        "live_authority_claimed": False,
    }


def _process_key_present(environment: dict[str, Any], key: str) -> bool:
    tracked = environment.get("tracked_keys") or {}
    item = tracked.get(key) if isinstance(tracked, dict) else None
    return bool(isinstance(item, dict) and item.get("process"))


def _current_app_env() -> str:
    raw = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    )
    return raw.strip().lower()


def _production_runtime_active(environment: dict[str, Any] | None = None) -> bool:
    if environment is not None and not any(
        _process_key_present(environment, key)
        for key in ("APP_ENV", "ENVIRONMENT", "ENV")
    ):
        return False
    return _current_app_env() in PRODUCTION_ENV_VALUES


def _production_fly_app_matches(expected_app: str) -> bool:
    return str(os.environ.get("FLY_APP_NAME") or "").strip() == expected_app


def _extract_placeholders(value: Any) -> list[str]:
    names: set[str] = set()

    def visit(item: Any) -> None:
        if isinstance(item, str):
            names.update(match.group("name") for match in PLACEHOLDER_RE.finditer(item))
        elif isinstance(item, dict):
            for nested in item.values():
                visit(nested)
        elif isinstance(item, list):
            for nested in item:
                visit(nested)

    visit(value)
    return sorted(names)


def _not_required_authority(capability: str) -> dict[str, Any]:
    return {
        "state": "NOT_REQUIRED",
        "required": False,
        "capability": capability,
        "live_verification_performed": False,
        "live_authority_claimed": False,
    }


def _classify_mcp(
    root: Path,
    *,
    required_servers: tuple[str, ...] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    mcp_path = root / ".vscode" / "mcp.json"
    if required_servers == ():
        return (
            {
                **_not_required_authority("mcp"),
                "config_path": _rel(mcp_path, root),
                "config_present": None,
                "config_inspected": False,
                "servers": {},
            },
            findings,
        )
    if not mcp_path.is_file():
        return (
            {
                "state": "OFFLINE",
                "config_path": _rel(mcp_path, root),
                "config_present": False,
                "servers": {},
                "live_verification_performed": False,
            },
            findings,
        )
    try:
        config = json.loads(mcp_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.append(
            _finding(
                "proven",
                "MCP config is invalid JSON",
                evidence=[f"{_rel(mcp_path, root)}:{exc.lineno}"],
            )
        )
        return (
            {
                "state": "FAIL",
                "config_path": _rel(mcp_path, root),
                "config_present": True,
                "servers": {},
                "live_verification_performed": False,
            },
            findings,
        )

    raw_servers = config.get("servers")
    if not isinstance(raw_servers, dict):
        return (
            {
                "state": "FAIL",
                "config_path": _rel(mcp_path, root),
                "config_present": True,
                "servers": {},
                "live_verification_performed": False,
            },
            findings,
        )

    servers: dict[str, dict[str, Any]] = {}
    server_states: list[str] = []
    selected_names = (
        sorted(raw_servers)
        if required_servers is None
        else sorted(set(required_servers))
    )
    missing_required = sorted(set(selected_names) - set(raw_servers))
    for name in missing_required:
        servers[name] = {
            "state": "FAIL",
            "declared_type": "missing",
            "transport_class": "missing",
            "live_verified": False,
        }
        server_states.append("FAIL")

    for name in selected_names:
        if name not in raw_servers:
            continue
        server = raw_servers[name]
        if not isinstance(server, dict):
            servers[name] = {
                "state": "FAIL",
                "declared_type": "invalid",
                "transport_class": "invalid",
                "live_verified": False,
            }
            server_states.append("FAIL")
            continue

        declared_type = str(server.get("type") or "unknown")
        url = str(server.get("url") or "")
        command = str(server.get("command") or "")
        placeholders = _extract_placeholders(server)
        entry: dict[str, Any] = {
            "state": "UNKNOWN",
            "declared_type": declared_type,
            "placeholder_keys": placeholders,
            "live_verified": False,
        }
        if url:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if host in {"127.0.0.1", "localhost", "::1"}:
                endpoint_class = "local_http"
                state = "UNKNOWN"
            elif host == "mcp.supabase.com":
                endpoint_class = "remote_supabase_http"
                state = "UNKNOWN"
            elif parsed.scheme in {"http", "https"}:
                endpoint_class = "remote_http"
                state = "UNKNOWN"
            else:
                endpoint_class = "invalid"
                state = "FAIL"
            entry.update(
                {
                    "transport_class": "http",
                    "endpoint_class": endpoint_class,
                    "host_class": endpoint_class,
                    "has_headers": isinstance(server.get("headers"), dict),
                    "command_present": None,
                    "state": state,
                }
            )
        elif command:
            present = _command_present(command, root)
            state = "PASS" if present else "DEGRADED"
            entry.update(
                {
                    "transport_class": "stdio",
                    "command_kind": _command_kind(command),
                    "command_present": present,
                    "args_count": len(server.get("args") or []),
                    "state": state,
                }
            )
        else:
            entry.update({"transport_class": "unknown", "state": "FAIL"})

        servers[name] = entry
        server_states.append(str(entry["state"]))

    state = max(server_states, key=_state_weight) if server_states else "OFFLINE"
    return (
        {
            "state": state,
            "config_path": _rel(mcp_path, root),
            "config_present": True,
            "config_inspected": True,
            "server_count": len(servers),
            "servers": servers,
            "live_verification_performed": False,
            "live_authority_claimed": False,
        },
        findings,
    )


def _classify_supabase(
    environment: dict[str, Any],
    mcp: dict[str, Any],
    root: Path,
) -> dict[str, Any]:
    tracked = environment.get("tracked_keys", {})
    has_url = bool(tracked.get("SUPABASE_URL", {}).get("process")) or bool(
        tracked.get("SUPABASE_URL", {}).get("files")
    )
    has_project_ref = bool(
        tracked.get("SUPABASE_PROJECT_REF", {}).get("process")
    ) or bool(tracked.get("SUPABASE_PROJECT_REF", {}).get("files"))
    has_pat = bool(tracked.get("SUPABASE_PAT", {}).get("process")) or bool(
        tracked.get("SUPABASE_PAT", {}).get("files")
    )
    mcp_has_supabase = "supabase" in (mcp.get("servers") or {})
    cli_present = _command_present("supabase", root)
    state = (
        "UNKNOWN"
        if any((has_url, has_project_ref, has_pat, mcp_has_supabase))
        else "OFFLINE"
    )
    return {
        "state": state,
        "static_config_present": any((has_url, has_project_ref, mcp_has_supabase)),
        "credential_key_presence": {
            "SUPABASE_PAT": has_pat,
            "SUPABASE_URL": has_url,
            "SUPABASE_PROJECT_REF": has_project_ref,
        },
        "cli_present": cli_present,
        "mcp_server_configured": mcp_has_supabase,
        "live_verification_performed": False,
        "live_authority_claimed": False,
    }


def _classify_baseline(root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    lock_path = root / "backend" / "supabase" / "baseline_v2_slots.lock.json"
    baseline_dir = root / "backend" / "supabase" / "baseline_v2_slots"
    if not lock_path.is_file():
        return (
            {
                "state": "FAIL",
                "lock_path": _rel(lock_path, root),
                "lock_present": False,
                "baseline_dir_present": baseline_dir.is_dir(),
                "replay_performed": False,
            },
            findings,
        )
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.append(
            _finding(
                "proven",
                "Baseline V2 lock is invalid JSON",
                evidence=[f"{_rel(lock_path, root)}:{exc.lineno}"],
            )
        )
        return (
            {
                "state": "FAIL",
                "lock_path": _rel(lock_path, root),
                "lock_present": True,
                "baseline_dir_present": baseline_dir.is_dir(),
                "replay_performed": False,
            },
            findings,
        )

    slots = lock.get("slots") if isinstance(lock.get("slots"), list) else []
    profiles = sorted((lock.get("execution_profiles") or {}).keys())
    file_entries = (
        sorted(path for path in baseline_dir.glob("V2_*.sql"))
        if baseline_dir.is_dir()
        else []
    )
    locked_names = [
        str(item.get("filename")) for item in slots if isinstance(item, dict)
    ]
    file_names = [path.name for path in file_entries]
    mismatches: list[str] = []
    if locked_names != file_names:
        mismatches.append("slot_sequence_mismatch")
    for item in slots:
        if not isinstance(item, dict):
            mismatches.append("invalid_slot_entry")
            continue
        rel_path = str(item.get("path") or "")
        expected_hash = str(item.get("sha256") or "")
        if not rel_path or not expected_hash:
            mismatches.append("slot_missing_path_or_hash")
            continue
        path = root / rel_path
        if not path.is_file():
            mismatches.append("slot_file_missing")
            continue
        try:
            actual_hash = _sha256_lf(path)
        except UnicodeDecodeError:
            mismatches.append("slot_file_decode_error")
            continue
        if actual_hash != expected_hash:
            mismatches.append("slot_hash_mismatch")

    state = "PASS" if baseline_dir.is_dir() and not mismatches else "FAIL"
    return (
        {
            "state": state,
            "lock_path": _rel(lock_path, root),
            "lock_present": True,
            "manifest_version": lock.get("manifest_version"),
            "status": lock.get("status"),
            "baseline_dir": lock.get("baseline_dir"),
            "baseline_dir_present": baseline_dir.is_dir(),
            "locked_slot_count": len(slots),
            "file_slot_count": len(file_entries),
            "profiles": profiles,
            "mismatches": sorted(set(mismatches)),
            "replay_performed": False,
            "live_verification_performed": False,
        },
        findings,
    )


def _classify_runtime(root: Path) -> dict[str, Any]:
    startup = root / "backend" / "bootstrap" / "run_server.py"
    return {
        "state": "UNKNOWN" if startup.is_file() else "FAIL",
        "canonical_startup_present": startup.is_file(),
        "canonical_startup": _rel(startup, root),
        "backend_started": False,
        "readiness_checked": False,
        "live_verification_performed": False,
    }


def _classify_fly(root: Path) -> dict[str, Any]:
    fly_toml = root / "fly.toml"
    cli_present = _command_present("fly", root) or _command_present("flyctl", root)
    if fly_toml.is_file() or cli_present:
        state = "UNKNOWN"
    else:
        state = "OFFLINE"
    return {
        "state": state,
        "fly_toml_present": fly_toml.is_file(),
        "cli_present": cli_present,
        "live_verification_performed": False,
        "live_authority_claimed": False,
        "deployment_allowed": False,
    }


def _classify_ci(root: Path) -> dict[str, Any]:
    workflow_dir = root / ".github" / "workflows"
    workflow_files = sorted(workflow_dir.glob("*.yml")) if workflow_dir.is_dir() else []
    in_ci = str(os.environ.get("CI") or "").strip().lower() in {"1", "true", "yes"}
    return {
        "state": "UNKNOWN" if workflow_files or in_ci else "OFFLINE",
        "in_ci": in_ci,
        "workflow_dir_present": workflow_dir.is_dir(),
        "workflow_count": len(workflow_files),
        "secret_values_printed": False,
    }


def _classify_offline() -> dict[str, Any]:
    return {
        "state": "PASS",
        "no_authority_mode_supported": True,
        "mutation_allowed": False,
        "live_claims_allowed": False,
    }


def _probe_runtime_http(
    root: Path,
    options: LiveReadOnlyOptions,
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    del root
    started = time.perf_counter()
    probe_id = "runtime_http.healthz_readyz"
    target_class = _target_class_for_url(options.api_base_url)
    if not options.api_base_url:
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class=target_class,
            evidence=["api_base_url_required"],
        )
    if target_class == "invalid":
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="unsafe_target",
            target_class=target_class,
            evidence=["api_base_url_invalid"],
        )
    target_match = _url_matches_target(options.api_base_url, options.target)
    if not target_match:
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=target_class,
            evidence=["api_base_url_target_mismatch"],
        )

    base = options.api_base_url.rstrip("/") + "/"
    try:
        health = runners.http_get(urljoin(base, "healthz"), options.timeout_ms)
        ready = runners.http_get(urljoin(base, "readyz"), options.timeout_ms)
    except TimeoutError:
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="timeout",
            target_class=target_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["runtime_http_timeout"],
        )
    except ConnectionError:
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="network_failure",
            target_class=target_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["runtime_http_network_failure"],
        )
    except Exception:
        return _live_failure(
            "runtime_http",
            probe_id=probe_id,
            failure_class="unexpected_response",
            target_class=target_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["runtime_http_unexpected_exception"],
        )

    statuses = [health.status_code, ready.status_code]
    if all(200 <= status <= 299 for status in statuses):
        return _live_result(
            "runtime_http",
            "PASS",
            probe_id=probe_id,
            live_verified=True,
            target_class=target_class,
            target_match=True,
            failure_class=None,
            status_class="2xx",
            duration_ms=_duration_ms(started),
            evidence=["GET /healthz", "GET /readyz"],
        )

    failing_status = next(
        (status for status in statuses if not 200 <= status <= 299), None
    )
    return _live_failure(
        "runtime_http",
        probe_id=probe_id,
        failure_class=_failure_class_for_status(failing_status),
        target_class=target_class,
        target_match=True,
        status_class=_status_class(failing_status),
        duration_ms=_duration_ms(started),
        evidence=["runtime_http_partial_or_failed_status"],
    )


def _verify_startup_database_readonly() -> dict[str, object]:
    from backend.bootstrap import run_worker
    from backend.scripts.bootstrap_gate import ensure_runtime_execution_ready

    with redirect_stdout(io.StringIO()):
        ensure_runtime_execution_ready()
        return run_worker._run_with_timeout(
            "startup_database_runtime_verify",
            run_worker.WORKER_RUNTIME_VERIFY_WALL_TIMEOUT_SECONDS,
            run_worker._verify_runtime_with_worker_timeouts,
        )


def _expected_baseline_schema_hash(root: Path) -> str | None:
    lock_path = root / "backend" / "supabase" / "baseline_v2_slots.lock.json"
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    verification = lock.get("schema_verification")
    if not isinstance(verification, dict):
        return None
    expected_hash = verification.get("expected_schema_hash")
    return (
        str(expected_hash) if isinstance(expected_hash, str) and expected_hash else None
    )


def _startup_database_verification_error(
    root: Path,
    baseline_status: dict[str, object],
) -> str | None:
    if str(baseline_status.get("mode") or "") != "V2":
        return "baseline_mode_not_v2"
    if str(baseline_status.get("profile") or "") != "hosted_supabase":
        return "baseline_profile_not_hosted_supabase"
    if str(baseline_status.get("state") or "") != "verified":
        return "baseline_runtime_not_verified"

    schema_hash = str(baseline_status.get("schema_hash") or "")
    if not schema_hash:
        return "baseline_schema_hash_missing"
    expected_hash = _expected_baseline_schema_hash(root)
    if not expected_hash:
        return "baseline_expected_schema_hash_missing"
    if schema_hash != expected_hash:
        return "baseline_schema_hash_mismatch"
    return None


def _ratified_release_selectors(
    options: LiveReadOnlyOptions,
) -> tuple[Path | None, str, str, str]:
    artifact_root = options.ratified_release_artifact_root
    if artifact_root is not None:
        artifact_root = Path(artifact_root).expanduser().resolve()
    return (
        artifact_root,
        str(os.environ.get("RATIFIED_RELEASE_AUTHORITY_ID") or "").strip(),
        str(os.environ.get("RATIFIED_RELEASE_ARTIFACT_COMMIT") or "").strip(),
        str(os.environ.get("RATIFIED_RELEASE_TARGET_SLOT") or "").strip(),
    )


def _ratified_release_binding_failure(
    *,
    database_class: str,
    probe_id: str,
    started: float,
    failure_class: str,
    evidence: list[str],
) -> dict[str, Any]:
    return _live_failure(
        "startup_database",
        probe_id=probe_id,
        failure_class=failure_class,
        target_class=database_class,
        target_match=True,
        duration_ms=_duration_ms(started),
        evidence=evidence,
    )


def _ratified_release_lock_matches_authority(
    lock: dict[str, Any],
    entries: list[dict[str, Any]],
    authority: Mapping[str, object],
    *,
    target_slot: int,
) -> bool:
    from backend.bootstrap import baseline_v2_cutover

    predecessor_slot_value = authority.get("predecessor_slot")
    if isinstance(predecessor_slot_value, bool) or not isinstance(
        predecessor_slot_value, (int, str)
    ):
        return False
    try:
        predecessor_slot = int(predecessor_slot_value)
    except ValueError:
        return False
    entries_by_slot = {int(entry["slot"]): entry for entry in entries}
    predecessor = entries_by_slot.get(predecessor_slot)
    target = entries_by_slot.get(target_slot)
    if (
        predecessor_slot != target_slot - 1
        or predecessor is None
        or target is None
        or not entries
        or int(entries[-1]["slot"]) != target_slot
    ):
        return False

    predecessor_expected = {
        "state_hash": authority.get("predecessor_cutover_state_hash"),
        "counts": authority.get("predecessor_counts"),
    }
    target_expected = {
        "state_hash": authority.get("cutover_state_hash"),
        "counts": authority.get("target_counts"),
    }
    if not isinstance(predecessor_expected["counts"], dict) or not isinstance(
        target_expected["counts"], dict
    ):
        return False

    schema_verification = lock.get("schema_verification")
    if not isinstance(schema_verification, dict):
        return False

    return bool(
        str(predecessor["filename"])
        == str(authority.get("predecessor_terminal_filename") or "")
        and str(predecessor["sha256"])
        == str(authority.get("predecessor_slot_sha256") or "")
        and baseline_v2_cutover._state_equals(
            {
                "state_hash": predecessor["post_state_hash"],
                "counts": predecessor["post_counts"],
            },
            predecessor_expected,
        )
        and str(target["filename"])
        == str(authority.get("terminal_slot_filename") or "")
        and str(target["path"]) == str(authority.get("terminal_slot_path") or "")
        and str(target["sha256"]) == str(authority.get("slot_sha256") or "")
        and baseline_v2_cutover._state_equals(
            {
                "state_hash": target["post_state_hash"],
                "counts": target["post_counts"],
            },
            target_expected,
        )
        and str(schema_verification.get("expected_schema_hash") or "")
        == str(authority.get("runtime_schema_hash") or "")
    )


def _read_ratified_predecessor_fingerprints(database_url: str) -> dict[str, Any]:
    from backend.bootstrap import baseline_v2, baseline_v2_cutover

    def _read() -> dict[str, Any]:
        with baseline_v2_cutover._connect_with_prestate_fingerprint_timeouts(
            database_url
        ) as conn:
            if not bool(getattr(conn, "autocommit", False)):
                raise RuntimeError(
                    "ratified predecessor timeout probe requires autocommit"
                )
            timeout_proof = baseline_v2_cutover._enforce_effective_prestate_timeouts(
                conn
            )
            conn.execute("BEGIN READ ONLY")
            fingerprint_succeeded = False
            try:
                transaction_read_only = (
                    str(
                        baseline_v2._scalar(
                            conn,
                            "select current_setting('transaction_read_only')",
                        )
                        or ""
                    )
                    .strip()
                    .lower()
                )
                if transaction_read_only not in {"on", "true", "1"}:
                    raise RuntimeError(
                        "ratified predecessor fingerprint transaction is not read-only"
                    )
                runtime_state = {
                    "schema_hash": baseline_v2._schema_fingerprint(conn),
                    "counts": baseline_v2._schema_counts(conn),
                }
                cutover_state = baseline_v2_cutover._read_schema_state(conn)
                fingerprint_succeeded = True
                return {
                    "runtime_state": runtime_state,
                    "cutover_state": cutover_state,
                    "timeout_proof": timeout_proof,
                    "transaction_read_only": True,
                }
            finally:
                baseline_v2._rollback_readonly_transaction(
                    conn,
                    schema_verification_succeeded=fingerprint_succeeded,
                )

    return baseline_v2_cutover._run_with_timeout(
        "ratified_predecessor_runtime_fingerprint",
        baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_TIMEOUT_SECONDS,
        _read,
    )


_DERIVED_RUNTIME_AUTHORITY_MARKER = "AVELI_DERIVED_RUNTIME_AUTHORITY_V1="
_DERIVED_RUNTIME_AUTHORITY_SOURCE = r"""
import contextlib
import hashlib
import io
import json
import os
import re
from urllib.parse import unquote, urlparse

from backend.bootstrap import baseline_v2, baseline_v2_cutover

MARKER = "AVELI_DERIVED_RUNTIME_AUTHORITY_V1="


def _valid_ref(value):
    candidate = str(value or "").strip().lower()
    return candidate if re.fullmatch(r"[a-z0-9]{20}", candidate) else None


def _url_ref(value):
    try:
        host = str(urlparse(str(value or "")).hostname or "").lower()
    except ValueError:
        return None
    suffix = ".supabase.co"
    if host.endswith(suffix):
        return _valid_ref(host[: -len(suffix)].split(".")[-1])
    return None


def _database_ref(value):
    try:
        parsed = urlparse(str(value or ""))
    except ValueError:
        return None
    host = str(parsed.hostname or "").lower()
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return _valid_ref(host[3 : -len(".supabase.co")])
    username = unquote(str(parsed.username or ""))
    if username.startswith("postgres."):
        return _valid_ref(username.split(".", 1)[1])
    return None


database_url = os.environ.get("DATABASE_URL")
supabase_database_url = os.environ.get("SUPABASE_DB_URL")
runtime_refs = {}
database_ref = _database_ref(database_url)
if database_ref:
    runtime_refs["DATABASE_URL"] = database_ref
supabase_database_ref = _database_ref(supabase_database_url)
if supabase_database_ref:
    runtime_refs["SUPABASE_DB_URL"] = supabase_database_ref
supabase_url_ref = _url_ref(os.environ.get("SUPABASE_URL"))
if supabase_url_ref:
    runtime_refs["SUPABASE_URL"] = supabase_url_ref
declared_ref = _valid_ref(os.environ.get("SUPABASE_PROJECT_REF"))
if declared_ref:
    runtime_refs["SUPABASE_PROJECT_REF"] = declared_ref

if not database_url:
    raise RuntimeError("DATABASE_URL is missing")

database_digest = hashlib.sha256(database_url.encode("utf-8")).digest()
supabase_database_digest = (
    hashlib.sha256(supabase_database_url.encode("utf-8")).digest()
    if supabase_database_url
    else None
)

with contextlib.redirect_stdout(io.StringIO()):
    with baseline_v2_cutover._connect_with_prestate_fingerprint_timeouts(
        database_url
    ) as conn:
        if not bool(getattr(conn, "autocommit", False)):
            raise RuntimeError("predecessor probe requires autocommit")
        timeout_proof = baseline_v2_cutover._enforce_effective_prestate_timeouts(
            conn
        )
        conn.execute("BEGIN READ ONLY")
        fingerprint_succeeded = False
        try:
            transaction_read_only = str(
                baseline_v2._scalar(
                    conn,
                    "select current_setting('transaction_read_only')",
                )
                or ""
            ).strip().lower()
            if transaction_read_only not in {"on", "true", "1"}:
                raise RuntimeError("predecessor probe transaction is not read-only")
            runtime_state = {
                "schema_hash": baseline_v2._schema_fingerprint(conn),
                "counts": baseline_v2._schema_counts(conn),
            }
            cutover_state = baseline_v2_cutover._read_schema_state(conn)
            fingerprint_succeeded = True
        finally:
            baseline_v2._rollback_readonly_transaction(
                conn,
                schema_verification_succeeded=fingerprint_succeeded,
            )

payload = {
    "app_env": str(os.environ.get("APP_ENV") or "").strip().lower(),
    "fly_app_name": str(os.environ.get("FLY_APP_NAME") or "").strip(),
    "database_class": "hosted_supabase" if database_ref else "remote_other",
    "runtime_project_refs": runtime_refs,
    "database_secret_digest_equality": bool(
        supabase_database_digest is not None
        and database_digest == supabase_database_digest
    ),
    "runtime_state": runtime_state,
    "cutover_state": cutover_state,
    "timeout_proof": timeout_proof,
    "transaction_read_only": True,
}
print(MARKER + json.dumps(payload, sort_keys=True, separators=(",", ":")))
""".strip()


def _read_ratified_predecessor_fingerprints_from_fly(
    *,
    expected_fly_app: str,
    timeout_ms: int,
    schema_verification: dict[str, Any] | None = None,
) -> dict[str, Any]:
    source = _DERIVED_RUNTIME_AUTHORITY_SOURCE
    if schema_verification is not None:
        # Ordinary code-only releases must also run the complete candidate
        # schema/ACL contract remotely, without exporting database credentials.
        verification_json = json.dumps(schema_verification, sort_keys=True)
        if (source.count('            cutover_state = baseline_v2_cutover._read_schema_state(conn)') != 1
            or source.count('    "transaction_read_only": True,') != 1):
            raise RuntimeError('remote schema verification injection point changed')
        source = source.replace(
            '            cutover_state = baseline_v2_cutover._read_schema_state(conn)',
            f'            baseline_v2._verify_v2_schema(conn, verification=json.loads({verification_json!r}))\n'
            '            cutover_state = baseline_v2_cutover._read_schema_state(conn)',
        ).replace('    "transaction_read_only": True,', '    "transaction_read_only": True,\n    "schema_verified": True,')
    encoded_source = base64.b64encode(
        source.encode("utf-8")
    ).decode("ascii")
    remote_command = (
        "python -c \"import base64;exec(base64.b64decode('" + encoded_source + "'))\""
    )
    completed = subprocess.run(
        [
            "fly",
            "ssh",
            "console",
            "--app",
            expected_fly_app,
            "--process-group",
            "app",
            "--region",
            "fra",
            "--quiet",
            "--command",
            remote_command,
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
        timeout=max(1.0, timeout_ms / 1000.0),
    )
    if completed.returncode != 0:
        raise RuntimeError("derived runtime authority command failed")
    marker_lines = [
        line
        for line in completed.stdout.splitlines()
        if line.startswith(_DERIVED_RUNTIME_AUTHORITY_MARKER)
    ]
    if len(marker_lines) != 1:
        raise RuntimeError("derived runtime authority evidence is missing")
    payload = json.loads(marker_lines[0][len(_DERIVED_RUNTIME_AUTHORITY_MARKER) :])
    if not isinstance(payload, dict):
        raise RuntimeError("derived runtime authority evidence is invalid")
    return payload


def _probe_dipl_b184_startup_database(root, options, *, database_class, probe_id, started):
    if not os.environ.get("DIPL_B184_MODE"):
        return None
    return _ratified_release_binding_failure(
        database_class=database_class, probe_id=probe_id, started=started,
        failure_class="target_mismatch", evidence=["private_release_unsupported"],
    )


def _probe_ratified_exact_next_startup_database(
    root: Path,
    options: LiveReadOnlyOptions,
    *,
    database_class: str,
    probe_id: str,
    started: float,
    expected_supabase_project_ref: str | None,
) -> dict[str, Any] | None:
    (
        artifact_root,
        authority_id,
        artifact_commit,
        raw_target_slot,
    ) = _ratified_release_selectors(options)
    selector_presence = {
        "artifact_root": artifact_root is not None,
        "authority_id": bool(authority_id),
        "artifact_commit": bool(artifact_commit),
        "target_slot": bool(raw_target_slot),
    }
    if not any(selector_presence.values()):
        return None

    missing = sorted(name for name, present in selector_presence.items() if not present)
    if missing:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="dependency_missing",
            evidence=[
                "ratified_release_binding_incomplete",
                *(f"ratified_release_{name}_missing" for name in missing),
            ],
        )

    try:
        target_slot = int(raw_target_slot, 10)
    except ValueError:
        target_slot = -1
    if target_slot <= 1:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="target_mismatch",
            evidence=["ratified_release_target_slot_invalid"],
        )

    if artifact_root is None or not artifact_root.is_dir():
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="dependency_missing",
            evidence=["ratified_release_artifact_root_missing"],
        )

    from backend.bootstrap import baseline_v2_cutover

    try:
        from backend.bootstrap import release_artifact_preflight

        release_artifact_preflight.verify_release_artifact(
            root,
            artifact_root,
            authority_id=authority_id,
            artifact_commit=artifact_commit,
            target_slot=target_slot,
        )
    except Exception:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="target_mismatch",
            evidence=["ratified_release_static_artifact_verification_failed"],
        )

    try:
        authority = release_artifact_preflight.resolve_authorized_release(
            root,
            authority_id=authority_id,
            artifact_commit=artifact_commit,
            target_slot=target_slot,
        )
    except Exception:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="target_mismatch",
            evidence=["ratified_release_authority_binding_mismatch"],
        )

    try:
        lock_path = (
            artifact_root / "backend" / "supabase" / "baseline_v2_slots.lock.json"
        )
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        entries = baseline_v2_cutover._lock_slot_entries(lock)
    except Exception:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="unexpected_response",
            evidence=["ratified_release_lock_unreadable"],
        )

    try:
        artifact_matches_authority = _ratified_release_lock_matches_authority(
            lock,
            entries,
            authority,
            target_slot=target_slot,
        )
    except Exception:
        artifact_matches_authority = False
    if not artifact_matches_authority:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="target_mismatch",
            evidence=["ratified_release_artifact_authority_mismatch"],
        )

    database_url = os.environ.get("DATABASE_URL")
    derived_runtime_authority = not bool(database_url)
    verified_database_class = database_class
    try:
        if not database_url:
            fingerprints = _read_ratified_predecessor_fingerprints_from_fly(
                expected_fly_app=str(options.expected_fly_app or ""),
                timeout_ms=options.timeout_ms,
            )
        else:
            with redirect_stdout(io.StringIO()):
                fingerprints = _read_ratified_predecessor_fingerprints(database_url)
        expected_runtime = {
            "schema_hash": authority["predecessor_runtime_schema_hash"],
            "counts": authority["predecessor_counts"],
        }
        runtime_matches = baseline_v2_cutover._runtime_state_equals(
            fingerprints["runtime_state"],
            expected_runtime,
        )
        transaction_read_only = fingerprints.get("transaction_read_only") is True
    except subprocess.TimeoutExpired:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="timeout",
            evidence=["derived_runtime_authority_timeout"],
        )
    except Exception:
        return _ratified_release_binding_failure(
            database_class=database_class,
            probe_id=probe_id,
            started=started,
            failure_class="unexpected_response",
            evidence=["ratified_release_predecessor_runtime_verification_failed"],
        )

    if derived_runtime_authority:
        runtime_refs = fingerprints.get("runtime_project_refs")
        if not isinstance(runtime_refs, dict):
            runtime_refs = {}
        normalized_refs = {
            str(key): str(value).strip()
            for key, value in runtime_refs.items()
            if str(value).strip()
        }
        required_ref_keys = {"DATABASE_URL", "SUPABASE_URL"}
        ref_values = set(normalized_refs.values())
        derived_target_error: str | None = None
        if fingerprints.get("app_env") not in PRODUCTION_ENV_VALUES:
            derived_target_error = "derived_runtime_production_app_env_mismatch"
        elif fingerprints.get("fly_app_name") != options.expected_fly_app:
            derived_target_error = "derived_runtime_fly_app_mismatch"
        elif fingerprints.get("database_class") != "hosted_supabase":
            derived_target_error = "derived_runtime_database_not_hosted_supabase"
        elif not required_ref_keys.issubset(normalized_refs):
            derived_target_error = "derived_runtime_project_ref_missing"
        elif len(ref_values) != 1:
            derived_target_error = "derived_runtime_project_ref_mismatch"
        elif expected_supabase_project_ref and ref_values != {
            expected_supabase_project_ref
        }:
            derived_target_error = "derived_runtime_expected_project_ref_mismatch"
        elif fingerprints.get("database_secret_digest_equality") is not True:
            derived_target_error = "derived_runtime_database_secret_digest_mismatch"
        if derived_target_error is not None:
            return _ratified_release_binding_failure(
                database_class=database_class,
                probe_id=probe_id,
                started=started,
                failure_class="target_mismatch",
                evidence=[derived_target_error],
            )
        verified_database_class = "hosted_supabase"

    if not transaction_read_only:
        return _ratified_release_binding_failure(
            database_class=verified_database_class,
            probe_id=probe_id,
            started=started,
            failure_class="read_only_enforcement_failed",
            evidence=["ratified_release_predecessor_readonly_transaction_not_verified"],
        )
    if not runtime_matches:
        return _ratified_release_binding_failure(
            database_class=verified_database_class,
            probe_id=probe_id,
            started=started,
            failure_class="target_mismatch",
            evidence=["ratified_release_predecessor_runtime_fingerprint_mismatch"],
        )

    try:
        prestate = {
            "pre_state": fingerprints["cutover_state"],
            "prestate_timeout_proof": fingerprints["timeout_proof"],
        }
        expected_predecessor = {
            "state_hash": authority["predecessor_cutover_state_hash"],
            "counts": authority["predecessor_counts"],
        }
        if not baseline_v2_cutover._state_equals(
            prestate["pre_state"],
            expected_predecessor,
        ):
            return _ratified_release_binding_failure(
                database_class=verified_database_class,
                probe_id=probe_id,
                started=started,
                failure_class="target_mismatch",
                evidence=["ratified_release_predecessor_fingerprint_mismatch"],
            )
        lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
        plan = baseline_v2_cutover._build_cutover_plan(
            entries,
            prestate["pre_state"],
            database_label="production DB",
            alternate_lineages=lineages,
        )
    except Exception:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unexpected_response",
            target_class=verified_database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["ratified_release_prestate_verification_failed"],
        )

    current_slot = int(plan["current_slot"]["slot"])
    artifact_slot = int(plan["artifact_slot"]["slot"])
    planned_target_slot = int(plan["target_slot"]["slot"])
    if (
        plan.get("action") != "apply"
        or current_slot != target_slot - 1
        or artifact_slot != target_slot
        or planned_target_slot != target_slot
    ):
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=verified_database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["ratified_release_exact_next_plan_mismatch"],
        )

    evidence = [
        "runtime_execution_gate",
        "ratified_release_static_artifact_verified",
        "ratified_release_authority_binding_verified",
        "ratified_release_artifact_lock_verified",
        "ratified_release_predecessor_runtime_fingerprint_verified",
        "ratified_release_predecessor_readonly_transaction_verified",
        "ratified_release_predecessor_fingerprint_verified",
        "ratified_exact_next_cutover_prestate",
        f"ratified_exact_next_current_slot_{current_slot:04d}",
        f"ratified_exact_next_artifact_slot_{artifact_slot:04d}",
        f"ratified_exact_next_target_slot_{planned_target_slot:04d}",
    ]
    if derived_runtime_authority:
        evidence.extend(
            [
                "derived_runtime_authority_verified",
                "runtime_app_env_verified",
                "runtime_fly_app_verified",
                "runtime_database_url_project_ref_verified",
                "runtime_supabase_url_project_ref_verified",
                "deployed_database_secret_digest_equality_verified",
            ]
        )
    if expected_supabase_project_ref or derived_runtime_authority:
        evidence.append("supabase_project_ref_verified")

    return _live_result(
        "startup_database",
        "PASS",
        probe_id=probe_id,
        live_verified=True,
        target_class=verified_database_class,
        target_match=True,
        failure_class=None,
        status_class=(
            "ratified_exact_next_derived_runtime_predecessor_verified"
            if derived_runtime_authority
            else "ratified_exact_next_predecessor_verified"
        ),
        duration_ms=_duration_ms(started),
        evidence=evidence,
    )


def _process_supabase_project_refs() -> dict[str, str]:
    refs: dict[str, str] = {}
    declared_ref = str(os.environ.get("SUPABASE_PROJECT_REF") or "").strip()
    if declared_ref:
        refs["SUPABASE_PROJECT_REF"] = declared_ref

    url_ref = _derive_supabase_ref_from_url(os.environ.get("SUPABASE_URL"))
    if url_ref:
        refs["SUPABASE_URL"] = url_ref

    for key in DB_URL_KEYS:
        db_ref = _derive_supabase_ref_from_db_url(os.environ.get(key))
        if db_ref:
            refs[key] = db_ref
    return refs


def _supabase_project_ref_verification_error(expected_ref: str | None) -> str | None:
    expected = str(expected_ref or "").strip()
    if not expected:
        return None

    refs = _process_supabase_project_refs()
    if not refs:
        return "supabase_project_ref_missing"
    if any(ref != expected for ref in refs.values()):
        return "supabase_project_ref_mismatch"
    return None


def _probe_same_terminal_fly_database(root: Path, options: LiveReadOnlyOptions, *, started: float) -> dict[str, Any]:
    """A code-only release: exact certified terminal, full read-only verification.

    This path cannot admit schema advancement or replace an artifact selector.
    Production identity, candidate schema, canonical noop plan and manifest
    certification must all agree. The deployed process retains every secret.
    """
    probe_id = 'startup_database.same_terminal_fly'
    try:
        if options.target != 'production' or options.expected_fly_app != EXPECTED_PRODUCTION_FLY_APP:
            raise ValueError('expected production target required')
        from backend.bootstrap import baseline_v2_cutover
        lock = json.loads((root / 'backend/supabase/baseline_v2_slots.lock.json').read_text('utf-8'))
        manifest = json.loads((root / 'governance/system_manifest.json').read_text('utf-8'))
        terminal = manifest['baseline_v2_authority_freeze']['mandatory_sequential_verified_deployment_governance']
        entries = baseline_v2_cutover._lock_slot_entries(lock)
        last = entries[-1]
        expected_ref = options.expected_supabase_project_ref
        if not expected_ref or terminal['verified_production_terminal_slot'] != last['slot']:
            raise ValueError('candidate is not the certified terminal')
        fingerprints = _read_ratified_predecessor_fingerprints_from_fly(
            expected_fly_app=options.expected_fly_app,timeout_ms=options.timeout_ms,
            schema_verification=lock['schema_verification'],
        )
        refs = fingerprints.get('runtime_project_refs', {})
        if (fingerprints.get('app_env') not in PRODUCTION_ENV_VALUES
            or fingerprints.get('fly_app_name') != EXPECTED_PRODUCTION_FLY_APP
            or fingerprints.get('database_class') != 'hosted_supabase'
            or not {'DATABASE_URL','SUPABASE_URL'}.issubset(refs)
            or set(refs.values()) != {expected_ref}
            or fingerprints.get('database_secret_digest_equality') is not True
            or fingerprints.get('transaction_read_only') is not True
            or fingerprints.get('schema_verified') is not True):
            raise ValueError('runtime identity or read-only verification failed')
        runtime = baseline_v2_cutover._runtime_target_state(lock)
        state = {'state_hash':last['post_state_hash'],'counts':last['post_counts']}
        if (terminal['verified_production_runtime_schema_hash'] != runtime['schema_hash']
            or terminal['verified_production_cutover_state_hash'] != state['state_hash']
            or not baseline_v2_cutover._runtime_state_equals(fingerprints['runtime_state'],runtime)
            or not baseline_v2_cutover._state_equals(fingerprints['cutover_state'],state)):
            raise ValueError('certified terminal fingerprint mismatch')
        plan = baseline_v2_cutover._build_cutover_plan(entries,fingerprints['cutover_state'],database_label='production DB',
            alternate_lineages=baseline_v2_cutover._branch_lineage_entries(lock,entries))
        if plan['action'] != 'noop' or plan['current_slot']['slot'] != last['slot'] or plan['target_slot']['slot'] != last['slot']:
            raise ValueError('code-only release requires canonical noop')
    except subprocess.TimeoutExpired:
        return _live_failure('startup_database',probe_id=probe_id,failure_class='timeout',target_class='hosted_supabase',duration_ms=_duration_ms(started),evidence=['same_terminal_fly_timeout'])
    except Exception:
        return _live_failure('startup_database',probe_id=probe_id,failure_class='target_mismatch',target_class='hosted_supabase',duration_ms=_duration_ms(started),evidence=['same_terminal_fly_verification_failed'])
    return _live_result('startup_database','PASS',probe_id=probe_id,live_verified=True,target_class='hosted_supabase',target_match=True,
        failure_class=None,status_class='verified',duration_ms=_duration_ms(started),
        evidence=['same_terminal_canonical_noop_verified','full_candidate_schema_verified_readonly','supabase_project_ref_verified','production_terminal_certification_matched',
                  'derived_runtime_authority_verified','runtime_app_env_verified','runtime_fly_app_verified',
                  'runtime_database_url_project_ref_verified','runtime_supabase_url_project_ref_verified','deployed_database_secret_digest_equality_verified'])


def _probe_startup_database(
    root: Path,
    options: LiveReadOnlyOptions,
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    del runners
    started = time.perf_counter()
    probe_id = "startup_database.runtime_gate_baseline_v2"
    database_class = classify_db_url(os.environ.get("DATABASE_URL"))
    target = str(options.target or "").strip().lower()
    if target not in {"production", "staging"}:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=database_class,
            evidence=["supported_target_required"],
        )
    if not options.expected_fly_app:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class=database_class,
            evidence=["expected_fly_app_required"],
        )
    ratified_selectors = _ratified_release_selectors(options)
    if (target == 'production' and options.expected_fly_app == EXPECTED_PRODUCTION_FLY_APP
        and not os.environ.get('DATABASE_URL') and not any(bool(value) for value in ratified_selectors)
        and options.expected_supabase_project_ref and options.deployment_env_mode == 'process-only'):
        return _probe_same_terminal_fly_database(root,options,started=started)
    derived_ratified_runtime = (
        target == "production"
        and options.expected_fly_app == EXPECTED_PRODUCTION_FLY_APP
        and not os.environ.get("DATABASE_URL")
        and all(bool(value) for value in ratified_selectors)
    )
    if not derived_ratified_runtime and not _production_fly_app_matches(
        options.expected_fly_app
    ):
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=database_class,
            evidence=["fly_app_target_mismatch"],
        )
    b184_result = _probe_dipl_b184_startup_database(
        root, options, database_class=database_class, probe_id=probe_id, started=started,
    )
    if b184_result is not None:
        return b184_result
    ratified_exact_next_result = _probe_ratified_exact_next_startup_database(
        root,
        options,
        database_class=database_class,
        probe_id=probe_id,
        started=started,
        expected_supabase_project_ref=options.expected_supabase_project_ref,
    )
    if ratified_exact_next_result is not None:
        return ratified_exact_next_result
    app_env = _current_app_env()
    if target == "production" and app_env not in PRODUCTION_ENV_VALUES:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=database_class,
            evidence=["production_app_env_required"],
        )
    if target == "staging" and app_env not in STAGING_ENV_VALUES:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=database_class,
            evidence=["staging_app_env_required"],
        )
    if database_class != "hosted_supabase":
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unsafe_target",
            target_class=database_class,
            evidence=["hosted_supabase_database_required"],
        )
    if _has_transaction_pooler_session_state_conflict(os.environ.get("DATABASE_URL")):
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unsafe_target",
            target_class=database_class,
            evidence=["supabase_transaction_pooler_6543_conflicts_with_session_state"],
        )
    project_ref_error = _supabase_project_ref_verification_error(
        options.expected_supabase_project_ref
    )
    if project_ref_error is not None:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=database_class,
            target_match=False,
            evidence=[project_ref_error],
        )

    try:
        baseline_status = _verify_startup_database_readonly()
    except TimeoutError:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="timeout",
            target_class=database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["startup_database_timeout"],
        )
    except Exception as exc:
        if exc.__class__.__name__ == "WorkerBootstrapTimeout":
            return _live_failure(
                "startup_database",
                probe_id=probe_id,
                failure_class="timeout",
                target_class=database_class,
                target_match=True,
                duration_ms=_duration_ms(started),
                evidence=["startup_database_timeout"],
            )
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unexpected_response",
            target_class=database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["baseline_runtime_verification_failed"],
        )
    except SystemExit:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unexpected_response",
            target_class=database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["runtime_execution_gate_failed"],
        )

    verification_error = _startup_database_verification_error(root, baseline_status)
    if verification_error is not None:
        return _live_failure(
            "startup_database",
            probe_id=probe_id,
            failure_class="unexpected_response",
            target_class=database_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=[verification_error],
        )

    evidence = [
        "runtime_execution_gate",
        "verify_v2_runtime",
        "baseline_schema_hash_verified",
    ]
    if options.expected_supabase_project_ref:
        evidence.append("supabase_project_ref_verified")

    return _live_result(
        "startup_database",
        "PASS",
        probe_id=probe_id,
        live_verified=True,
        target_class=database_class,
        target_match=True,
        failure_class=None,
        status_class="verified",
        duration_ms=_duration_ms(started),
        evidence=evidence,
    )


def _configured_local_mcp_urls(root: Path, mcp_base_url: str) -> tuple[str, ...]:
    mcp_path = root / ".vscode" / "mcp.json"
    if not mcp_path.is_file():
        return ()
    try:
        config = json.loads(mcp_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ()
    servers = config.get("servers")
    if not isinstance(servers, dict):
        return ()
    parsed_base = urlparse(mcp_base_url)
    urls: list[str] = []
    for server in servers.values():
        if not isinstance(server, dict):
            continue
        url = str(server.get("url") or "")
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            continue
        if parsed.hostname.strip().lower() not in LOCAL_HTTP_HOSTS:
            continue
        if parsed.scheme != parsed_base.scheme or parsed.netloc != parsed_base.netloc:
            continue
        if parsed_base.path and parsed_base.path not in {"", "/"}:
            if parsed.path.rstrip("/") != parsed_base.path.rstrip("/"):
                continue
        urls.append(url)
    return tuple(sorted(set(urls)))


def _jsonrpc_response_ok(response: HttpProbeResponse) -> bool:
    if not 200 <= response.status_code <= 299:
        return False
    payload = response.json_payload
    if not isinstance(payload, dict):
        return False
    return "error" not in payload and (
        "result" in payload or payload.get("id") is not None
    )


def _probe_local_mcp_http(
    root: Path,
    options: LiveReadOnlyOptions,
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    started = time.perf_counter()
    probe_id = "local_mcp_http.initialize_tools_list"
    target_class = _target_class_for_url(options.mcp_base_url)
    if not options.mcp_base_url:
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class=target_class,
            evidence=["mcp_base_url_required"],
        )
    if target_class != "local_http":
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="unsafe_target",
            target_class=target_class,
            evidence=["mcp_base_url_must_be_localhost"],
        )
    if options.target != "local":
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class=target_class,
            evidence=["local_mcp_http_requires_local_target"],
        )

    endpoint_urls = _configured_local_mcp_urls(root, options.mcp_base_url)
    if not endpoint_urls:
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class=target_class,
            target_match=True,
            evidence=["no_configured_local_mcp_http_endpoints"],
        )

    try:
        for index, endpoint_url in enumerate(endpoint_urls):
            initialize = runners.http_post_json(
                endpoint_url,
                _jsonrpc_payload("initialize", f"live-readonly-{index}-initialize"),
                options.timeout_ms,
            )
            if not _jsonrpc_response_ok(initialize):
                return _live_failure(
                    "local_mcp_http",
                    probe_id=probe_id,
                    failure_class=_failure_class_for_status(initialize.status_code)
                    if initialize.status_code in {401, 403}
                    else "protocol_failure",
                    target_class=target_class,
                    target_match=True,
                    status_class=_status_class(initialize.status_code),
                    duration_ms=_duration_ms(started),
                    evidence=["mcp_initialize_failed"],
                )
            tools = runners.http_post_json(
                endpoint_url,
                _jsonrpc_payload("tools/list", f"live-readonly-{index}-tools-list"),
                options.timeout_ms,
            )
            if not _jsonrpc_response_ok(tools):
                return _live_failure(
                    "local_mcp_http",
                    probe_id=probe_id,
                    failure_class=_failure_class_for_status(tools.status_code)
                    if tools.status_code in {401, 403}
                    else "protocol_failure",
                    target_class=target_class,
                    target_match=True,
                    status_class=_status_class(tools.status_code),
                    duration_ms=_duration_ms(started),
                    evidence=["mcp_tools_list_failed"],
                )
    except TimeoutError:
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="timeout",
            target_class=target_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["local_mcp_http_timeout"],
        )
    except ConnectionError:
        return _live_failure(
            "local_mcp_http",
            probe_id=probe_id,
            failure_class="network_failure",
            target_class=target_class,
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["local_mcp_http_network_failure"],
        )

    return _live_result(
        "local_mcp_http",
        "PASS",
        probe_id=probe_id,
        live_verified=True,
        target_class=target_class,
        target_match=True,
        failure_class=None,
        status_class="2xx",
        duration_ms=_duration_ms(started),
        evidence=["jsonrpc initialize", "jsonrpc tools/list"],
    )


def _semantic_mcp_server_configs(root: Path) -> tuple[dict[str, Any], ...]:
    mcp_path = root / ".vscode" / "mcp.json"
    if not mcp_path.is_file():
        return ()
    try:
        config = json.loads(mcp_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ()
    servers = config.get("servers")
    if not isinstance(servers, dict):
        return ()
    matches: list[dict[str, Any]] = []
    for server in servers.values():
        if not isinstance(server, dict):
            continue
        command = str(server.get("command") or "")
        args = [str(arg) for arg in server.get("args") or []]
        if "semantic_search_server.py" in " ".join(args) or "semantic" in command:
            matches.append(server)
    return tuple(matches)


def _probe_semantic_mcp(
    root: Path,
    options: LiveReadOnlyOptions,
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    del runners
    started = time.perf_counter()
    probe_id = "semantic_mcp.static_interpreter_index"
    if options.target != "local":
        return _live_failure(
            "semantic_mcp",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class="local_stdio",
            evidence=["semantic_mcp_requires_local_target"],
        )
    configs = _semantic_mcp_server_configs(root)
    if not configs:
        return _live_failure(
            "semantic_mcp",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class="local_stdio",
            target_match=True,
            evidence=["semantic_mcp_config_missing"],
        )
    interpreter = _active_search_python(root)
    index_paths = (
        root / ".repo_index" / "index_manifest.json",
        root / ".repo_index" / "chunk_manifest.jsonl",
        root / ".repo_index" / "lexical_index",
        root / ".repo_index" / "chroma_db",
    )
    missing = []
    if not interpreter.is_file():
        missing.append("semantic_interpreter_missing")
    missing.extend(
        f"semantic_index_artifact_missing:{path.name}"
        for path in index_paths
        if not path.exists()
    )
    if missing:
        return _live_failure(
            "semantic_mcp",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class="local_stdio",
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=missing,
        )
    return _live_result(
        "semantic_mcp",
        "PASS",
        probe_id=probe_id,
        live_verified=True,
        target_class="local_stdio",
        target_match=True,
        failure_class=None,
        status_class="static_artifacts_present",
        duration_ms=_duration_ms(started),
        evidence=["semantic_interpreter_present", "semantic_index_artifacts_present"],
    )


def _probe_fly(
    root: Path,
    options: LiveReadOnlyOptions,
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    del root
    started = time.perf_counter()
    probe_id = "fly.auth_status_readonly"
    if not options.expected_fly_app:
        return _live_failure(
            "fly",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class="fly_app",
            evidence=["expected_fly_app_required"],
        )
    if options.target not in {"staging", "production"}:
        return _live_failure(
            "fly",
            probe_id=probe_id,
            failure_class="target_mismatch",
            target_class="fly_app",
            evidence=["fly_requires_staging_or_production_target"],
        )
    fly_command = shutil.which("fly") or shutil.which("flyctl")
    if not fly_command:
        return _live_failure(
            "fly",
            probe_id=probe_id,
            failure_class="dependency_missing",
            target_class="fly_app",
            target_match=True,
            evidence=["fly_cli_missing"],
        )
    try:
        auth = runners.command([fly_command, "auth", "whoami"], options.timeout_ms)
        if auth.returncode != 0:
            return _live_failure(
                "fly",
                probe_id=probe_id,
                failure_class="auth_failure",
                target_class="fly_app",
                target_match=True,
                status_class="command_nonzero",
                duration_ms=_duration_ms(started),
                evidence=["fly_auth_whoami_failed"],
            )
        status_result = runners.command(
            [fly_command, "status", "--app", options.expected_fly_app, "--json"],
            options.timeout_ms,
        )
        if status_result.returncode != 0:
            return _live_failure(
                "fly",
                probe_id=probe_id,
                failure_class="permission_failure",
                target_class="fly_app",
                target_match=True,
                status_class="command_nonzero",
                duration_ms=_duration_ms(started),
                evidence=["fly_status_failed"],
            )
    except subprocess.TimeoutExpired:
        return _live_failure(
            "fly",
            probe_id=probe_id,
            failure_class="timeout",
            target_class="fly_app",
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["fly_command_timeout"],
        )
    except TimeoutError:
        return _live_failure(
            "fly",
            probe_id=probe_id,
            failure_class="timeout",
            target_class="fly_app",
            target_match=True,
            duration_ms=_duration_ms(started),
            evidence=["fly_command_timeout"],
        )

    return _live_result(
        "fly",
        "PASS",
        probe_id=probe_id,
        live_verified=True,
        target_class="fly_app",
        target_match=True,
        failure_class=None,
        status_class="command_zero",
        duration_ms=_duration_ms(started),
        evidence=["fly auth whoami", "fly status --json"],
    )


LIVE_PROBES: dict[
    str,
    Callable[[Path, LiveReadOnlyOptions, LiveProbeRunners], dict[str, Any]],
] = {
    "runtime_http": _probe_runtime_http,
    "startup_database": _probe_startup_database,
    "local_mcp_http": _probe_local_mcp_http,
    "semantic_mcp": _probe_semantic_mcp,
    "fly": _probe_fly,
}


def _canonical_live_authorities(authorities: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        sorted({str(authority) for authority in authorities if str(authority)})
    )


def _process_only_deployment_env_mode_error(options: LiveReadOnlyOptions) -> str | None:
    if options.deployment_env_mode != "process-only":
        return None
    required_live_authorities = {"runtime_http", "startup_database", "fly"}
    requested_live_authorities = set(options.live_authorities or ())
    missing_live_authorities = sorted(
        required_live_authorities - requested_live_authorities
    )
    if not options.allow_live_readonly:
        return "--deployment-env-mode process-only requires --allow-live-readonly"
    if options.target != "production":
        return "--deployment-env-mode process-only requires --target production"
    if missing_live_authorities:
        return (
            "--deployment-env-mode process-only requires live authorities: "
            + ",".join(missing_live_authorities)
        )
    return None


def _authority_for_live_authority(live_authority: str) -> str | None:
    if live_authority == "runtime_http":
        return "runtime"
    if live_authority == "startup_database":
        return "database"
    if live_authority in {"local_mcp_http", "semantic_mcp"}:
        return "mcp"
    if live_authority == "fly":
        return "fly"
    return None


def _apply_live_result_to_authorities(
    authorities: dict[str, dict[str, Any]],
    result: dict[str, Any],
) -> None:
    parent_name = _authority_for_live_authority(str(result.get("authority") or ""))
    if parent_name is None:
        return
    parent = authorities.get(parent_name)
    if not isinstance(parent, dict):
        return
    live_section = parent.setdefault("live_readonly", {})
    if isinstance(live_section, dict):
        live_section[str(result["authority"])] = {
            "state": result.get("state"),
            "live_verified": result.get("live_verified"),
            "probe_id": result.get("probe_id"),
            "target_class": result.get("target_class"),
            "target_match": result.get("target_match"),
            "failure_class": result.get("failure_class"),
            "status_class": result.get("status_class"),
            "duration_ms": result.get("duration_ms"),
        }
    parent["live_verification_performed"] = True
    if result.get("state") == "FAIL":
        parent["state"] = "FAIL"
        parent["live_authority_claimed"] = False
    elif result.get("state") == "PASS" and parent_name in {
        "runtime",
        "database",
        "fly",
    }:
        parent["state"] = "PASS"
        parent["live_authority_claimed"] = True
    if parent_name == "runtime" and result.get("state") == "PASS":
        parent["readiness_checked"] = True
    if parent_name == "fly":
        parent["deployment_allowed"] = False
    if str(result.get("authority") or "") == "startup_database":
        _apply_startup_database_result_to_supabase(authorities, result)


def _apply_startup_database_result_to_supabase(
    authorities: dict[str, dict[str, Any]],
    result: dict[str, Any],
) -> None:
    evidence = {str(item) for item in (result.get("evidence") or [])}
    if result.get("state") == "PASS":
        database = authorities.get("database")
        if isinstance(database, dict):
            database["safe_class"] = result.get("target_class")
        if "derived_runtime_authority_verified" in evidence:
            environment = authorities.get("environment")
            production_authority = (
                environment.get("production_authority")
                if isinstance(environment, dict)
                else None
            )
            issues = (
                production_authority.get("issues")
                if isinstance(production_authority, dict)
                else None
            )
            if isinstance(environment, dict) and issues == []:
                environment["state"] = "PASS"
                environment["derived_runtime_authority_claimed"] = True
                live_section = environment.setdefault("live_readonly", {})
                if isinstance(live_section, dict):
                    live_section["startup_database"] = {
                        "state": "PASS",
                        "live_verified": True,
                        "probe_id": result.get("probe_id"),
                        "status_class": result.get("status_class"),
                    }
    supabase = authorities.get("supabase")
    if not isinstance(supabase, dict):
        return
    live_section = supabase.setdefault("live_readonly", {})
    if isinstance(live_section, dict):
        live_section["startup_database"] = {
            "state": result.get("state"),
            "live_verified": result.get("live_verified"),
            "probe_id": result.get("probe_id"),
            "target_class": result.get("target_class"),
            "target_match": result.get("target_match"),
            "failure_class": result.get("failure_class"),
            "status_class": result.get("status_class"),
            "duration_ms": result.get("duration_ms"),
        }
    supabase["live_verification_performed"] = True
    if result.get("state") == "PASS" and "supabase_project_ref_verified" in evidence:
        supabase["state"] = "PASS"
        supabase["live_authority_claimed"] = True
    elif result.get("state") == "FAIL" and evidence & {
        "supabase_project_ref_missing",
        "supabase_project_ref_mismatch",
    }:
        supabase["state"] = "FAIL"
        supabase["live_authority_claimed"] = False


def _run_live_readonly_probes(
    root: Path,
    options: LiveReadOnlyOptions,
    authorities: dict[str, dict[str, Any]],
    runners: LiveProbeRunners,
) -> dict[str, Any]:
    live_authorities = _canonical_live_authorities(options.live_authorities)
    timeout_ms = _safe_timeout_ms(options.timeout_ms)
    normalized_options = LiveReadOnlyOptions(
        allow_live_readonly=options.allow_live_readonly,
        live_authorities=live_authorities,
        target=options.target,
        api_base_url=options.api_base_url,
        mcp_base_url=options.mcp_base_url,
        expected_fly_app=options.expected_fly_app,
        expected_supabase_project_ref=options.expected_supabase_project_ref,
        timeout_ms=timeout_ms,
        ci_live_readonly=options.ci_live_readonly,
        deployment_env_mode=options.deployment_env_mode,
        ratified_release_artifact_root=(
            None
            if options.ratified_release_artifact_root is None
            else Path(options.ratified_release_artifact_root).expanduser().resolve()
        ),
    )
    live_results: dict[str, dict[str, Any]] = {}
    live = {
        "requested": bool(live_authorities),
        "allowed": bool(options.allow_live_readonly),
        "target": options.target or "unset",
        "timeout_ms": timeout_ms,
        "authorities": live_results,
    }
    if not live_authorities:
        return live

    in_ci = str(os.environ.get("CI") or "").strip().lower() in {"1", "true", "yes"}
    common_failure: tuple[str, str] | None = None
    if not options.allow_live_readonly:
        common_failure = ("permission_failure", "allow_live_readonly_required")
    elif in_ci and not options.ci_live_readonly:
        common_failure = ("permission_failure", "ci_live_readonly_required")
    elif options.target not in SUPPORTED_TARGETS:
        common_failure = ("target_mismatch", "target_required")

    for authority in live_authorities:
        if authority not in SUPPORTED_LIVE_AUTHORITIES:
            result = _live_failure(
                authority,
                probe_id=f"{authority}.unsupported",
                failure_class="dependency_missing",
                evidence=["unsupported_live_authority"],
            )
        elif common_failure is not None:
            failure_class, evidence = common_failure
            result = _live_failure(
                authority,
                probe_id=f"{authority}.precondition",
                failure_class=failure_class,
                evidence=[evidence],
            )
        else:
            result = LIVE_PROBES[authority](root, normalized_options, runners)
        live_results[authority] = result
        _apply_live_result_to_authorities(authorities, result)
    return live


def build_manifest(
    root: Path | None = None,
    *,
    mode: str = "audit",
    live_options: LiveReadOnlyOptions | None = None,
    probe_runners: LiveProbeRunners | None = None,
    required_capabilities: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"unsupported preflight mode: {mode}")

    root = (root or ROOT_DIR).resolve()
    live_options = live_options or LiveReadOnlyOptions()
    if live_options.deployment_env_mode not in SUPPORTED_DEPLOYMENT_ENV_MODES:
        raise ValueError(
            f"unsupported deployment env mode: {live_options.deployment_env_mode}"
        )
    process_only_error = _process_only_deployment_env_mode_error(live_options)
    if process_only_error is not None:
        raise ValueError(process_only_error)
    capability_scoped = required_capabilities is not None
    if capability_scoped:
        verification_plan = build_verification_plan(
            profile="capability",
            required_capabilities=required_capabilities or (),
        )
        effective_capabilities = verification_plan.required_capabilities
    else:
        # Compatibility for direct library callers written before CSVG. Canonical
        # command and runtime entrypoints always pass an explicit declaration.
        verification_plan = None
        effective_capabilities = ()

    required_set = set(effective_capabilities)
    required_mcp_servers = tuple(
        capability.removeprefix("mcp:")
        for capability in effective_capabilities
        if capability.startswith("mcp:")
    )
    if capability_scoped:
        live_capability_requirements = {
            "runtime_http": "local:backend-runtime",
            "startup_database": "external:remote-database",
            "fly": "external:fly",
        }
        for live_authority in live_options.live_authorities:
            if live_authority in {"local_mcp_http", "semantic_mcp"}:
                if not required_mcp_servers:
                    raise CapabilityDeclarationError(
                        f"live authority {live_authority} requires an exact mcp capability"
                    )
                continue
            required_capability = live_capability_requirements.get(live_authority)
            if required_capability and required_capability not in required_set:
                raise CapabilityDeclarationError(
                    f"live authority {live_authority} requires {required_capability}"
                )
    probe_runners = probe_runners or default_live_probe_runners()
    findings: list[dict[str, Any]] = []
    gates: list[dict[str, Any]] = [
        _gate("preflight.no_mutation", "PASS", evidence=["static classifier only"]),
    ]
    if live_options.live_authorities:
        gates.append(
            _gate(
                "preflight.explicit_live_readonly",
                "PASS",
                evidence=["live probes require explicit slice 3 flags"],
            )
        )
    else:
        gates.append(
            _gate(
                "preflight.no_live_claims",
                "PASS",
                evidence=["no live probes requested"],
            )
        )

    shell = _classify_shell(root)
    repo = _classify_repo(root)
    python = _classify_python(
        root,
        required_capabilities=effective_capabilities if capability_scoped else None,
    )
    environment, env_findings = _classify_environment(
        root,
        deployment_env_mode=(
            "process-only"
            if capability_scoped
            else live_options.deployment_env_mode
        ),
        inspect_environment_files=not capability_scoped,
    )
    findings.extend(env_findings)
    database_required = bool(
        required_set
        & {
            "local:database",
            "external:remote-database",
            "production:read-evidence",
            "production:mutation",
            "release:verification",
            "deployment:execute",
        }
    )
    database = (
        _classify_database(environment)
        if not capability_scoped or database_required
        else {
            **_not_required_authority("database"),
            "safe_class": "not_required",
            "surfaces": [],
        }
    )
    mcp, mcp_findings = _classify_mcp(
        root,
        required_servers=(required_mcp_servers if capability_scoped else None),
    )
    findings.extend(mcp_findings)
    supabase = (
        _classify_supabase(environment, mcp, root)
        if not capability_scoped or "external:supabase" in required_set
        else _not_required_authority("external:supabase")
    )
    baseline, baseline_findings = _classify_baseline(root)
    findings.extend(baseline_findings)

    def external_authority(capability: str) -> dict[str, Any]:
        if not capability_scoped:
            return {"state": "UNKNOWN", "capability": capability}
        if capability in required_set:
            return {
                "state": "UNKNOWN",
                "required": True,
                "capability": capability,
                "live_verification_performed": False,
            }
        return _not_required_authority(capability)

    provider_required = any(
        capability.startswith("external:provider:")
        for capability in effective_capabilities
    )
    production_required = bool(
        required_set & {"production:read-evidence", "production:mutation"}
    )

    authorities = {
        "shell": shell,
        "repo": repo,
        "python": python,
        "environment": environment,
        "runtime": (
            _classify_runtime(root)
            if not capability_scoped or "local:backend-runtime" in required_set
            else _not_required_authority("local:backend-runtime")
        ),
        "database": database,
        "mcp": mcp,
        "supabase": supabase,
        "stripe": external_authority("external:stripe"),
        "baseline": baseline,
        "fly": (
            _classify_fly(root)
            if not capability_scoped or "external:fly" in required_set
            else _not_required_authority("external:fly")
        ),
        "remote_database": external_authority("external:remote-database"),
        "provider": (
            {"state": "UNKNOWN", "required": True}
            if provider_required
            else _not_required_authority("external:provider")
        ),
        "release": external_authority("release:verification"),
        "deployment": external_authority("deployment:execute"),
        "production": (
            {"state": "UNKNOWN", "required": True}
            if production_required
            else _not_required_authority("production")
        ),
        "ci": _classify_ci(root),
        "offline": _classify_offline(),
    }
    live = _run_live_readonly_probes(root, live_options, authorities, probe_runners)

    if database["safe_class"] == "conflict":
        findings.append(
            _finding(
                "proven",
                "DB URL surfaces contain more than one non-missing safe class",
                evidence=["authorities.database.surfaces"],
            )
        )
    if mcp.get("state") in {"DEGRADED", "FAIL"}:
        findings.append(
            _finding(
                "proven",
                "One or more MCP servers are statically unavailable or invalid",
                evidence=["authorities.mcp.servers"],
            )
        )

    gates.append(
        _gate(
            "baseline.lock_only",
            baseline["state"],
            evidence=[baseline.get("lock_path", "")],
            blocking_reasons=baseline.get("mismatches", []),
        )
    )

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now_iso(),
        "mode": mode,
        "verification_class": (
            "capability_scoped" if capability_scoped else "legacy_library_compatibility"
        ),
        "required_capabilities": list(effective_capabilities),
        "overall_state": _overall_state(authorities),
        "mutation_allowed": False,
        "secret_values_printed": False,
        "authorities": authorities,
        "live": live,
        "gates": gates,
        "findings": findings,
    }
    return manifest


class PreflightGateError(RuntimeError):
    def __init__(self, gate_result: dict[str, Any]) -> None:
        self.gate_result = gate_result
        super().__init__(format_gate_failure(gate_result))


def _authority_state(manifest: dict[str, Any], authority: str) -> str:
    authorities = manifest.get("authorities") or {}
    item = authorities.get(authority) if isinstance(authorities, dict) else None
    if not isinstance(item, dict):
        return "FAIL"
    return str(item.get("state") or "UNKNOWN")


def _authority(manifest: dict[str, Any], authority: str) -> dict[str, Any]:
    authorities = manifest.get("authorities") or {}
    item = authorities.get(authority) if isinstance(authorities, dict) else None
    return item if isinstance(item, dict) else {}


def _declared_capabilities(manifest: dict[str, Any]) -> set[str] | None:
    if manifest.get("verification_class") != "capability_scoped":
        return None
    values = manifest.get("required_capabilities")
    if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
        return set()
    return set(values)


def _append_capability_scope_blockers(
    manifest: dict[str, Any],
    gate_id: str,
    blockers: list[dict[str, str]],
) -> None:
    declared = _declared_capabilities(manifest)
    if declared is None:
        return

    exact_requirements: dict[str, set[str]] = {
        "backend_startup": {"local:database", "local:backend-runtime"},
        "production_backend_startup": {
            "local:backend-runtime",
            "external:remote-database",
            "production:read-evidence",
        },
        "staging_backend_startup": {
            "local:backend-runtime",
            "external:remote-database",
        },
        "baseline_replay": {"local:database", "local:baseline-replay"},
        "deployment": {"deployment:execute"},
    }
    required = exact_requirements.get(gate_id, set())
    if gate_id == "mcp_bootstrap" and not any(
        capability.startswith("mcp:") for capability in declared
    ):
        blockers.append(
            _blocker(
                "mcp_capability_not_declared",
                "mcp_bootstrap requires an exact mcp:<server-id> capability",
            )
        )
    for capability in sorted(required - declared):
        blockers.append(
            _blocker(
                "required_capability_missing",
                f"gate {gate_id} requires declared capability {capability}",
            )
        )


def _manifest_invariant_blockers(manifest: dict[str, Any]) -> list[dict[str, str]]:
    blockers: list[dict[str, str]] = []
    if manifest.get("schema_version") != SCHEMA_VERSION:
        blockers.append(
            _blocker("manifest_schema_invalid", "preflight schema_version is not 1")
        )
    if manifest.get("mutation_allowed") is not False:
        blockers.append(
            _blocker(
                "mutation_policy_violation", "preflight mutation_allowed is not false"
            )
        )
    if manifest.get("secret_values_printed") is not False:
        blockers.append(
            _blocker(
                "secret_diagnostics_violation",
                "preflight secret_values_printed is not false",
            )
        )

    authorities = manifest.get("authorities")
    if not isinstance(authorities, dict):
        blockers.append(
            _blocker("authorities_missing", "preflight authorities are missing")
        )
        return blockers

    missing = sorted(set(AUTHORITY_KEYS) - set(authorities))
    if missing:
        blockers.append(
            _blocker(
                "authority_class_missing",
                "preflight is missing authority classes: " + ",".join(missing),
            )
        )

    invalid_states: list[str] = []
    for name, item in authorities.items():
        if not isinstance(item, dict):
            invalid_states.append(str(name))
            continue
        state = str(item.get("state") or "")
        if state not in CANONICAL_STATES:
            invalid_states.append(str(name))
    if invalid_states:
        blockers.append(
            _blocker(
                "authority_state_invalid",
                "preflight has invalid authority states: "
                + ",".join(sorted(invalid_states)),
            )
        )
    live = manifest.get("live")
    if live is not None and not isinstance(live, dict):
        blockers.append(
            _blocker("live_manifest_invalid", "preflight live section is invalid")
        )
    return blockers


def _block_if_state(
    manifest: dict[str, Any],
    authority: str,
    blocked_states: set[str],
    blockers: list[dict[str, str]],
) -> None:
    state = _authority_state(manifest, authority)
    if state in blocked_states:
        blockers.append(
            _blocker(
                f"{authority}_authority_{state.lower()}",
                f"{authority} authority state is {state}",
            )
        )


def _append_mcp_bootstrap_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    allowed: list[str] = []
    _block_if_state(manifest, "environment", {"FAIL"}, blockers)
    mcp = _authority(manifest, "mcp")
    state = str(mcp.get("state") or "UNKNOWN")
    if state == "FAIL":
        blockers.append(_blocker("mcp_authority_fail", "MCP authority state is FAIL"))
    elif state == "OFFLINE":
        blockers.append(_blocker("mcp_authority_offline", "MCP authority is OFFLINE"))
    elif state in {"DEGRADED", "UNKNOWN"}:
        allowed.append(f"mcp:{state}")

    servers = mcp.get("servers") or {}
    if isinstance(servers, dict):
        failed = sorted(
            name
            for name, item in servers.items()
            if isinstance(item, dict) and item.get("state") == "FAIL"
        )
        if failed:
            blockers.append(
                _blocker(
                    "mcp_server_fail",
                    "MCP server static classification failed: " + ",".join(failed),
                )
            )
    return allowed


def _append_backend_startup_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    allowed: list[str] = []
    python = _authority(manifest, "python")
    current_runtime = python.get("current_runtime") or {}
    backend_surface = (python.get("surfaces") or {}).get("backend") or {}
    verified_image = (
        "local:backend-runtime" in (manifest.get("required_capabilities") or ())
        and python.get("state") == "PASS"
        and current_runtime.get("verified") is True
        and backend_surface.get("source") == "current_runtime"
    )
    if verified_image:
        # DRIFT_T5: the same built image can be exercised against a local DB.
        # It carries runtime assets, not an operator checkout or MCP config.
        runtime_repo = _authority(manifest, "repo").get("runtime_image") or {}
        if runtime_repo.get("state") != "PASS":
            blockers.append(_blocker(
                "runtime_repo_authority_fail", "local runtime image repo authority is not PASS"
            ))
        elif _authority_state(manifest, "repo") == "FAIL":
            allowed.append("repo:operator:FAIL")
    else:
        _block_if_state(manifest, "repo", {"FAIL"}, blockers)
    for authority in ("python", "environment", "baseline", "mcp"):
        _block_if_state(manifest, authority, {"FAIL"}, blockers)

    database = _authority(manifest, "database")
    db_state = str(database.get("state") or "UNKNOWN")
    db_class = str(database.get("safe_class") or "missing")
    if db_class == "conflict":
        blockers.append(
            _blocker(
                "database_authority_conflict",
                "database authority safe_class is conflict",
            )
        )
    elif db_state in {"FAIL", "DEGRADED", "OFFLINE", "UNKNOWN"}:
        blockers.append(
            _blocker(
                f"database_authority_{db_state.lower()}",
                f"database authority state is {db_state}",
            )
        )

    if _authority_state(manifest, "runtime") == "UNKNOWN":
        allowed.append("runtime:UNKNOWN")
    return allowed


def _append_production_env_authority_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> None:
    environment = _authority(manifest, "environment")
    production_authority = environment.get("production_authority")
    if not isinstance(production_authority, dict):
        blockers.append(
            _blocker(
                "production_env_authority_missing",
                "production env authority classifier is missing",
            )
        )
        return
    for issue in production_authority.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        code = str(issue.get("code") or "production_env_authority_issue")
        surface = str(issue.get("surface") or "unknown")
        detail = str(issue.get("detail") or "production env authority issue")
        blockers.append(_blocker(code, f"{surface}: {detail}"))


def _append_production_backend_startup_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    allowed: list[str] = []
    environment = _authority(manifest, "environment")
    _append_production_env_authority_blockers(manifest, blockers)
    if not _production_runtime_active(environment):
        blockers.append(
            _blocker(
                "production_runtime_not_active",
                "production backend startup requires process APP_ENV=production",
            )
        )
    if not _production_fly_app_matches(EXPECTED_PRODUCTION_FLY_APP):
        blockers.append(
            _blocker(
                "production_fly_app_mismatch",
                "production backend startup requires Fly app identity aveli",
            )
        )

    repo = _authority(manifest, "repo")
    runtime_repo = repo.get("runtime_image") if isinstance(repo, dict) else None
    runtime_repo_state = (
        str(runtime_repo.get("state")) if isinstance(runtime_repo, dict) else "FAIL"
    )
    if runtime_repo_state == "FAIL":
        blockers.append(
            _blocker(
                "runtime_repo_authority_fail",
                "production runtime image repo authority is FAIL",
            )
        )
    elif _authority_state(manifest, "repo") == "FAIL":
        allowed.append("repo:operator:FAIL")

    for authority in ("python", "environment", "baseline"):
        _block_if_state(manifest, authority, {"FAIL"}, blockers)

    database = _authority(manifest, "database")
    db_state = str(database.get("state") or "UNKNOWN")
    db_class = str(database.get("safe_class") or "missing")
    if db_class == "conflict":
        blockers.append(
            _blocker(
                "database_authority_conflict",
                "database authority safe_class is conflict",
            )
        )
    elif db_class != "hosted_supabase":
        blockers.append(
            _blocker(
                "production_database_authority_not_hosted_supabase",
                f"production database authority must be hosted_supabase, got {db_class}",
            )
        )
    elif db_state != "PASS" or database.get("live_authority_claimed") is not True:
        blockers.append(
            _blocker(
                "database_authority_live_readonly_required",
                "production database authority requires startup live-readonly verification",
            )
        )

    mcp_state = _authority_state(manifest, "mcp")
    if mcp_state in {"OFFLINE", "UNKNOWN", "DEGRADED", "FAIL"}:
        allowed.append(f"mcp:{mcp_state}")
    if _authority_state(manifest, "runtime") == "UNKNOWN":
        allowed.append("runtime:UNKNOWN")
    return allowed


def _append_staging_backend_startup_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    allowed: list[str] = []
    app_env = _current_app_env()
    if app_env not in STAGING_ENV_VALUES:
        blockers.append(
            _blocker(
                "staging_runtime_not_active",
                "staging backend startup requires process APP_ENV=staging",
            )
        )
    if not _production_fly_app_matches(EXPECTED_APPLE_SANDBOX_FLY_APP):
        blockers.append(
            _blocker(
                "staging_fly_app_mismatch",
                "staging backend startup requires Fly app identity "
                f"{EXPECTED_APPLE_SANDBOX_FLY_APP}",
            )
        )

    repo = _authority(manifest, "repo")
    runtime_repo = repo.get("runtime_image") if isinstance(repo, dict) else None
    runtime_repo_state = (
        str(runtime_repo.get("state")) if isinstance(runtime_repo, dict) else "FAIL"
    )
    if runtime_repo_state == "FAIL":
        blockers.append(
            _blocker(
                "runtime_repo_authority_fail",
                "staging runtime image repo authority is FAIL",
            )
        )
    elif _authority_state(manifest, "repo") == "FAIL":
        allowed.append("repo:operator:FAIL")

    for authority in ("python", "environment", "baseline"):
        _block_if_state(manifest, authority, {"FAIL"}, blockers)

    database = _authority(manifest, "database")
    db_state = str(database.get("state") or "UNKNOWN")
    db_class = str(database.get("safe_class") or "missing")
    if db_class == "conflict":
        blockers.append(
            _blocker(
                "database_authority_conflict",
                "database authority safe_class is conflict",
            )
        )
    elif db_class != "hosted_supabase":
        blockers.append(
            _blocker(
                "staging_database_authority_not_hosted_supabase",
                f"staging database authority must be hosted_supabase, got {db_class}",
            )
        )
    elif db_state != "PASS" or database.get("live_authority_claimed") is not True:
        blockers.append(
            _blocker(
                "database_authority_live_readonly_required",
                "staging database authority requires startup live-readonly verification",
            )
        )

    mcp_state = _authority_state(manifest, "mcp")
    if mcp_state in {"OFFLINE", "UNKNOWN", "DEGRADED", "FAIL"}:
        allowed.append(f"mcp:{mcp_state}")
    if _authority_state(manifest, "runtime") == "UNKNOWN":
        allowed.append("runtime:UNKNOWN")
    return allowed


def _append_baseline_replay_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    for authority in ("repo", "python", "environment", "baseline"):
        _block_if_state(manifest, authority, {"FAIL"}, blockers)

    database = _authority(manifest, "database")
    db_state = str(database.get("state") or "UNKNOWN")
    db_class = str(database.get("safe_class") or "missing")
    if db_class != "local":
        blockers.append(
            _blocker(
                "baseline_replay_requires_local_database_authority",
                f"baseline replay requires local database authority, got {db_class}",
            )
        )
    if db_state != "PASS":
        blockers.append(
            _blocker(
                f"database_authority_{db_state.lower()}",
                f"database authority state is {db_state}",
            )
        )
    return []


def _append_deployment_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    _append_production_env_authority_blockers(manifest, blockers)
    repo = _authority(manifest, "repo")
    runtime_image = repo.get("runtime_image") if isinstance(repo, dict) else None
    runtime_image_state = (
        str(runtime_image.get("state") or "UNKNOWN")
        if isinstance(runtime_image, dict)
        else "UNKNOWN"
    )
    if runtime_image_state != "PASS":
        blockers.append(
            _blocker(
                "runtime_repo_authority_not_pass",
                "runtime image repo authority must be PASS for deployment, "
                f"got {runtime_image_state}",
            )
        )

    for authority in (
        "repo",
        "python",
        "environment",
        "baseline",
        "database",
        "runtime",
        "supabase",
        "fly",
    ):
        state = _authority_state(manifest, authority)
        if state != "PASS":
            blockers.append(
                _blocker(
                    f"{authority}_authority_not_pass",
                    f"{authority} authority state must be PASS for deployment, got {state}",
                )
            )
    return []


def _append_ci_validate_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    allowed: list[str] = []
    for authority in ("repo", "python", "environment", "baseline", "mcp"):
        _block_if_state(manifest, authority, {"FAIL"}, blockers)

    database = _authority(manifest, "database")
    db_state = str(database.get("state") or "UNKNOWN")
    db_class = str(database.get("safe_class") or "missing")
    if db_state in {"FAIL", "DEGRADED"} or db_class in {"invalid", "conflict"}:
        blockers.append(
            _blocker(
                "database_authority_unsafe_for_ci",
                f"database authority is unsafe for CI validation: {db_state}/{db_class}",
            )
        )
    elif db_state in {"OFFLINE", "UNKNOWN"}:
        allowed.append(f"database:{db_state}")

    for authority in ("runtime", "supabase", "fly", "ci"):
        state = _authority_state(manifest, authority)
        if state in {"OFFLINE", "UNKNOWN", "DEGRADED"}:
            allowed.append(f"{authority}:{state}")
        elif state == "FAIL":
            blockers.append(
                _blocker(
                    f"{authority}_authority_fail",
                    f"{authority} authority state is FAIL",
                )
            )
    return allowed


def _append_live_authority_readonly_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    live_value = manifest.get("live")
    live = live_value if isinstance(live_value, dict) else {}
    if not live.get("requested"):
        blockers.append(
            _blocker(
                "live_authority_not_requested",
                "live_authority_readonly requires at least one requested live authority",
            )
        )
        return []
    results = live.get("authorities")
    if not isinstance(results, dict) or not results:
        blockers.append(
            _blocker(
                "live_authority_results_missing",
                "live authority results are missing",
            )
        )
        return []
    for authority, result in sorted(results.items()):
        if not isinstance(result, dict):
            blockers.append(
                _blocker(
                    f"live_{authority}_result_invalid",
                    f"live authority result is invalid: {authority}",
                )
            )
            continue
        if result.get("state") != "PASS" or result.get("live_verified") is not True:
            failure_class = str(result.get("failure_class") or "not_pass")
            blockers.append(
                _blocker(
                    f"live_{authority}_{failure_class}",
                    f"live authority {authority} did not verify read-only",
                )
            )
    return []


CAPABILITY_POLICY_PREFLIGHT_REQUIRED_FILES = (
    "backend/app/main.py",
    "backend/app/config.py",
    "backend/app/capability_policy_asgi.py",
    "backend/app/capability_policy.py",
    "backend/tests/test_capability_policy_production_mount_contract.py",
    "backend/tests/test_capability_policy_mount_plan_contract.py",
    "backend/tests/test_capability_policy_runtime_stack_contract.py",
    "backend/tests/test_capability_policy_asgi_adapter_contract.py",
    "backend/tests/test_capability_policy_evaluator_contract.py",
    "backend/tests/test_capability_route_registry_contract.py",
)

CAPABILITY_POLICY_SHADOW_READINESS_REQUIRED_FILES = (
    *CAPABILITY_POLICY_PREFLIGHT_REQUIRED_FILES,
    "contracts/capability_governance_constitution_contract.md",
    "contracts/hybrid_capability_registry_contract.md",
    "evidence/deployment-source.txt",
)

CAPABILITY_POLICY_SHADOW_FORBIDDEN_WORDING_GROUPS = (
    ("blocked requests",),
    ("enforced denies",),
    ("active policy",),
    ("security violations",),
    (
        "authorized or unauthorized user truth",
        "authorization truth",
        "authorized/unauthorized truth",
    ),
    ("entitlement truth",),
    ("beta enforcement",),
)

CAPABILITY_POLICY_SHADOW_ALLOWED_WORDING = (
    "shadow would-deny candidates",
    "non-authoritative observations",
    "no runtime effect",
    "candidate policy signals",
)

CAPABILITY_POLICY_SHADOW_UNSAFE_WORDING_VERBS = (
    "show",
    "display",
    "report",
    "count",
    "graph",
    "present",
    "label",
    "treat",
    "describe",
)

CAPABILITY_POLICY_SHADOW_UNSAFE_WORDING_CONCEPTS = (
    "blocked requests",
    "enforced denies",
    "active policy",
    "security violations",
    "authorized users",
    "unauthorized users",
    "authorized or unauthorized user truth",
    "authorization truth",
    "authorized/unauthorized truth",
    "entitlement truth",
    "beta enforcement",
)

CAPABILITY_POLICY_ADAPTER_FORBIDDEN_IMPORT_PREFIXES = (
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
    "backend.app.permissions",
    "backend.app.config",
    "backend.app.beta_policy",
    "backend.app.beta_route_registry",
    "backend.app.beta_route_dependencies",
    "backend.app.db",
    "backend.app.providers",
    "backend.app.storage",
    "fastapi",
    "starlette",
    "stripe",
    "supabase",
    "psycopg",
    "asyncpg",
)

CAPABILITY_POLICY_ADAPTER_FORBIDDEN_RELATIVE_IMPORTS = {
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

CAPABILITY_POLICY_ADAPTER_FORBIDDEN_PARENT_IMPORT_MODULES = {"app", "backend.app"}


def _capability_policy_source_path(relative_path: str) -> Path:
    return ROOT_DIR / relative_path


def _capability_policy_source_text(relative_path: str) -> str:
    return _capability_policy_source_path(relative_path).read_text(encoding="utf-8")


def _capability_policy_missing_tokens(
    source: str,
    tokens: Sequence[str],
) -> list[str]:
    return [token for token in tokens if token not in source]


def _capability_policy_dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _capability_policy_dotted_name(node.value)
        if parent:
            return f"{parent}.{node.attr}"
        return node.attr
    return None


def _capability_policy_is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _capability_policy_is_return_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Return) and (
        node.value is None or _capability_policy_is_none(node.value)
    )


def _capability_policy_is_settings_mount_mode(node: ast.AST) -> bool:
    return (
        _capability_policy_dotted_name(node) == "settings.capability_policy_mount_mode"
    )


def _capability_policy_is_off_value(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Name) and node.id == "CAPABILITY_POLICY_MOUNT_MODE_OFF"
    ) or (isinstance(node, ast.Constant) and node.value == "off")


def _capability_policy_mount_mode_compare(
    node: ast.AST,
    op_type: type[ast.cmpop],
) -> bool:
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return False
    if not isinstance(node.ops[0], op_type) or len(node.comparators) != 1:
        return False
    left = node.left
    right = node.comparators[0]
    return (
        _capability_policy_is_settings_mount_mode(left)
        and _capability_policy_is_off_value(right)
    ) or (
        _capability_policy_is_off_value(left)
        and _capability_policy_is_settings_mount_mode(right)
    )


def _capability_policy_first_body_statement(
    function: ast.FunctionDef,
) -> ast.stmt | None:
    for statement in function.body:
        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue
        return statement
    return None


def _capability_policy_find_function(
    tree: ast.Module,
    function_name: str,
) -> ast.FunctionDef | None:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            return node
    return None


def _capability_policy_call_func_name(node: ast.AST) -> str | None:
    return (
        _capability_policy_dotted_name(node.func)
        if isinstance(node, ast.Call)
        else None
    )


def _capability_policy_contains_call(
    node: ast.AST,
    function_name: str,
) -> bool:
    return any(
        isinstance(child, ast.Call)
        and _capability_policy_call_func_name(child) == function_name
        for child in ast.walk(node)
    )


def _capability_policy_imports_adapter_module(module_name: str) -> bool:
    return module_name == "capability_policy_asgi" or module_name.endswith(
        ".capability_policy_asgi"
    )


def _capability_policy_adapter_aliases(
    tree: ast.Module,
) -> tuple[set[str], set[str]]:
    class_aliases = {"CapabilityPolicyAsgiAdapter"}
    module_aliases: set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if _capability_policy_imports_adapter_module(module):
                    for alias in node.names:
                        if alias.name == "CapabilityPolicyAsgiAdapter":
                            candidate = alias.asname or alias.name
                            if candidate not in class_aliases:
                                class_aliases.add(candidate)
                                changed = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if _capability_policy_imports_adapter_module(alias.name):
                        candidate = alias.asname or alias.name.split(".", 1)[0]
                        if candidate not in module_aliases:
                            module_aliases.add(candidate)
                            changed = True
            elif isinstance(node, ast.Assign):
                value_name = _capability_policy_dotted_name(node.value)
                value_is_class_alias = value_name in class_aliases
                value_is_module_alias = (
                    value_name is not None
                    and value_name.endswith(".CapabilityPolicyAsgiAdapter")
                    and value_name.rsplit(".", 1)[0] in module_aliases
                )
                if not value_is_class_alias and not value_is_module_alias:
                    continue
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id not in class_aliases:
                        class_aliases.add(target.id)
                        changed = True
    return class_aliases, module_aliases


def _capability_policy_adapter_reference_kind(
    node: ast.AST,
    *,
    class_aliases: set[str],
    module_aliases: set[str],
) -> str | None:
    name = _capability_policy_dotted_name(node)
    if name is None:
        return None
    if name == "CapabilityPolicyAsgiAdapter":
        return "direct"
    if name in class_aliases:
        return "alias"
    if name.endswith(".CapabilityPolicyAsgiAdapter"):
        module_name = name.rsplit(".", 1)[0]
        if module_name in module_aliases or _capability_policy_imports_adapter_module(
            module_name
        ):
            return "module_alias"
    return None


def _capability_policy_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _capability_policy_enclosing_function(
    node: ast.AST,
    parents: Mapping[ast.AST, ast.AST],
) -> ast.FunctionDef | None:
    current: ast.AST = node
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.FunctionDef):
            return current
    return None


def _capability_policy_enclosing_if(
    node: ast.AST,
    parents: Mapping[ast.AST, ast.AST],
) -> ast.If | None:
    current: ast.AST = node
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.If):
            return current
        if isinstance(current, ast.FunctionDef):
            return None
    return None


def _capability_policy_is_kwargs_guard(node: ast.AST) -> bool:
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return False
    if not isinstance(node.ops[0], ast.IsNot) or len(node.comparators) != 1:
        return False
    left = node.left
    right = node.comparators[0]
    return (
        isinstance(left, ast.Name)
        and left.id == "capability_policy_adapter_kwargs"
        and _capability_policy_is_none(right)
    ) or (
        _capability_policy_is_none(left)
        and isinstance(right, ast.Name)
        and right.id == "capability_policy_adapter_kwargs"
    )


def _capability_policy_assignment_from_helper(function: ast.FunctionDef) -> bool:
    for statement in function.body:
        if not isinstance(statement, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Name)
            and target.id == "capability_policy_adapter_kwargs"
            for target in statement.targets
        ):
            continue
        return (
            isinstance(statement.value, ast.Call)
            and _capability_policy_call_func_name(statement.value)
            == "_capability_policy_adapter_kwargs_for_app"
        )
    return False


def _capability_policy_add_middleware_uses_kwargs(call: ast.Call) -> bool:
    return any(
        keyword.arg is None
        and isinstance(keyword.value, ast.Name)
        and keyword.value.id == "capability_policy_adapter_kwargs"
        for keyword in call.keywords
    )


def _capability_policy_add_middleware_target(call: ast.Call) -> ast.AST | None:
    if call.args:
        return call.args[0]
    for keyword in call.keywords:
        if keyword.arg == "middleware_class":
            return keyword.value
    return None


def _capability_policy_top_level_adapter_imports(tree: ast.Module) -> list[str]:
    imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _capability_policy_imports_adapter_module(alias.name):
                    imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if _capability_policy_imports_adapter_module(module):
                imports.append("." * node.level + module)
                continue
            if node.level > 0 and _capability_policy_imports_adapter_module(module):
                imports.append("." * node.level + module)
                continue
            if any(alias.name == "CapabilityPolicyAsgiAdapter" for alias in node.names):
                imports.append("." * node.level + module)
    return sorted(set(imports))


def _capability_policy_top_level_ratification_assignments(
    tree: ast.Module,
) -> list[ast.AST]:
    assignments: list[ast.AST] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name)
            and target.id == "CAPABILITY_POLICY_PRODUCTION_ENFORCE_RATIFIED"
            for target in node.targets
        ):
            assignments.append(node)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CAPABILITY_POLICY_PRODUCTION_ENFORCE_RATIFIED"
        ):
            assignments.append(node)
    return assignments


def _capability_policy_assignment_value(node: ast.AST) -> ast.AST | None:
    if isinstance(node, ast.Assign | ast.AnnAssign):
        return node.value
    return None


def _capability_policy_is_literal_false(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _capability_policy_main_ast_blockers(source: str) -> list[dict[str, str]]:
    tree = ast.parse(source)
    parents = _capability_policy_parent_map(tree)
    class_aliases, module_aliases = _capability_policy_adapter_aliases(tree)
    blockers: list[dict[str, str]] = []

    top_level_adapter_imports = _capability_policy_top_level_adapter_imports(tree)
    if top_level_adapter_imports:
        blockers.append(
            _blocker(
                "capability_policy_main_top_level_adapter_import",
                "main.py must lazy-import capability_policy_asgi only inside enabled mount paths",
            )
        )

    ratification_assignments = _capability_policy_top_level_ratification_assignments(
        tree
    )
    if len(ratification_assignments) != 1 or not all(
        _capability_policy_is_literal_false(_capability_policy_assignment_value(node))
        for node in ratification_assignments
    ):
        blockers.append(
            _blocker(
                "capability_policy_enforce_ratification_drift",
                "CAPABILITY_POLICY_PRODUCTION_ENFORCE_RATIFIED must have exactly one literal false assignment",
            )
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        call_name = _capability_policy_call_func_name(node)
        if call_name in {"__import__", "eval", "exec"} or (
            call_name is not None and call_name.endswith(".import_module")
        ):
            blockers.append(
                _blocker(
                    "capability_policy_main_dynamic_import_helper",
                    "main.py must not use dynamic import helpers for capability policy mount",
                )
            )
            break

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kind = _capability_policy_adapter_reference_kind(
            node.func,
            class_aliases=class_aliases,
            module_aliases=module_aliases,
        )
        if kind == "direct":
            blockers.append(
                _blocker(
                    "capability_policy_main_direct_adapter_constructor",
                    "main.py must not construct CapabilityPolicyAsgiAdapter directly",
                )
            )
        elif kind == "alias":
            blockers.append(
                _blocker(
                    "capability_policy_main_alias_adapter_constructor",
                    "main.py must not construct CapabilityPolicyAsgiAdapter through an alias",
                )
            )
        elif kind == "module_alias":
            blockers.append(
                _blocker(
                    "capability_policy_main_module_alias_adapter_constructor",
                    "main.py must not construct CapabilityPolicyAsgiAdapter through a module alias",
                )
            )

    configure = _capability_policy_find_function(tree, "_configure_middleware")
    kwargs_helper = _capability_policy_find_function(
        tree,
        "_capability_policy_adapter_kwargs_for_app",
    )
    readiness_helper = _capability_policy_find_function(
        tree,
        "_capability_policy_mount_readiness_for_app",
    )
    missing_helpers = [
        name
        for name, function in (
            ("_configure_middleware", configure),
            ("_capability_policy_adapter_kwargs_for_app", kwargs_helper),
            ("_capability_policy_mount_readiness_for_app", readiness_helper),
        )
        if function is None
    ]
    if missing_helpers:
        blockers.append(
            _blocker(
                "capability_policy_main_helper_missing",
                "main.py is missing capability policy helper(s): "
                + ",".join(missing_helpers),
            )
        )
        return blockers

    assert configure is not None
    assert kwargs_helper is not None
    assert readiness_helper is not None

    first_kwargs_statement = _capability_policy_first_body_statement(kwargs_helper)
    if not (
        isinstance(first_kwargs_statement, ast.If)
        and _capability_policy_mount_mode_compare(first_kwargs_statement.test, ast.Eq)
        and first_kwargs_statement.body
    ):
        blockers.append(
            _blocker(
                "capability_policy_main_missing_off_guard",
                "_capability_policy_adapter_kwargs_for_app must return None before work in off mode",
            )
        )
    elif not (
        len(first_kwargs_statement.body) == 1
        and _capability_policy_is_return_none(first_kwargs_statement.body[0])
    ):
        blockers.append(
            _blocker(
                "capability_policy_main_off_branch_not_pure",
                "off branch must contain only direct return None",
            )
        )

    if not _capability_policy_contains_call(
        kwargs_helper,
        "_capability_policy_mount_readiness_for_app",
    ):
        blockers.append(
            _blocker(
                "capability_policy_main_helper_bypass",
                "adapter kwargs helper must use mount readiness before producing kwargs",
            )
        )

    if not any(
        _capability_policy_contains_call(
            statement, "_capability_policy_mounted_dynamic_route_keys"
        )
        and isinstance(statement, ast.If)
        and _capability_policy_mount_mode_compare(statement.test, ast.NotEq)
        for statement in readiness_helper.body
    ):
        blockers.append(
            _blocker(
                "capability_policy_main_missing_off_guard",
                "mount readiness must guard route-order self-check out of off mode",
            )
        )

    if not _capability_policy_assignment_from_helper(configure):
        blockers.append(
            _blocker(
                "capability_policy_main_helper_bypass",
                "_configure_middleware must get adapter kwargs only from the readiness-gated helper",
            )
        )

    if _capability_policy_contains_call(
        configure,
        "capability_policy_adapter_kwargs_from_mount_readiness",
    ):
        blockers.append(
            _blocker(
                "capability_policy_main_helper_bypass",
                "_configure_middleware must not call adapter kwargs construction directly",
            )
        )

    adapter_mount_calls: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not _capability_policy_call_func_name(node) or not (
            _capability_policy_call_func_name(node) or ""
        ).endswith(".add_middleware"):
            continue
        middleware_target = _capability_policy_add_middleware_target(node)
        if middleware_target is None:
            continue
        if (
            _capability_policy_adapter_reference_kind(
                middleware_target,
                class_aliases=class_aliases,
                module_aliases=module_aliases,
            )
            is not None
        ):
            adapter_mount_calls.append(node)

    if len(adapter_mount_calls) != 1:
        blockers.append(
            _blocker(
                "capability_policy_main_additional_adapter_mount",
                "main.py must contain exactly one intended capability adapter add_middleware path",
            )
        )

    for call in adapter_mount_calls:
        enclosing_function = _capability_policy_enclosing_function(call, parents)
        enclosing_if = _capability_policy_enclosing_if(call, parents)
        if enclosing_function is not configure:
            blockers.append(
                _blocker(
                    "capability_policy_main_additional_adapter_mount",
                    "capability adapter add_middleware must stay inside _configure_middleware",
                )
            )
        if enclosing_if is None or not _capability_policy_is_kwargs_guard(
            enclosing_if.test
        ):
            blockers.append(
                _blocker(
                    "capability_policy_main_unconditional_adapter_mount",
                    "capability adapter add_middleware must be guarded by adapter kwargs",
                )
            )
        if not _capability_policy_add_middleware_uses_kwargs(call):
            blockers.append(
                _blocker(
                    "capability_policy_main_helper_bypass",
                    "capability adapter add_middleware must consume readiness-gated kwargs",
                )
            )

    return blockers


def _capability_policy_forbidden_adapter_imports(source: str) -> list[str]:
    tree = ast.parse(source)
    forbidden: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported = alias.name
                if any(
                    imported == prefix or imported.startswith(f"{prefix}.")
                    for prefix in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_IMPORT_PREFIXES
                ):
                    forbidden.add(imported)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level > 0:
                root_name = module.split(".", 1)[0]
                if module == "":
                    for alias in node.names:
                        if (
                            alias.name == "*"
                            or alias.name
                            in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_RELATIVE_IMPORTS
                        ):
                            forbidden.add("." * node.level + alias.name)
                elif root_name in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_RELATIVE_IMPORTS:
                    forbidden.add("." * node.level + module)
            elif module in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_PARENT_IMPORT_MODULES:
                for alias in node.names:
                    if (
                        alias.name == "*"
                        or alias.name
                        in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_RELATIVE_IMPORTS
                    ):
                        forbidden.add(f"{module}.{alias.name}")
            elif any(
                module == prefix or module.startswith(f"{prefix}.")
                for prefix in CAPABILITY_POLICY_ADAPTER_FORBIDDEN_IMPORT_PREFIXES
            ):
                forbidden.add(module)
    return sorted(forbidden)


def _capability_policy_dynamic_import_helpers(source: str) -> list[str]:
    tree = ast.parse(source)
    helpers: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        call_name = _capability_policy_call_func_name(node)
        if call_name in {"__import__", "eval", "exec", "import_module"} or (
            call_name is not None and call_name.endswith(".import_module")
        ):
            helpers.add(call_name)
    return sorted(helpers)


def _capability_policy_adapter_runtime_introspection_markers(
    source: str,
) -> list[str]:
    tree = ast.parse(source)
    markers: set[str] = set()
    for marker in ("app.main", "backend.app.main", "FastAPI", "APIRoute"):
        if marker in source:
            markers.add(marker)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and _capability_policy_call_func_name(node) == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
            and node.args[1].value in {"routes", "router"}
        ):
            target = _capability_policy_dotted_name(node.args[0]) or "unknown"
            markers.add(f"getattr({target}, {node.args[1].value})")
            continue
        if not isinstance(node, ast.Attribute) or node.attr not in {"routes", "router"}:
            continue
        owner = _capability_policy_dotted_name(node.value)
        if owner in {"app", "runtime_app", "runtime_main", "fastapi_app"} or (
            owner is not None and owner.endswith(".app")
        ):
            markers.add(f"{owner}.{node.attr}")
    return sorted(markers)


def _append_capability_policy_mount_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    del manifest
    missing_files = [
        relative_path
        for relative_path in CAPABILITY_POLICY_PREFLIGHT_REQUIRED_FILES
        if not _capability_policy_source_path(relative_path).exists()
    ]
    if missing_files:
        blockers.append(
            _blocker(
                "capability_policy_required_file_missing",
                "capability policy mount gate is missing files: "
                + ",".join(missing_files),
            )
        )
        return []

    main_source = _capability_policy_source_text("backend/app/main.py")
    config_source = _capability_policy_source_text("backend/app/config.py")
    asgi_source = _capability_policy_source_text(
        "backend/app/capability_policy_asgi.py"
    )
    production_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_production_mount_contract.py"
    )
    mount_plan_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_mount_plan_contract.py"
    )
    runtime_stack_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_runtime_stack_contract.py"
    )
    adapter_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_asgi_adapter_contract.py"
    )
    evaluator_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_evaluator_contract.py"
    )
    registry_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_route_registry_contract.py"
    )

    config_missing = _capability_policy_missing_tokens(
        config_source,
        (
            'capability_policy_mount_mode: str = Field(\n        default="off"',
            'validation_alias="CAPABILITY_POLICY_MOUNT_MODE"',
            (
                "capability_policy_runtime_posture: str = Field(\n"
                '        default="canonical_production_web"'
            ),
            'validation_alias="CAPABILITY_POLICY_RUNTIME_POSTURE"',
            'capability_policy_telemetry_mode: str = Field(\n        default="off"',
            'validation_alias="CAPABILITY_POLICY_TELEMETRY_MODE"',
            "_CAPABILITY_POLICY_RUNTIME_POSTURES = APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES",
        ),
    )
    if config_missing:
        blockers.append(
            _blocker(
                "capability_policy_config_defaults_missing",
                "capability policy config default-off semantics are missing",
            )
        )

    blockers.extend(_capability_policy_main_ast_blockers(main_source))

    main_lower = main_source.lower()
    forbidden_main_markers = (
        "x-aveli-build-channel",
        "x-aveli-reviewer-mode",
        "x-capability-policy-telemetry-mode",
        "beta_policy",
        "beta_route_registry",
        "beta_route_dependencies",
    )
    if any(marker in main_lower for marker in forbidden_main_markers):
        blockers.append(
            _blocker(
                "capability_policy_main_beta_or_header_coupling",
                "capability policy mount wiring must not use beta modules or rollout headers",
            )
        )

    asgi_missing = _capability_policy_missing_tokens(
        asgi_source,
        (
            "CAPABILITY_POLICY_DEFAULT_MOUNT_MODE = CAPABILITY_POLICY_MOUNT_MODE_OFF",
            "CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE = CAPABILITY_POLICY_TELEMETRY_MODE_OFF",
            "CAPABILITY_POLICY_ADAPTER_VERSION",
            "FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH",
            "if normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:",
            "should_mount_adapter=False",
            "requires_boot_self_check=False",
            'raise ValueError("capability policy enforce mode is not ratified")',
            "capability_policy_adapter_kwargs_from_mount_readiness",
            "if readiness.self_check_blockers or not readiness.adapter_should_mount:",
        ),
    )
    if asgi_missing:
        blockers.append(
            _blocker(
                "capability_policy_asgi_default_or_enforce_guard_missing",
                "adapter mount planning is missing default-off or enforce guardrails",
            )
        )

    forbidden_asgi_imports = _capability_policy_forbidden_adapter_imports(asgi_source)
    if forbidden_asgi_imports:
        blockers.append(
            _blocker(
                "capability_policy_asgi_forbidden_import",
                "capability policy adapter imports forbidden authority modules: "
                + ",".join(forbidden_asgi_imports),
            )
        )

    required_test_tokens = (
        (
            production_test_source,
            "production",
            (
                "test_default_off_production_app_mounts_no_capability_adapter",
                "test_default_off_production_helper_returns_no_adapter_kwargs",
                "test_shadow_production_helper_refuses_mount_when_readiness_has_blockers",
                "test_enforce_production_helper_remains_unavailable_without_ratification",
            ),
        ),
        (
            mount_plan_test_source,
            "mount_plan",
            (
                "test_production_config_defaults_to_off_with_missing_env",
                "test_rollback_to_off_means_no_adapter_mount_and_no_telemetry",
                "test_shadow_telemetry_redacts_token_bearing_paths",
                "test_shadow_observability_failure_does_not_change_pass_through",
                "test_static_and_not_middleware_ready_records_block_consumption",
                "test_latency_and_concurrency_smoke_remain_required_before_real_mount",
            ),
        ),
        (
            runtime_stack_test_source,
            "runtime_stack",
            (
                "test_production_app_still_has_no_capability_policy_middleware_mounted",
                "test_real_middleware_test_stack_models_intended_future_order",
                "test_denial_under_real_stack_does_not_read_body_or_call_route",
                "test_webhook_request_body_is_preserved_through_real_stack",
                "test_unknown_routes_keep_real_fastapi_404_shape",
            ),
        ),
        (
            adapter_test_source,
            "asgi_adapter",
            (
                "test_adapter_imports_no_runtime_authority_or_beta_layers",
                "test_dynamic_route_order_snapshot_matches_mounted_fastapi_route_order",
                "test_observability_redacts_token_bearing_path_observations",
                "test_observability_redacts_invitation_token_path_families",
                "test_observability_failure_does_not_change_deny_or_pass_through_outcomes",
            ),
        ),
        (
            evaluator_test_source,
            "evaluator",
            (
                "test_evaluator_entrypoint_rejects_duck_typed_inputs_before_evaluation",
                "test_observability_event_shape_contains_only_safe_reporting_fields",
                "test_evaluator_module_imports_no_runtime_authority_or_beta_layers",
            ),
        ),
        (
            registry_test_source,
            "route_registry",
            (
                "test_phase2_does_not_add_capability_middleware",
                "test_non_live_or_unresolved_records_are_not_middleware_ready",
                "test_static_assets_mount_is_explicitly_classified_outside_apiroute_registry",
                "test_observability_event_is_non_authoritative_metadata",
            ),
        ),
    )
    missing_test_groups = [
        label
        for source, label, tokens in required_test_tokens
        if _capability_policy_missing_tokens(source, tokens)
    ]
    if missing_test_groups:
        blockers.append(
            _blocker(
                "capability_policy_contract_tests_missing",
                "capability policy mount safety contract tests are missing groups: "
                + ",".join(missing_test_groups),
            )
        )

    return []


def _capability_policy_shadow_wording_group_present(
    source: str,
    group: Sequence[str],
) -> bool:
    lower_source = source.lower()
    return any(phrase in lower_source for phrase in group)


def _capability_policy_shadow_contract_allows_forbidden_wording(
    source: str,
) -> bool:
    normalized = " ".join(source.lower().split())
    for concept in CAPABILITY_POLICY_SHADOW_UNSAFE_WORDING_CONCEPTS:
        escaped_concept = re.escape(concept)
        for verb in CAPABILITY_POLICY_SHADOW_UNSAFE_WORDING_VERBS:
            escaped_verb = re.escape(verb)
            if re.search(
                rf"\bmay\s+{escaped_verb}\b[^.:\n;]*\b{escaped_concept}\b",
                normalized,
            ):
                return True
    unsafe_prefixes = (
        "may describe shadow telemetry as",
        "may count shadow telemetry as",
        "may display shadow telemetry as",
        "can describe shadow telemetry as",
        "should describe shadow telemetry as",
        "allowed wording includes",
        "acceptable wording includes",
    )
    forbidden_phrases = tuple(
        phrase
        for group in CAPABILITY_POLICY_SHADOW_FORBIDDEN_WORDING_GROUPS
        for phrase in group
    )
    return any(
        f"{prefix} {phrase}" in normalized
        for prefix in unsafe_prefixes
        for phrase in forbidden_phrases
    )


def _capability_policy_deploy_shadow_scope_blockers(
    deploy_source: str,
) -> list[dict[str, str]]:
    blocker = _blocker(
        "capability_policy_shadow_scope_guard_violation",
        "shadow-readiness deploy wiring must be conditional on explicit local shadow intent",
    )
    blockers: list[dict[str, str]] = []

    def add_blocker() -> None:
        if not blockers:
            blockers.append(blocker)

    required_tokens = (
        "--gate capability_policy_mount",
        'capability_policy_mode="${CAPABILITY_POLICY_MOUNT_MODE:-off}"',
        'case "$capability_policy_mode" in',
        "  off)",
        "  shadow)",
        "--gate capability_policy_shadow_readiness",
        "  enforce)",
        "deploy-ratified",
        "  *)",
        "CAPABILITY_POLICY_MOUNT_MODE must be off or shadow",
        "Startup remains authority for capability adapter mount/no-mount.",
    )
    if _capability_policy_missing_tokens(deploy_source, required_tokens):
        add_blocker()
        return blockers

    try:
        mount_gate_index = deploy_source.index("--gate capability_policy_mount")
        mode_detection_index = deploy_source.index(
            'capability_policy_mode="${CAPABILITY_POLICY_MOUNT_MODE:-off}"'
        )
        off_index = deploy_source.index("  off)")
        shadow_index = deploy_source.index("  shadow)")
        shadow_gate_index = deploy_source.index(
            "--gate capability_policy_shadow_readiness"
        )
        enforce_index = deploy_source.index("  enforce)")
        unknown_index = deploy_source.index("  *)")
        esac_index = deploy_source.index("esac", unknown_index)
        fly_deploy_index = deploy_source.index("fly deploy")
    except ValueError:
        add_blocker()
        return blockers

    ordered_indexes = (
        mount_gate_index,
        mode_detection_index,
        off_index,
        shadow_index,
        shadow_gate_index,
        enforce_index,
        unknown_index,
        esac_index,
        fly_deploy_index,
    )
    if ordered_indexes != tuple(sorted(ordered_indexes)):
        add_blocker()

    off_block = deploy_source[off_index:shadow_index]
    shadow_block = deploy_source[shadow_index:enforce_index]
    enforce_block = deploy_source[enforce_index:unknown_index]
    unknown_block = deploy_source[unknown_index:esac_index]
    before_shadow_block = deploy_source[:shadow_index]
    after_shadow_block = deploy_source[enforce_index:]

    if "--gate capability_policy_shadow_readiness" in before_shadow_block:
        add_blocker()
    if "--gate capability_policy_shadow_readiness" in after_shadow_block:
        add_blocker()
    if "--gate capability_policy_shadow_readiness" not in shadow_block:
        add_blocker()
    if "backend.bootstrap.preflight" in off_block:
        add_blocker()
    if (
        "fail" not in enforce_block
        or "capability_policy_shadow_readiness" in enforce_block
    ):
        add_blocker()
    if (
        "fail" not in unknown_block
        or "capability_policy_shadow_readiness" in unknown_block
    ):
        add_blocker()

    mutation_markers = (
        "fly secrets set",
        "export CAPABILITY_POLICY_MOUNT_MODE",
        "CAPABILITY_POLICY_MOUNT_MODE=shadow",
        'CAPABILITY_POLICY_MOUNT_MODE="shadow"',
        "CAPABILITY_POLICY_MOUNT_MODE='shadow'",
        "CAPABILITY_POLICY_MOUNT_MODE=",
        "CAPABILITY_POLICY_RUNTIME_POSTURE=",
        "CAPABILITY_POLICY_TELEMETRY_MODE",
        ">> .env",
        "> .env",
    )
    if any(marker in deploy_source for marker in mutation_markers):
        add_blocker()

    forbidden_intent_sources = (
        "github_ref",
        "branch",
        "x-aveli-build-channel",
        "x-aveli-reviewer-mode",
        "frontend",
        "telemetry",
        "provider",
        "runtime_observation",
    )
    capability_policy_decision_source = deploy_source[mode_detection_index:]
    capability_policy_decision_lower = capability_policy_decision_source.lower()
    deploy_lower = deploy_source.lower()
    if any(
        marker in capability_policy_decision_lower
        for marker in forbidden_intent_sources
    ):
        add_blocker()

    forbidden_wording = (
        "shadow enabled",
        "policy active",
        "enforcement ready",
        "runtime safe",
        "requests will be blocked",
    )
    if any(phrase in deploy_lower for phrase in forbidden_wording):
        add_blocker()

    parse_markers = ("|", " tee ", " jq", " grep", "selected_gate", "Gate result")
    shadow_gate_line = next(
        (
            line
            for line in deploy_source.splitlines()
            if "--gate capability_policy_shadow_readiness" in line
        ),
        "",
    )
    if any(marker in shadow_gate_line for marker in parse_markers):
        add_blocker()

    return blockers


def _append_capability_policy_shadow_readiness_blockers(
    manifest: dict[str, Any],
    blockers: list[dict[str, str]],
) -> list[str]:
    mount_blocker_count = len(blockers)
    _append_capability_policy_mount_blockers(manifest, blockers)
    if len(blockers) > mount_blocker_count:
        blockers.append(
            _blocker(
                "capability_policy_shadow_mount_gate_blocked",
                "shadow readiness requires capability_policy_mount gate invariants to pass",
            )
        )

    missing_files = [
        relative_path
        for relative_path in CAPABILITY_POLICY_SHADOW_READINESS_REQUIRED_FILES
        if not _capability_policy_source_path(relative_path).exists()
    ]
    if missing_files:
        blockers.append(
            _blocker(
                "capability_policy_shadow_required_file_missing",
                "capability policy shadow-readiness gate is missing files: "
                + ",".join(missing_files),
            )
        )
        return []

    asgi_source = _capability_policy_source_text(
        "backend/app/capability_policy_asgi.py"
    )
    adapter_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_asgi_adapter_contract.py"
    )
    mount_plan_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_mount_plan_contract.py"
    )
    runtime_stack_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_runtime_stack_contract.py"
    )
    production_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_policy_production_mount_contract.py"
    )
    registry_test_source = _capability_policy_source_text(
        "backend/tests/test_capability_route_registry_contract.py"
    )
    governance_contract_source = _capability_policy_source_text(
        "contracts/capability_governance_constitution_contract.md"
    )
    registry_contract_source = _capability_policy_source_text(
        "contracts/hybrid_capability_registry_contract.md"
    )
    deploy_source = _capability_policy_source_text("evidence/deployment-source.txt")

    route_order_missing = _capability_policy_missing_tokens(
        asgi_source,
        (
            "FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS",
            "FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH",
            "capability_policy_route_order_snapshot_hash",
        ),
    ) + _capability_policy_missing_tokens(
        adapter_test_source,
        (
            "test_dynamic_route_order_snapshot_matches_mounted_fastapi_route_order",
            "test_ambiguous_templates_resolve_by_mounted_fastapi_route_order",
            "test_global_ambiguous_dynamic_templates_follow_runtime_order",
        ),
    )
    route_order_forbidden = (
        "from app.main" in asgi_source
        or "from .main" in asgi_source
        or "from backend.app.main" in asgi_source
        or "importlib.import_module" in asgi_source
    )
    if route_order_missing or route_order_forbidden:
        blockers.append(
            _blocker(
                "capability_policy_shadow_route_order_prerequisite_missing",
                "shadow readiness requires static route-order snapshot/hash and parity tests",
            )
        )

    shadow_forbidden_adapter_imports = _capability_policy_forbidden_adapter_imports(
        asgi_source
    )
    shadow_dynamic_import_helpers = _capability_policy_dynamic_import_helpers(
        asgi_source
    )
    shadow_runtime_introspection_markers = (
        _capability_policy_adapter_runtime_introspection_markers(asgi_source)
    )
    if (
        shadow_forbidden_adapter_imports
        or shadow_dynamic_import_helpers
        or shadow_runtime_introspection_markers
    ):
        blockers.append(
            _blocker(
                "capability_policy_shadow_runtime_introspection_forbidden",
                "shadow readiness forbids adapter runtime imports, dynamic imports, and app/router introspection",
            )
        )

    registry_missing = _capability_policy_missing_tokens(
        asgi_source, ("REGISTRY_VERSION",)
    ) + _capability_policy_missing_tokens(
        registry_test_source,
        (
            "test_phase3_every_mounted_route_is_classified_or_explicitly_accepted",
            "test_phase3_mutation_routes_cannot_remain_unknown",
            "test_static_assets_mount_is_explicitly_classified_outside_apiroute_registry",
            "test_non_live_or_unresolved_records_are_not_middleware_ready",
        ),
    )
    if registry_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_registry_prerequisite_missing",
                "shadow readiness requires registry parity and non-consumption tests",
            )
        )

    middleware_missing = _capability_policy_missing_tokens(
        production_test_source,
        ("test_default_off_production_app_mounts_no_capability_adapter",),
    ) + _capability_policy_missing_tokens(
        runtime_stack_test_source,
        (
            "test_real_middleware_test_stack_models_intended_future_order",
            "ReadinessLikeLayer",
            "RequestContextMiddleware",
            "CapabilityPolicyAsgiAdapter",
        ),
    )
    if middleware_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_middleware_order_prerequisite_missing",
                "shadow readiness requires default-off and real-stack order tests",
            )
        )

    startup_missing = _capability_policy_missing_tokens(
        mount_plan_test_source,
        (
            "test_boot_self_check_runs_only_when_adapter_is_enabled",
            "test_enabled_self_check_failure_behavior_is_explicit",
            "test_readiness_blockers_cannot_be_ignored_by_adapter_kwargs_helper",
            "test_boot_self_check_rejects_invalid_enabled_posture_and_mode",
        ),
    ) + _capability_policy_missing_tokens(
        production_test_source,
        (
            "test_shadow_production_helper_refuses_mount_when_readiness_has_blockers",
            "test_enforce_production_helper_remains_unavailable_without_ratification",
        ),
    )
    if startup_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_startup_self_check_prerequisite_missing",
                "shadow readiness requires enabled-mode self-check blocker semantics",
            )
        )

    telemetry_missing = (
        _capability_policy_missing_tokens(
            asgi_source,
            (
                "CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE",
                "CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE",
                "non_authoritative",
                "shadow_only",
                "no_runtime_effect",
                "runtime_decision",
                "candidate_deny_category",
                "may_deny",
            ),
        )
        + _capability_policy_missing_tokens(
            adapter_test_source,
            (
                "test_shadow_pass_through_event_is_non_authoritative_no_runtime_effect",
                "test_shadow_would_deny_event_is_non_authoritative_candidate_signal",
                "test_observability_failure_does_not_change_deny_or_pass_through_outcomes",
            ),
        )
        + _capability_policy_missing_tokens(
            mount_plan_test_source,
            (
                "test_shadow_telemetry_off_removes_sink_and_remains_pass_through",
                "CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC",
            ),
        )
    )
    if telemetry_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_telemetry_prerequisite_missing",
                "shadow readiness requires non-authoritative envelope and telemetry tests",
            )
        )

    redaction_missing = _capability_policy_missing_tokens(
        adapter_test_source,
        (
            "test_observability_redacts_token_bearing_path_observations",
            "test_observability_redacts_unmatched_hls_segment_like_paths",
            "test_observability_redacts_invitation_token_path_families",
        ),
    )
    if redaction_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_redaction_prerequisite_missing",
                "shadow readiness requires token-bearing path redaction tests",
            )
        )

    skew_missing = _capability_policy_missing_tokens(
        asgi_source,
        (
            "CAPABILITY_POLICY_ADAPTER_VERSION",
            "REGISTRY_VERSION",
            "FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH",
            "telemetry_mode",
            "self_check_blockers",
            "adapter_mounted",
            "may_deny",
        ),
    ) + _capability_policy_missing_tokens(
        mount_plan_test_source,
        (
            "test_operational_metadata_is_safe_and_explicit",
            "test_operational_metadata_snapshot_hash_changes_with_route_order",
        ),
    )
    if skew_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_skew_metadata_prerequisite_missing",
                "shadow readiness requires safe rollout and skew metadata tests",
            )
        )

    combined_contract_source = (
        governance_contract_source + "\n" + registry_contract_source
    )
    wording_missing = [
        group[0]
        for group in CAPABILITY_POLICY_SHADOW_FORBIDDEN_WORDING_GROUPS
        if not _capability_policy_shadow_wording_group_present(
            combined_contract_source,
            group,
        )
    ] + _capability_policy_missing_tokens(
        combined_contract_source.lower(),
        CAPABILITY_POLICY_SHADOW_ALLOWED_WORDING,
    )
    wording_allows_forbidden = (
        _capability_policy_shadow_contract_allows_forbidden_wording(
            governance_contract_source
        )
        or _capability_policy_shadow_contract_allows_forbidden_wording(
            registry_contract_source
        )
    )
    if wording_missing or wording_allows_forbidden:
        blockers.append(
            _blocker(
                "capability_policy_shadow_operational_wording_unsafe",
                "shadow readiness requires explicit non-authoritative dashboard wording",
            )
        )

    latency_missing = _capability_policy_missing_tokens(
        mount_plan_test_source,
        (
            "test_latency_and_concurrency_smoke_remain_required_before_real_mount",
            "latency_smoke",
            "concurrency_smoke",
        ),
    )
    if latency_missing:
        blockers.append(
            _blocker(
                "capability_policy_shadow_latency_concurrency_prerequisite_missing",
                "shadow readiness requires latency/concurrency smoke as a pre-enable condition",
            )
        )

    blockers.extend(_capability_policy_deploy_shadow_scope_blockers(deploy_source))

    return []


def evaluate_gate(manifest: dict[str, Any], gate_id: str) -> dict[str, Any]:
    if gate_id not in SUPPORTED_GATES:
        raise ValueError(f"unsupported preflight gate: {gate_id}")

    blockers = _manifest_invariant_blockers(manifest)
    _append_capability_scope_blockers(manifest, gate_id, blockers)
    allowed_non_pass: list[str] = []
    if not blockers:
        if gate_id == "mcp_bootstrap":
            allowed_non_pass = _append_mcp_bootstrap_blockers(manifest, blockers)
        elif gate_id == "backend_startup":
            allowed_non_pass = _append_backend_startup_blockers(manifest, blockers)
        elif gate_id == "production_backend_startup":
            allowed_non_pass = _append_production_backend_startup_blockers(
                manifest,
                blockers,
            )
        elif gate_id == "staging_backend_startup":
            allowed_non_pass = _append_staging_backend_startup_blockers(
                manifest,
                blockers,
            )
        elif gate_id == "baseline_replay":
            allowed_non_pass = _append_baseline_replay_blockers(manifest, blockers)
        elif gate_id == "deployment":
            allowed_non_pass = _append_deployment_blockers(manifest, blockers)
        elif gate_id == "ci_validate":
            allowed_non_pass = _append_ci_validate_blockers(manifest, blockers)
        elif gate_id == "live_authority_readonly":
            allowed_non_pass = _append_live_authority_readonly_blockers(
                manifest,
                blockers,
            )
        elif gate_id == "capability_policy_mount":
            allowed_non_pass = _append_capability_policy_mount_blockers(
                manifest,
                blockers,
            )
        elif gate_id == "capability_policy_shadow_readiness":
            allowed_non_pass = _append_capability_policy_shadow_readiness_blockers(
                manifest,
                blockers,
            )

    state = "FAIL" if blockers else "PASS"
    python_runtime = _authority(manifest, "python").get("current_runtime") or {}
    return {
        "id": gate_id,
        "state": state,
        "blocking_reasons": blockers,
        "allowed_non_pass_authorities": sorted(set(allowed_non_pass)),
        "python_runtime_reasons": python_runtime.get("reasons", []),
    }


def format_gate_failure(gate_result: dict[str, Any]) -> str:
    reasons = gate_result.get("blocking_reasons") or []
    codes = [
        str(reason.get("code"))
        for reason in reasons
        if isinstance(reason, dict) and reason.get("code")
    ]
    code_text = ",".join(codes) if codes else "unknown"
    # Fixed diagnostic identifiers only: no paths, environment values or
    # provider payloads may reach the startup log through this field.
    python_reasons = [
        reason for reason in gate_result.get("python_runtime_reasons", [])
        if isinstance(reason, str) and re.fullmatch(r"[a-z_]+(?::[a-z_,]+)?", reason)
    ]
    suffix = " PYTHON_REASONS=" + ",".join(python_reasons) if python_reasons else ""
    return f"PREFLIGHT_GATE={gate_result.get('id')} BLOCKED={code_text}{suffix}"


def _redact_output(value: Any) -> str:
    text = str(value)
    for pattern, replacement in SECRET_REDACTION_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _bool_text(value: Any) -> str:
    return "true" if value is True else "false" if value is False else "unknown"


def _selected_gate(manifest: dict[str, Any]) -> dict[str, Any] | None:
    selected = manifest.get("selected_gate")
    return selected if isinstance(selected, dict) else None


def _normalize_blocking_reason(
    reason: Any,
    *,
    fallback_prefix: str = "blocking_reason",
) -> dict[str, str]:
    if isinstance(reason, dict):
        raw_code = reason.get("code") or fallback_prefix
        raw_message = reason.get("message") or raw_code
    else:
        raw_code = str(reason or fallback_prefix)
        raw_message = raw_code
    return {
        "code": _redact_output(raw_code),
        "message": _redact_output(raw_message),
    }


def _blocking_reasons(manifest: dict[str, Any]) -> list[dict[str, str]]:
    selected = _selected_gate(manifest)
    if selected is not None:
        reasons = selected.get("blocking_reasons") or []
        return [
            _normalize_blocking_reason(reason, fallback_prefix="selected_gate_blocker")
            for reason in reasons
        ]

    normalized: list[dict[str, str]] = []
    gates = manifest.get("gates") or []
    if not isinstance(gates, list):
        return normalized
    for gate in gates:
        if not isinstance(gate, dict) or gate.get("state") == "PASS":
            continue
        gate_id = str(gate.get("id") or "gate")
        for reason in gate.get("blocking_reasons") or []:
            normalized.append(
                _normalize_blocking_reason(
                    reason,
                    fallback_prefix=f"{gate_id}_blocker",
                )
            )
    return normalized


def remediation_hint(code: str) -> str:
    normalized = str(code or "").strip()
    if normalized in REMEDIATION_HINTS:
        return REMEDIATION_HINTS[normalized]

    for suffix in sorted(LIVE_FAILURE_CLASSES, key=len, reverse=True):
        if normalized.endswith(f"_{suffix}"):
            return REMEDIATION_HINTS[suffix]

    if normalized.startswith("database_authority_"):
        return "Inspect database safe-class evidence and fix the canonical DB target."
    if normalized.endswith("_authority_not_pass"):
        return "Satisfy direct authority evidence before using this gate."
    if normalized.endswith("_authority_fail"):
        return "Fix the failing authority before continuing the selected workflow."
    if normalized.endswith("_authority_unknown"):
        return "Provide direct evidence for this authority or choose an UNKNOWN-compatible workflow."
    if normalized.endswith("_authority_offline"):
        return "Configure the authority or choose an OFFLINE-compatible workflow."
    if normalized.endswith("_authority_degraded"):
        return "Fix degraded required evidence before continuing this workflow."
    if normalized.startswith("live_") and normalized.endswith("_result_invalid"):
        return "Regenerate the live verification result; do not rely on malformed live evidence."

    return "Inspect the selected gate blocker and fix canonical authority evidence; do not bypass gates."


def _safe_to_do(manifest: dict[str, Any]) -> list[str]:
    selected = _selected_gate(manifest)
    items = [
        "Read the canonical preflight manifest.",
        "Use static/no-authority diagnostics.",
    ]
    if selected is not None and selected.get("state") == "PASS":
        items.append(f"Proceed with selected gate: {selected.get('id')}.")
    elif selected is None:
        items.append(
            "Select an explicit gate before treating any workflow as authorized."
        )
    return [_redact_output(item) for item in items]


def _blocked_from_doing(manifest: dict[str, Any]) -> list[str]:
    selected = _selected_gate(manifest)
    items = [
        "Mutation, deployment, and baseline replay from this diagnostic output.",
        "Live authority claims unless direct read-only verification is explicitly requested.",
    ]
    if selected is not None and selected.get("state") != "PASS":
        items.append(f"Selected gated workflow: {selected.get('id')}.")
    return [_redact_output(item) for item in items]


def _authority_rows(manifest: dict[str, Any]) -> list[tuple[str, str]]:
    authorities = manifest.get("authorities") or {}
    rows: list[tuple[str, str]] = []
    for name in AUTHORITY_KEYS:
        item = authorities.get(name) if isinstance(authorities, dict) else None
        state = item.get("state") if isinstance(item, dict) else "MISSING"
        rows.append((name, str(state or "UNKNOWN")))
    return rows


def _gate_label(manifest: dict[str, Any]) -> tuple[str, str]:
    selected = _selected_gate(manifest)
    if selected is None:
        return "none", "NOT_EVALUATED"
    return str(selected.get("id") or "unknown"), str(selected.get("state") or "UNKNOWN")


def render_summary(manifest: dict[str, Any]) -> str:
    gate_id, gate_state = _gate_label(manifest)
    reasons = _blocking_reasons(manifest)
    lines = [
        "Aveli Preflight Summary",
        f"Overall state: {_redact_output(manifest.get('overall_state', 'UNKNOWN'))}",
        f"Selected mode: {_redact_output(manifest.get('mode', 'unknown'))}",
        f"Selected gate: {_redact_output(gate_id)}",
        f"Gate result: {_redact_output(gate_state)}",
        f"Mutation allowed: {_bool_text(manifest.get('mutation_allowed'))}",
        f"Secret values printed: {_bool_text(manifest.get('secret_values_printed'))}",
        "",
        "Authority table:",
    ]
    lines.extend(
        f"- {name}: {_redact_output(state)}"
        for name, state in _authority_rows(manifest)
    )
    lines.extend(["", "Blocking reasons:"])
    if reasons:
        lines.extend(
            f"- {reason['code']}: {reason['message']}"
            for reason in sorted(reasons, key=lambda item: item["code"])
        )
    else:
        lines.append("- none")

    lines.extend(["", "Safe to do:"])
    lines.extend(f"- {item}" for item in _safe_to_do(manifest))
    lines.extend(["", "Blocked from doing:"])
    lines.extend(f"- {item}" for item in _blocked_from_doing(manifest))

    lines.extend(["", "Remediation hints:"])
    if reasons:
        unique_codes = sorted({reason["code"] for reason in reasons})
        lines.extend(
            f"- {code}: {_redact_output(remediation_hint(code))}"
            for code in unique_codes
        )
    else:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def render_ci_markdown(manifest: dict[str, Any], *, artifact_note: bool = False) -> str:
    gate_id, gate_state = _gate_label(manifest)
    reasons = _blocking_reasons(manifest)
    lines = [
        "# Aveli Preflight",
        "",
        f"- **Overall state:** `{_redact_output(manifest.get('overall_state', 'UNKNOWN'))}`",
        f"- **Mode:** `{_redact_output(manifest.get('mode', 'unknown'))}`",
        f"- **Selected gate:** `{_redact_output(gate_id)}`",
        f"- **Gate state:** `{_redact_output(gate_state)}`",
        f"- **Mutation allowed:** `{_bool_text(manifest.get('mutation_allowed'))}`",
        f"- **Secret values printed:** `{_bool_text(manifest.get('secret_values_printed'))}`",
        "",
        "## Authorities",
        "",
        "| Authority | State |",
        "| --- | --- |",
    ]
    lines.extend(
        f"| `{name}` | `{_redact_output(state)}` |"
        for name, state in _authority_rows(manifest)
    )
    lines.extend(["", "## Blocking Reasons", ""])
    if reasons:
        lines.extend(
            f"- `{reason['code']}`: {reason['message']}"
            for reason in sorted(reasons, key=lambda item: item["code"])
        )
    else:
        lines.append("- none")

    lines.extend(["", "## Remediation Hints", ""])
    if reasons:
        for code in sorted({reason["code"] for reason in reasons}):
            lines.append(f"- `{code}`: {_redact_output(remediation_hint(code))}")
    else:
        lines.append("- none")

    if artifact_note:
        lines.extend(
            [
                "",
                "## Artifacts",
                "",
                f"- `{ARTIFACT_MANIFEST_FILENAME}`",
                f"- `{ARTIFACT_SUMMARY_FILENAME}`",
            ]
        )
    return "\n".join(lines) + "\n"


def write_preflight_artifacts(manifest: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / ARTIFACT_MANIFEST_FILENAME
    summary_path = output_dir / ARTIFACT_SUMMARY_FILENAME
    manifest_path.write_text(_dump_json(manifest) + "\n", encoding="utf-8")
    summary_path.write_text(render_ci_markdown(manifest), encoding="utf-8")


def ensure_gate(
    gate_id: str,
    *,
    root: Path | None = None,
    mode: str = "audit",
    live_options: LiveReadOnlyOptions | None = None,
    probe_runners: LiveProbeRunners | None = None,
    required_capabilities: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    manifest = build_manifest(
        root,
        mode=mode,
        live_options=live_options,
        probe_runners=probe_runners,
        required_capabilities=required_capabilities,
    )
    gate_result = evaluate_gate(manifest, gate_id)
    if gate_result["state"] != "PASS":
        raise PreflightGateError(gate_result)
    return manifest


def _dump_json(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Emit the read-only Aveli deterministic preflight manifest."
    )
    parser.add_argument("--mode", choices=sorted(SUPPORTED_MODES), default="audit")
    parser.add_argument("--format", choices=sorted(SUPPORTED_FORMATS), default="json")
    parser.add_argument("--root", default=str(ROOT_DIR))
    parser.add_argument("--gate", choices=sorted(SUPPORTED_GATES), default=None)
    parser.add_argument("--require-capability", action="append", default=[])
    parser.add_argument("--allow-live-readonly", action="store_true")
    parser.add_argument(
        "--live-authority",
        action="append",
        choices=sorted(SUPPORTED_LIVE_AUTHORITIES),
        default=[],
    )
    parser.add_argument("--target", choices=sorted(SUPPORTED_TARGETS), default=None)
    parser.add_argument("--api-base-url", default=None)
    parser.add_argument("--mcp-base-url", default=None)
    parser.add_argument("--expected-fly-app", default=None)
    parser.add_argument("--expected-supabase-project-ref", default=None)
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_LIVE_TIMEOUT_MS)
    parser.add_argument("--ci-live-readonly", action="store_true")
    parser.add_argument(
        "--deployment-env-mode",
        choices=sorted(SUPPORTED_DEPLOYMENT_ENV_MODES),
        default="all",
    )
    parser.add_argument("--ratified-release-artifact-root", default=None)
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args(argv)
    if args.timeout_ms > MAX_LIVE_TIMEOUT_MS:
        parser.error(f"--timeout-ms must be <= {MAX_LIVE_TIMEOUT_MS}")
    if args.timeout_ms <= 0:
        parser.error("--timeout-ms must be positive")
    if args.deployment_env_mode == "process-only":
        if args.gate != "deployment":
            parser.error(
                "--deployment-env-mode process-only is only valid for --gate deployment"
            )

    live_options = LiveReadOnlyOptions(
        allow_live_readonly=args.allow_live_readonly,
        live_authorities=tuple(args.live_authority or ()),
        target=args.target,
        api_base_url=args.api_base_url,
        mcp_base_url=args.mcp_base_url,
        expected_fly_app=args.expected_fly_app,
        expected_supabase_project_ref=args.expected_supabase_project_ref,
        timeout_ms=args.timeout_ms,
        ci_live_readonly=args.ci_live_readonly,
        deployment_env_mode=args.deployment_env_mode,
        ratified_release_artifact_root=(
            None
            if args.ratified_release_artifact_root is None
            else Path(args.ratified_release_artifact_root).expanduser().resolve()
        ),
    )
    process_only_error = _process_only_deployment_env_mode_error(live_options)
    if process_only_error is not None:
        parser.error(process_only_error)
    try:
        manifest = build_manifest(
            Path(args.root),
            mode=args.mode,
            live_options=live_options,
            required_capabilities=tuple(args.require_capability),
        )
    except CapabilityDeclarationError as exc:
        parser.error(str(exc))
    exit_code = 0
    if args.gate:
        gate_result = evaluate_gate(manifest, args.gate)
        manifest["selected_gate"] = gate_result
        if gate_result["state"] != "PASS":
            exit_code = 1
    if args.output_dir:
        write_preflight_artifacts(manifest, Path(args.output_dir))
    if args.format == "json":
        print(_dump_json(manifest))
        return exit_code
    if args.format == "summary":
        print(render_summary(manifest), end="")
        return exit_code
    if args.format == "ci":
        print(render_ci_markdown(manifest, artifact_note=bool(args.output_dir)), end="")
        return exit_code
    raise ValueError(f"unsupported preflight format: {args.format}")


if __name__ == "__main__":
    raise SystemExit(main())
