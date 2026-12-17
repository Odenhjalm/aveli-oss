from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from backend.bootstrap.preflight import LiveReadOnlyOptions, PreflightGateError, ensure_gate

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
PRODUCTION_ENV_VALUES = {"prod", "production", "live"}
EXPECTED_PRODUCTION_FLY_APP = "aveli"
STAGING_ENV_VALUES = {"stage", "staging"}
EXPECTED_APPLE_SANDBOX_FLY_APP = "aveli-apple-sandbox"


# --- WINDOWS EVENT LOOP FIX ---
def _apply_windows_selector_policy() -> None:
    """Ensure psycopg-compatible event loop on Windows BEFORE uvicorn starts."""
    if sys.platform != "win32":
        return

    selector_policy_type = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
    if selector_policy_type is None:
        return

    current_policy = asyncio.get_event_loop_policy()
    if isinstance(current_policy, selector_policy_type):
        return

    asyncio.set_event_loop_policy(selector_policy_type())


# --- CONFIG HELPERS ---
def _port() -> int:
    raw = str(os.environ.get("PORT", 8080)).strip() or "8080"
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"[AVELI] Invalid PORT value: {raw}") from exc


def _app_env() -> str:
    raw = os.environ.get("APP_ENV") or os.environ.get("ENVIRONMENT") or os.environ.get("ENV") or ""
    return raw.strip().lower()


def _production_runtime_active() -> bool:
    return _app_env() in PRODUCTION_ENV_VALUES


def _staging_runtime_active() -> bool:
    return _app_env() in STAGING_ENV_VALUES


def _startup_gate() -> tuple[
    str,
    LiveReadOnlyOptions | None,
    tuple[str, ...],
]:
    if _staging_runtime_active():
        return (
            "staging_backend_startup",
            LiveReadOnlyOptions(
                allow_live_readonly=True,
                live_authorities=("startup_database",),
                target="staging",
                expected_fly_app=EXPECTED_APPLE_SANDBOX_FLY_APP,
                expected_supabase_project_ref=os.environ.get("SUPABASE_PROJECT_REF"),
            ),
            ("local:backend-runtime", "external:remote-database"),
        )
    if not _production_runtime_active():
        return (
            "backend_startup",
            None,
            ("local:database", "local:backend-runtime"),
        )
    return (
        "production_backend_startup",
        LiveReadOnlyOptions(
            allow_live_readonly=True,
            live_authorities=("startup_database",),
            target="production",
            expected_fly_app=EXPECTED_PRODUCTION_FLY_APP,
        ),
        (
            "local:backend-runtime",
            "external:remote-database",
            "production:read-evidence",
        ),
    )


def _local_verification_host() -> str:
    requested = os.environ.get("AVELI_LOCAL_VERIFY_BIND")
    if requested is None:
        return "0.0.0.0"
    try:
        db = urlsplit(os.environ.get("DATABASE_URL", ""))
        valid_database = (
            db.scheme == "postgresql"
            and db.hostname == "127.0.0.1"
            and bool(db.path.strip("/"))
            and (db.port is None or db.port > 0)
            and db.query in ("", "sslmode=disable")
            and not db.fragment
        )
    except ValueError:
        valid_database = False
    if not (
        requested == "127.0.0.1"
        and os.environ.get("APP_ENV") == "local"
        and all(os.environ.get(k, "local") == "local" for k in ("ENVIRONMENT", "ENV"))
        and os.environ.get("AVELI_ENV_SOURCE_AUTHORITY") == "process"
        and os.environ.get("BASELINE_MODE") == "V2"
        and os.environ.get("BASELINE_PROFILE") == "local_dev"
        and valid_database
        and all(
            not os.environ.get(k) or os.environ[k] == os.environ["DATABASE_URL"]
            for k in ("SUPABASE_DB_URL", "AVELI_TEST_DATABASE_URL")
        )
        and not any(
            os.environ.get(k)
            for k in (
                "FLY_APP_NAME",
                "FLY_MACHINE_ID",
                "K_SERVICE",
                "AWS_EXECUTION_ENV",
                "DYNO",
                "AVELI_SETTINGS_ENV_FILE_PROFILE",
            )
        )
    ):
        raise SystemExit('[AVELI] Local verification profile rejected')
    return requested


# --- MAIN ENTRYPOINT ---
def main() -> None:
    print("[AVELI] Bootstrapping backend...")
    host = _local_verification_host()
    gate_id, live_options, required_capabilities = _startup_gate()
    try:
        ensure_gate(
            gate_id,
            root=ROOT_DIR,
            live_options=live_options,
            required_capabilities=required_capabilities,
        )
    except PreflightGateError as exc:
        raise SystemExit(f"[AVELI PREFLIGHT] {exc}") from exc

    # Windows compatibility fix
    _apply_windows_selector_policy()

    port = _port()
    os.environ["AVELI_REQUIRES_CAPABILITIES"] = ",".join(required_capabilities)
    print(f"[AVELI] HOST={host} PORT={port}")

    # Start server
    import uvicorn

    uvicorn.run(
        "app.main:app",
        app_dir=str(BACKEND_DIR),
        host=host,
        port=port,
        reload=False,
    )


# --- CLI ---
if __name__ == "__main__":
    main()
