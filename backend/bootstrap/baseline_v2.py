from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar
from urllib.parse import urlsplit

from backend.bootstrap.load_env import load_env


ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_DIR = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots"
BASELINE_V2_LOCK_FILE = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"

REPLAY_OWNED_SCHEMAS = ("app",)
EXTERNAL_SUBSTRATE_SCHEMAS = ("auth", "storage")
BASELINE_MODE_ENV = "BASELINE_MODE"
DEFAULT_BASELINE_MODE = "V2"
BASELINE_PROFILE_ENV = "BASELINE_PROFILE"
LOCAL_DEV_PROFILE = "local_dev"
HOSTED_SUPABASE_PROFILE = "hosted_supabase"
SUPPORTED_BASELINE_PROFILES = (LOCAL_DEV_PROFILE, HOSTED_SUPABASE_PROFILE)
ALLOW_HOSTED_BASELINE_REPLAY_ENV = "ALLOW_HOSTED_BASELINE_REPLAY"
BASELINE_RESET_CLASS_ENV = "BASELINE_RESET_CLASS"
STATELESS_VERIFICATION_RESET_CLASS = "stateless_verification"
STATEFUL_BUSINESS_RESET_CLASS = "stateful_business"
SUPPORTED_BASELINE_RESET_CLASSES = (
    STATELESS_VERIFICATION_RESET_CLASS,
    STATEFUL_BUSINESS_RESET_CLASS,
)
CLOUD_RUNTIME_ENV_KEYS = (
    "FLY_APP_NAME",
    "FLY_MACHINE_ID",
    "FLY_PROCESS_GROUP",
    "FLY_REGION",
    "K_SERVICE",
    "AWS_EXECUTION_ENV",
    "DYNO",
)
PRODUCTION_ENV_VALUES = {"prod", "production", "live"}
LOCAL_SITE_PACKAGES_DISABLED_ENV_VALUES = PRODUCTION_ENV_VALUES | {"stage", "staging"}
DISABLE_LOCAL_SITE_PACKAGES_ENV = "AVELI_DISABLE_LOCAL_VENV_SITE_PACKAGES"
TRUTHY_ENV_VALUES = {"1", "true", "yes", "on"}
SLOT_ESTABLISHMENT_EFFECTIVE_FROM = 160
SLOT_ESTABLISHMENT_GRANDFATHERED_THROUGH = 159
SLOT_ESTABLISHMENT_AUTHORITY_ID = "BVSEG-2026-09-04-v1"
SLOT_ESTABLISHMENT_RATIFICATION_ID = "BVSEG-RATIFICATION-2026-09-04-v1"
SLOT_ESTABLISHMENT_REQUIRED_FIELDS = (
    "predecessor_slot",
    "implementation_authority_id",
    "implementation_authority_class",
    "implementation_ratification_id",
    "implementation_ratification_path",
    "implementation_ratification_sha256",
    "authority_contract_bindings",
    "system_manifest_binding_key",
    "owner_stage_id",
    "complete_mutation_set_id",
    "establishment_state",
)
_LOWER_HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")
LOCAL_DATABASE_HOSTS = {"127.0.0.1", "localhost", "::1", "db", "host.docker.internal"}
RUNTIME_TIMEOUT_GUCS = (
    "statement_timeout",
    "lock_timeout",
    "idle_in_transaction_session_timeout",
)
READONLY_ROLLBACK_CLOSED_CONNECTION_SQLSTATES = {
    "08003",
    "08006",
    "57P01",
    "57P02",
    "57P03",
    "EDBHANDLEREXITED",
}
READONLY_ROLLBACK_CLOSED_CONNECTION_MARKERS = (
    "connection to database closed",
    "connection is closed",
    "connection already closed",
    "server closed the connection",
    "closed the connection unexpectedly",
    "edbhandlerexited",
)
_TIMEOUT_VALUE_RE = re.compile(r"^(?P<value>\d+)(?P<unit>ms|s|min|h|d)?$", re.IGNORECASE)
_TIMEOUT_UNIT_TO_MS = {
    None: 1,
    "ms": 1,
    "s": 1_000,
    "min": 60_000,
    "h": 3_600_000,
    "d": 86_400_000,
}


class BaselineV2Error(RuntimeError):
    """Raised when the local DB is not an empty or valid Baseline V2 state."""


_RuntimeVerifyResult = TypeVar("_RuntimeVerifyResult")
RuntimeVerifyProgress = Callable[[str, float | None], None]


def _emit_runtime_verify_progress(
    progress: RuntimeVerifyProgress | None,
    checkpoint: str,
    elapsed_seconds: float | None = None,
) -> None:
    if progress is not None:
        progress(checkpoint, elapsed_seconds)


def _runtime_verify_step(
    progress: RuntimeVerifyProgress | None,
    step_name: str,
    operation: Callable[[], _RuntimeVerifyResult],
) -> _RuntimeVerifyResult:
    started_at = time.monotonic()
    _emit_runtime_verify_progress(progress, f"runtime_verify.{step_name}.start")
    try:
        result = operation()
    except BaseException:
        _emit_runtime_verify_progress(
            progress,
            f"runtime_verify.{step_name}.fail",
            time.monotonic() - started_at,
        )
        raise
    _emit_runtime_verify_progress(
        progress,
        f"runtime_verify.{step_name}.complete",
        time.monotonic() - started_at,
    )
    return result


def _readonly_rollback_failure_is_closed_connection(
    exc: BaseException,
    conn: psycopg.Connection,
) -> bool:
    sqlstate = str(getattr(exc, "sqlstate", "") or "").strip().upper()
    if sqlstate in READONLY_ROLLBACK_CLOSED_CONNECTION_SQLSTATES:
        return True
    if bool(getattr(conn, "closed", False)):
        return True
    message = str(exc).lower()
    return any(
        marker in message
        for marker in READONLY_ROLLBACK_CLOSED_CONNECTION_MARKERS
    )


def _safe_exception_class_name(exc: BaseException) -> str:
    class_name = type(exc).__name__ or "unknown"
    safe_name = re.sub(r"[^A-Za-z0-9_]+", "_", class_name).strip("_")
    return safe_name or "unknown"


def _rollback_readonly_transaction(
    conn: psycopg.Connection,
    *,
    schema_verification_succeeded: bool,
    progress: RuntimeVerifyProgress | None = None,
) -> None:
    started_at = time.monotonic()
    _emit_runtime_verify_progress(
        progress,
        "runtime_verify.readonly_transaction.rollback.start",
    )
    try:
        conn.rollback()
    except Exception as exc:
        elapsed_seconds = time.monotonic() - started_at
        _emit_runtime_verify_progress(
            progress,
            "runtime_verify.readonly_transaction.rollback."
            f"exception_class.{_safe_exception_class_name(exc)}",
            elapsed_seconds,
        )
        if not schema_verification_succeeded:
            _emit_runtime_verify_progress(
                progress,
                "runtime_verify.readonly_transaction.rollback.secondary_fail_ignored",
                elapsed_seconds,
            )
            return
        if _readonly_rollback_failure_is_closed_connection(exc, conn):
            _emit_runtime_verify_progress(
                progress,
                "runtime_verify.readonly_transaction.rollback.closed_connection_ignored",
                elapsed_seconds,
            )
            return
        _emit_runtime_verify_progress(
            progress,
            "runtime_verify.readonly_transaction.rollback.fail",
            elapsed_seconds,
        )
        raise
    _emit_runtime_verify_progress(
        progress,
        "runtime_verify.readonly_transaction.rollback.complete",
        time.monotonic() - started_at,
    )


def _lf_normalized_sql_bytes(path: Path) -> bytes:
    source = path.read_text(encoding="utf-8")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.encode("utf-8")


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(_lf_normalized_sql_bytes(path)).hexdigest()


def _slot_sql_in_managed_transaction(path: Path) -> str:
    """Keep the caller's transaction for the already-sealed 0171 artifact.

    Its original BEGIN/COMMIT escaped the release controller's savepoint.
    Preserve the published SQL and digest, but execute its DDL inside the
    transaction owned by replay/cutover. This is a digest-bound repair for
    that exact artifact, not general SQL rewriting or a relaxed verifier.
    """
    source_bytes = _lf_normalized_sql_bytes(path)
    source = source_bytes.decode("utf-8")
    if path.name != "V2_0171_campaign_active_learners.sql":
        return source
    if hashlib.sha256(source_bytes).hexdigest() != (
        "acc31bd678d0c38cb57397ff7131ae9f5a81c977db58e86426cda277a3d19974"
    ):
        raise BaselineV2Error("slot 0171 transaction repair requires its sealed digest")
    prefix, opening, body = source.partition("\nbegin;\n")
    ending = "\ncommit;\n"
    if not opening or not body.endswith(ending):
        raise BaselineV2Error("slot 0171 transaction envelope does not match")
    return prefix + "\n" + body.removesuffix(ending) + "\n"


def _load_v2_lock() -> dict[str, object]:
    try:
        payload = json.loads(BASELINE_V2_LOCK_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BaselineV2Error(f"missing V2 lock file: {BASELINE_V2_LOCK_FILE}") from exc
    except json.JSONDecodeError as exc:
        raise BaselineV2Error(f"invalid V2 lock JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise BaselineV2Error("V2 lock must contain a JSON object")
    if payload.get("status") == "SOURCE_ONLY":
        raise BaselineV2Error("Source inventory has no measured runtime attestation")
    if payload.get("manifest_version") != 3:
        raise BaselineV2Error("V2 lock manifest_version must be 3")
    if payload.get("baseline_dir") != "backend/supabase/baseline_v2_slots":
        raise BaselineV2Error("V2 lock baseline_dir must be backend/supabase/baseline_v2_slots")
    if payload.get("hash_strategy") != "sha256_lf_normalized_utf8":
        raise BaselineV2Error("V2 lock hash_strategy must be sha256_lf_normalized_utf8")

    return payload


def _lock_slots(payload: dict[str, object]) -> tuple[dict[str, object], ...]:
    slots = payload.get("slots")
    if not isinstance(slots, list) or not slots:
        raise BaselineV2Error("V2 lock must contain a non-empty slots list")

    locked_slots: list[dict[str, object]] = []
    for entry in slots:
        if not isinstance(entry, dict):
            raise BaselineV2Error("each V2 lock slot entry must be an object")
        locked_slots.append(entry)

    expected_sequence = list(range(1, len(locked_slots) + 1))
    actual_sequence = [int(entry.get("slot", -1)) for entry in locked_slots]
    if actual_sequence != expected_sequence:
        raise BaselineV2Error(
            f"V2 lock slot sequence mismatch: expected {expected_sequence}, got {actual_sequence}"
        )

    return tuple(locked_slots)


def _locked_file_entries(payload: dict[str, object], key: str) -> tuple[dict[str, object], ...]:
    entries = payload.get(key)
    if not isinstance(entries, list):
        raise BaselineV2Error(f"V2 lock must contain {key}")

    locked_entries: list[dict[str, object]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise BaselineV2Error(f"each {key} entry must be an object")
        locked_entries.append(entry)

    return tuple(locked_entries)


def _verify_locked_file_entry(
    entry: dict[str, object],
    *,
    label: str,
    expected_parent: Path | None = None,
) -> Path:
    filename = entry.get("filename")
    relative_path = entry.get("path")
    expected_hash = entry.get("sha256")

    if not isinstance(filename, str) or not filename:
        raise BaselineV2Error(f"{label} is missing filename")
    if not isinstance(relative_path, str) or not relative_path:
        raise BaselineV2Error(f"{label} is missing path")
    if not isinstance(expected_hash, str) or len(expected_hash) != 64:
        raise BaselineV2Error(f"{label} is missing sha256")

    path = ROOT_DIR / relative_path
    if expected_parent is not None and path.parent != expected_parent:
        raise BaselineV2Error(f"{label} points outside expected directory: {relative_path}")
    if path.name != filename:
        raise BaselineV2Error(f"{label} filename mismatch: {filename} != {path.name}")
    if not path.is_file():
        raise BaselineV2Error(f"{label} missing on disk: {relative_path}")

    actual_hash = _sha256_lf(path)
    if actual_hash != expected_hash:
        raise BaselineV2Error(
            f"{label} hash mismatch for {filename}: expected {expected_hash}, got {actual_hash}"
        )

    return path


def _verify_lock_model(payload: dict[str, object]) -> None:
    ownership = payload.get("replay_ownership")
    if not isinstance(ownership, dict):
        raise BaselineV2Error("V2 lock must define replay_ownership")
    if tuple(ownership.get("replay_owned_schemas", ())) != REPLAY_OWNED_SCHEMAS:
        raise BaselineV2Error("V2 lock replay_owned_schemas must be ['app']")
    if tuple(ownership.get("external_substrate_schemas", ())) != EXTERNAL_SUBSTRATE_SCHEMAS:
        raise BaselineV2Error("V2 lock external_substrate_schemas must be ['auth', 'storage']")

    profiles = payload.get("execution_profiles")
    if not isinstance(profiles, dict):
        raise BaselineV2Error("V2 lock must define execution_profiles")
    for profile in SUPPORTED_BASELINE_PROFILES:
        if profile not in profiles:
            raise BaselineV2Error(f"V2 lock is missing execution profile {profile}")

    substrate_interfaces = payload.get("substrate_interfaces")
    if not isinstance(substrate_interfaces, dict):
        raise BaselineV2Error("V2 lock must define substrate_interfaces")
    for interface_name in ("auth.users", "storage.buckets", "storage.objects"):
        interface = substrate_interfaces.get(interface_name)
        if not isinstance(interface, dict):
            raise BaselineV2Error(f"V2 lock is missing substrate interface {interface_name}")
        columns = interface.get("required_columns")
        if not isinstance(columns, list) or not columns:
            raise BaselineV2Error(f"V2 lock substrate interface {interface_name} needs columns")


def _verify_slot_establishment_lock_model(
    payload: dict[str, object],
    locked_slots: tuple[dict[str, object], ...],
) -> None:
    governance = payload.get("slot_establishment_governance")
    if not isinstance(governance, dict):
        raise BaselineV2Error("V2 lock must define slot_establishment_governance")

    expected_governance = {
        "schema_version": 1,
        "authority_id": SLOT_ESTABLISHMENT_AUTHORITY_ID,
        "ratification_id": SLOT_ESTABLISHMENT_RATIFICATION_ID,
        "effective_from_slot": SLOT_ESTABLISHMENT_EFFECTIVE_FROM,
        "grandfathered_through_slot": SLOT_ESTABLISHMENT_GRANDFATHERED_THROUGH,
        "system_manifest_path": "governance/system_manifest.json",
        "system_manifest_binding_key": "governance.baseline_v2_slot_establishment_gate",
        "required_slot_fields": list(SLOT_ESTABLISHMENT_REQUIRED_FIELDS),
    }
    for key, expected in expected_governance.items():
        if governance.get(key) != expected:
            raise BaselineV2Error(
                f"V2 lock slot establishment {key} mismatch: "
                f"expected {expected!r}, got {governance.get(key)!r}"
            )

    prospective_fields = set(SLOT_ESTABLISHMENT_REQUIRED_FIELDS)
    for entry in locked_slots:
        slot = int(entry["slot"])
        if slot < SLOT_ESTABLISHMENT_EFFECTIVE_FROM:
            retrofitted = sorted(prospective_fields.intersection(entry))
            if retrofitted:
                raise BaselineV2Error(
                    f"historical V2 lock slot {slot:04d} carries prospective fields: "
                    + ", ".join(retrofitted)
                )
            continue

        missing = [field for field in SLOT_ESTABLISHMENT_REQUIRED_FIELDS if field not in entry]
        if missing:
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} is missing establishment fields: "
                + ", ".join(missing)
            )
        if int(entry["predecessor_slot"]) != slot - 1:
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} has wrong predecessor"
            )
        if entry["establishment_state"] != "ESTABLISHED_NOT_PRODUCTION":
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} is not established"
            )

        for key in (
            "implementation_authority_id",
            "implementation_authority_class",
            "implementation_ratification_id",
            "implementation_ratification_path",
            "owner_stage_id",
            "complete_mutation_set_id",
        ):
            if not isinstance(entry[key], str) or not str(entry[key]).strip():
                raise BaselineV2Error(
                    f"prospective V2 lock slot {slot:04d} has invalid {key}"
                )
        ratification_digest = entry["implementation_ratification_sha256"]
        if (
            not isinstance(ratification_digest, str)
            or _LOWER_HEX_64_RE.fullmatch(ratification_digest) is None
        ):
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} has invalid ratification digest"
            )

        expected_binding_key = (
            "governance.baseline_v2_slot_establishment_gate."
            f"established_slots.slot_{slot:04d}"
        )
        if entry["system_manifest_binding_key"] != expected_binding_key:
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} has invalid manifest binding key"
            )
        bindings = entry["authority_contract_bindings"]
        if not isinstance(bindings, list) or not bindings:
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} requires authority bindings"
            )
        bound_authorities: set[str] = set()
        for binding in bindings:
            if not isinstance(binding, dict):
                raise BaselineV2Error(
                    f"prospective V2 lock slot {slot:04d} has invalid authority binding"
                )
            authority_id = binding.get("authority_id")
            path = binding.get("path")
            digest = binding.get("sha256")
            if not isinstance(authority_id, str) or not authority_id.strip():
                raise BaselineV2Error(
                    f"prospective V2 lock slot {slot:04d} binding has no authority_id"
                )
            if not isinstance(path, str) or not path.strip():
                raise BaselineV2Error(
                    f"prospective V2 lock slot {slot:04d} binding has no path"
                )
            if not isinstance(digest, str) or _LOWER_HEX_64_RE.fullmatch(digest) is None:
                raise BaselineV2Error(
                    f"prospective V2 lock slot {slot:04d} binding has invalid digest"
                )
            bound_authorities.add(authority_id)
        if entry["implementation_authority_id"] not in bound_authorities:
            raise BaselineV2Error(
                f"prospective V2 lock slot {slot:04d} implementation authority is unbound"
            )


def _local_substrate_paths_from_lock(payload: dict[str, object]) -> tuple[Path, ...]:
    entries = _locked_file_entries(payload, "local_dev_substrate_files")
    paths: list[Path] = []
    for index, entry in enumerate(entries, start=1):
        path = _verify_locked_file_entry(entry, label=f"local substrate file {index}")
        paths.append(path)
    return tuple(paths)


def verify_v2_lock() -> dict[str, object]:
    payload = _load_v2_lock()
    locked_slots = _lock_slots(payload)
    _verify_lock_model(payload)
    _verify_slot_establishment_lock_model(payload, locked_slots)

    for entry in locked_slots:
        slot_number = entry["slot"]
        _verify_locked_file_entry(
            entry,
            label=f"V2 lock slot {slot_number}",
            expected_parent=BASELINE_V2_DIR,
        )

    _local_substrate_paths_from_lock(payload)

    verification = payload.get("schema_verification")
    if not isinstance(verification, dict):
        raise BaselineV2Error("V2 lock must contain schema_verification")
    if verification.get("schema_scope") != "app_owned_schema_only":
        raise BaselineV2Error("V2 lock schema_verification must use app_owned_schema_only")
    if (
        verification.get("schema_hash_algorithm")
        != "backend.bootstrap.baseline_v2.app_schema_fingerprint_v2"
    ):
        raise BaselineV2Error("V2 lock schema hash algorithm must be app_schema_fingerprint_v2")
    if not isinstance(verification.get("expected_schema_hash"), str):
        raise BaselineV2Error("V2 lock schema_verification must define expected_schema_hash")
    if not isinstance(verification.get("expected_counts"), dict):
        raise BaselineV2Error("V2 lock schema_verification must define expected_counts")

    return payload


def _schema_verification() -> dict[str, object]:
    payload = verify_v2_lock()
    verification = payload["schema_verification"]
    if not isinstance(verification, dict):
        raise BaselineV2Error("V2 lock schema_verification is invalid")
    return verification


def _runtime_env_value() -> str:
    raw = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    )
    return str(raw).strip().lower()


def _local_site_packages_allowed() -> bool:
    disabled = str(os.environ.get(DISABLE_LOCAL_SITE_PACKAGES_ENV) or "").strip().lower()
    if disabled in TRUTHY_ENV_VALUES:
        return False
    if _runtime_env_value() in LOCAL_SITE_PACKAGES_DISABLED_ENV_VALUES:
        return False
    return not any(os.environ.get(key) for key in CLOUD_RUNTIME_ENV_KEYS)


def _site_packages_match_runtime_python(candidate: Path) -> bool:
    venv_root = next((parent for parent in candidate.parents if parent.name == ".venv"), None)
    if venv_root is None:
        return False

    pyvenv_config = venv_root / "pyvenv.cfg"
    try:
        lines = pyvenv_config.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False

    for line in lines:
        key, separator, value = line.partition("=")
        if separator != "=" or key.strip() not in {"version", "version_info"}:
            continue
        parts = value.strip().split(".")
        if len(parts) < 2:
            return False
        try:
            major_minor = (int(parts[0]), int(parts[1]))
        except ValueError:
            return False
        return major_minor == (sys.version_info.major, sys.version_info.minor)

    return False


def _prepare_site_packages() -> None:
    if not _local_site_packages_allowed():
        return

    version_dir = f"python{sys.version_info.major}.{sys.version_info.minor}"
    candidates = [
        ROOT_DIR / ".venv" / "Lib" / "site-packages",
        ROOT_DIR / ".venv" / "lib" / version_dir / "site-packages",
        ROOT_DIR / "backend" / ".venv" / "Lib" / "site-packages",
        ROOT_DIR / "backend" / ".venv" / "lib" / version_dir / "site-packages",
    ]
    for candidate in candidates:
        if (
            candidate.is_dir()
            and _site_packages_match_runtime_python(candidate)
            and str(candidate) not in sys.path
        ):
            sys.path.insert(0, str(candidate))


_prepare_site_packages()

import psycopg  # noqa: E402


def baseline_mode() -> str:
    return (
        str(os.environ.get(BASELINE_MODE_ENV) or DEFAULT_BASELINE_MODE).strip().upper()
    )


def baseline_profile() -> str:
    raw_profile = os.environ.get(BASELINE_PROFILE_ENV)
    if raw_profile:
        profile = raw_profile.strip().lower()
    else:
        profile = HOSTED_SUPABASE_PROFILE if _cloud_runtime_active() else LOCAL_DEV_PROFILE

    if profile not in SUPPORTED_BASELINE_PROFILES:
        raise BaselineV2Error(
            f"unsupported {BASELINE_PROFILE_ENV}={profile!r}; "
            f"allowed profiles are {', '.join(SUPPORTED_BASELINE_PROFILES)}"
        )
    return profile


def baseline_reset_class(profile: str) -> str | None:
    raw_reset_class = os.environ.get(BASELINE_RESET_CLASS_ENV)
    if raw_reset_class:
        reset_class = raw_reset_class.strip().lower()
        if reset_class not in SUPPORTED_BASELINE_RESET_CLASSES:
            raise BaselineV2Error(
                f"unsupported {BASELINE_RESET_CLASS_ENV}={reset_class!r}; "
                f"allowed classes are {', '.join(SUPPORTED_BASELINE_RESET_CLASSES)}"
            )
        return reset_class

    if profile == LOCAL_DEV_PROFILE:
        return STATELESS_VERIFICATION_RESET_CLASS

    return None


def _database_url(database_url: str | None = None) -> str:
    if database_url:
        return database_url
    load_env()
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise BaselineV2Error("DATABASE_URL is missing")
    return value


def _parse_postgresql_database_url(database_url: str):
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise BaselineV2Error(f"DATABASE_URL must be PostgreSQL, got {parsed.scheme!r}")
    if not parsed.hostname:
        raise BaselineV2Error("DATABASE_URL must include a hostname")
    return parsed


def _cloud_runtime_active() -> bool:
    app_env = _runtime_env_value()
    mcp_mode = str(os.environ.get("MCP_MODE") or "").strip().lower()
    if app_env == "local" and mcp_mode == "local":
        return False
    return app_env in PRODUCTION_ENV_VALUES or any(os.environ.get(key) for key in CLOUD_RUNTIME_ENV_KEYS)


def _uses_supabase_transaction_pooler(parsed) -> bool:
    hostname = (parsed.hostname or "").strip().lower()
    try:
        port = parsed.port
    except ValueError:
        return False
    return "pooler.supabase.com" in hostname and port == 6543


def validate_runtime_database_url(database_url: str) -> None:
    parsed = _parse_postgresql_database_url(database_url)
    if _cloud_runtime_active() and parsed.hostname in LOCAL_DATABASE_HOSTS:
        raise BaselineV2Error(
            "runtime DATABASE_URL points to a local host while production/cloud runtime is active"
        )
    if _uses_supabase_transaction_pooler(parsed):
        raise BaselineV2Error(
            "runtime DATABASE_URL uses Supabase transaction pooler port 6543; "
            "Aveli requires session-compatible database semantics"
        )


def _require_local_database(database_url: str) -> None:
    parsed = _parse_postgresql_database_url(database_url)
    if parsed.hostname != "127.0.0.1":
        raise BaselineV2Error(
            f"V2 baseline bootstrap is local-only; DATABASE_URL host is {parsed.hostname!r}"
        )
    app_env = str(os.environ.get("APP_ENV") or "").strip().lower()
    mcp_mode = str(os.environ.get("MCP_MODE") or "").strip().lower()
    if app_env == "local" and mcp_mode == "local":
        return
    active_cloud_flags = [key for key in CLOUD_RUNTIME_ENV_KEYS if os.environ.get(key)]
    if active_cloud_flags:
        raise BaselineV2Error(
            "cloud runtime flag detected during local V2 baseline bootstrap: "
            + ", ".join(active_cloud_flags)
        )


def _fetchall(conn: psycopg.Connection, sql: str, params: tuple = ()) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def _scalar(conn: psycopg.Connection, sql: str, params: tuple = ()) -> object:
    rows = _fetchall(conn, sql, params)
    return rows[0][0] if rows else None


def _slot_paths() -> tuple[Path, ...]:
    payload = verify_v2_lock()
    return tuple(ROOT_DIR / str(entry["path"]) for entry in _lock_slots(payload))


def _local_substrate_paths() -> tuple[Path, ...]:
    payload = verify_v2_lock()
    return _local_substrate_paths_from_lock(payload)


def _managed_schemas(conn: psycopg.Connection) -> list[str]:
    rows = _fetchall(
        conn,
        """
        select nspname
          from pg_namespace
         where nspname = any(%s)
         order by nspname
        """,
        (list(REPLAY_OWNED_SCHEMAS),),
    )
    return [str(row[0]) for row in rows]


def db_is_empty(database_url: str | None = None) -> bool:
    url = _database_url(database_url)
    _require_local_database(url)
    with psycopg.connect(url, connect_timeout=5) as conn:
        return _db_is_empty(conn)


def _db_is_empty(conn: psycopg.Connection) -> bool:
    return _managed_schemas(conn) == []


def _ensure_local_substrate(conn: psycopg.Connection) -> None:
    for substrate_file in _local_substrate_paths():
        conn.execute(substrate_file.read_text(encoding="utf-8"))


def _hosted_replay_allowed() -> bool:
    return str(os.environ.get(ALLOW_HOSTED_BASELINE_REPLAY_ENV) or "").strip() == "1"


def _assert_replay_profile_allowed(profile: str) -> None:
    if profile == LOCAL_DEV_PROFILE:
        return
    if profile == HOSTED_SUPABASE_PROFILE and _hosted_replay_allowed():
        return
    raise BaselineV2Error(
        f"hosted Supabase replay requires {ALLOW_HOSTED_BASELINE_REPLAY_ENV}=1 "
        f"and {BASELINE_PROFILE_ENV}={HOSTED_SUPABASE_PROFILE}"
    )


def _assert_destructive_replay_allowed(profile: str, *, app_schema_empty: bool) -> None:
    if not app_schema_empty:
        return

    if profile == LOCAL_DEV_PROFILE:
        return

    if profile != HOSTED_SUPABASE_PROFILE:
        raise BaselineV2Error(f"unsupported replay profile {profile!r}")

    reset_class = baseline_reset_class(profile)
    if reset_class == STATELESS_VERIFICATION_RESET_CLASS:
        return

    if reset_class == STATEFUL_BUSINESS_RESET_CLASS:
        classification_reason = (
            f"{BASELINE_RESET_CLASS_ENV}={STATEFUL_BUSINESS_RESET_CLASS}"
        )
    else:
        classification_reason = (
            f"{BASELINE_RESET_CLASS_ENV} is missing for hosted destructive replay"
        )

    raise BaselineV2Error(
        "destructive app-schema replay is forbidden for protected hosted environments; "
        f"set {BASELINE_RESET_CLASS_ENV}={STATELESS_VERIFICATION_RESET_CLASS} only for "
        "an explicit stateless verification target. "
        f"Current classification: {classification_reason}. "
        "Protected business state includes app.memberships, app.orders, "
        "app.payments, app.referral_codes, and app.course_enrollments."
    )


def _replay_v2(conn: psycopg.Connection, *, profile: str) -> None:
    _assert_replay_profile_allowed(profile)

    if not _db_is_empty(conn):
        raise BaselineV2Error(
            "refusing to replay V2 into a non-empty app-owned schema state"
        )
    _assert_destructive_replay_allowed(profile, app_schema_empty=True)

    try:
        with conn.transaction():
            if profile == LOCAL_DEV_PROFILE:
                _ensure_local_substrate(conn)
            else:
                _verify_substrate_interface(conn)
            for slot in _slot_paths():
                conn.execute(_slot_sql_in_managed_transaction(slot))
    except Exception as exc:
        raise BaselineV2Error(f"V2 replay failed atomically: {exc}") from exc


def _schema_fingerprint(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
) -> str:
    payload = {
        "enums": _runtime_verify_step(
            progress,
            "schema_fingerprint.enums",
            lambda: _fetchall(
                conn,
                """
                select t.typname, array_agg(e.enumlabel order by e.enumsortorder)::text[]
                  from pg_type t
                  join pg_namespace n on n.oid = t.typnamespace
                  join pg_enum e on e.enumtypid = t.oid
                 where n.nspname = 'app'
                 group by t.typname
                 order by t.typname
                """,
            ),
        ),
        "relations": _runtime_verify_step(
            progress,
            "schema_fingerprint.relations",
            lambda: _fetchall(
                conn,
                """
                select n.nspname, c.relname, c.relkind
                  from pg_class c
                  join pg_namespace n on n.oid = c.relnamespace
                 where n.nspname = 'app'
                   and c.relkind in ('r', 'v')
                 order by 1, 2, 3
                """,
            ),
        ),
        "columns": _runtime_verify_step(
            progress,
            "schema_fingerprint.columns",
            lambda: _fetchall(
                conn,
                """
                select table_schema, table_name, column_name, ordinal_position,
                       is_nullable, data_type, udt_schema, udt_name, column_default
                  from information_schema.columns
                 where table_schema = 'app'
                 order by table_schema, table_name, ordinal_position
                """,
            ),
        ),
        "constraints": _runtime_verify_step(
            progress,
            "schema_fingerprint.constraints",
            lambda: _fetchall(
                conn,
                """
                select n.nspname, cls.relname, con.conname, con.contype,
                       pg_get_constraintdef(con.oid, true), con.convalidated
                  from pg_constraint con
                  join pg_namespace n on n.oid = con.connamespace
                  left join pg_class cls on cls.oid = con.conrelid
                 where n.nspname = 'app'
                 order by 1, 2, 3
                """,
            ),
        ),
        "triggers": _runtime_verify_step(
            progress,
            "schema_fingerprint.triggers",
            lambda: _fetchall(
                conn,
                """
                select n.nspname, cls.relname, tg.tgname, tg.tgfoid::regprocedure::text
                  from pg_trigger tg
                  join pg_class cls on cls.oid = tg.tgrelid
                  join pg_namespace n on n.oid = cls.relnamespace
                 where n.nspname = 'app'
                   and not tg.tgisinternal
                 order by 1, 2, 3
                """,
            ),
        ),
        "functions": _runtime_verify_step(
            progress,
            "schema_fingerprint.functions",
            lambda: _fetchall(
                conn,
                """
                select n.nspname, p.proname, pg_get_function_identity_arguments(p.oid),
                       pg_get_function_result(p.oid)
                  from pg_proc p
                  join pg_namespace n on n.oid = p.pronamespace
                 where n.nspname = 'app'
                 order by 1, 2, 3
                """,
            ),
        ),
        "views": _runtime_verify_step(
            progress,
            "schema_fingerprint.views",
            lambda: _schema_view_fingerprint_rows(conn, progress=progress),
        ),
    }
    return _runtime_verify_step(
        progress,
        "schema_fingerprint.hash",
        lambda: hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest(),
    )


def _safe_view_checkpoint_name(view_name: object) -> str:
    safe_name = re.sub(r"[^a-z0-9_]+", "_", str(view_name).lower()).strip("_")
    return safe_name or "unnamed_view"


def _schema_view_fingerprint_rows(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
) -> list[tuple]:
    view_identities = _runtime_verify_step(
        progress,
        "schema_fingerprint.views.list",
        lambda: _fetchall(
            conn,
            """
            select n.nspname as schemaname,
                   c.relname as viewname,
                   c.oid
              from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'app'
               and c.relkind = 'v'
             order by 1, 2
            """,
        ),
    )

    rows: list[tuple] = []
    for schemaname, viewname, view_oid in view_identities:
        safe_view_name = _safe_view_checkpoint_name(viewname)
        definition_rows = _runtime_verify_step(
            progress,
            f"schema_fingerprint.views.view.{safe_view_name}",
            lambda view_oid=view_oid: _fetchall(
                conn,
                "select pg_get_viewdef(%s::oid)",
                (view_oid,),
            ),
        )
        if not definition_rows:
            raise BaselineV2Error(
                "view definition lookup returned no rows for "
                f"{safe_view_name}"
            )
        rows.append((schemaname, viewname, definition_rows[0][0]))
    return rows


def _schema_counts(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
) -> dict[str, int]:
    return {
        "enums": int(
            _runtime_verify_step(
                progress,
                "schema_counts.enums",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_type t
                      join pg_namespace n on n.oid = t.typnamespace
                     where n.nspname = 'app'
                       and t.typtype = 'e'
                    """,
                ),
            )
            or 0
        ),
        "tables": int(
            _runtime_verify_step(
                progress,
                "schema_counts.tables",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_class c
                      join pg_namespace n on n.oid = c.relnamespace
                     where n.nspname = 'app'
                       and c.relkind = 'r'
                    """,
                ),
            )
            or 0
        ),
        "views": int(
            _runtime_verify_step(
                progress,
                "schema_counts.views",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_class c
                      join pg_namespace n on n.oid = c.relnamespace
                     where n.nspname = 'app'
                       and c.relkind = 'v'
                    """,
                ),
            )
            or 0
        ),
        "fks": int(
            _runtime_verify_step(
                progress,
                "schema_counts.fks",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_constraint con
                      join pg_namespace n on n.oid = con.connamespace
                     where n.nspname = 'app'
                       and con.contype = 'f'
                    """,
                ),
            )
            or 0
        ),
        "constraints": int(
            _runtime_verify_step(
                progress,
                "schema_counts.constraints",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_constraint con
                      join pg_namespace n on n.oid = con.connamespace
                     where n.nspname = 'app'
                    """,
                ),
            )
            or 0
        ),
        "triggers": int(
            _runtime_verify_step(
                progress,
                "schema_counts.triggers",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_trigger tg
                      join pg_class cls on cls.oid = tg.tgrelid
                      join pg_namespace n on n.oid = cls.relnamespace
                     where n.nspname = 'app'
                       and not tg.tgisinternal
                    """,
                ),
            )
            or 0
        ),
        "functions": int(
            _runtime_verify_step(
                progress,
                "schema_counts.functions",
                lambda: _scalar(
                    conn,
                    """
                    select count(*)
                      from pg_proc p
                      join pg_namespace n on n.oid = p.pronamespace
                     where n.nspname = 'app'
                    """,
                ),
            )
            or 0
        ),
    }


def _substrate_interfaces() -> dict[str, object]:
    payload = verify_v2_lock()
    interfaces = payload.get("substrate_interfaces")
    if not isinstance(interfaces, dict):
        raise BaselineV2Error("V2 lock substrate_interfaces is invalid")
    return interfaces


def _verify_substrate_interface(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
) -> dict[str, object]:
    failures: list[str] = []
    observed: dict[str, object] = {}

    for relation_index, (relation_name, interface) in enumerate(
        _substrate_interfaces().items(),
        start=1,
    ):
        if not isinstance(interface, dict):
            raise BaselineV2Error(f"substrate interface {relation_name} is invalid")
        if "." not in relation_name:
            raise BaselineV2Error(f"substrate interface {relation_name} is not schema-qualified")

        schema_name, table_name = relation_name.split(".", 1)
        required_columns = tuple(
            str(column) for column in interface.get("required_columns", ())
        )
        if not required_columns:
            raise BaselineV2Error(f"substrate interface {relation_name} has no required columns")

        table_exists = _runtime_verify_step(
            progress,
            f"substrate_interface.relation_{relation_index}.exists",
            lambda relation_name=relation_name: _scalar(
                conn,
                "select to_regclass(%s)::text",
                (relation_name,),
            ),
        )
        if not table_exists:
            failures.append(f"{relation_name} is missing")
            observed[relation_name] = {"present": False, "missing_columns": list(required_columns)}
            continue

        def _fetch_relation_columns() -> list[tuple]:
            return _fetchall(
                conn,
                """
                select column_name
                  from information_schema.columns
                 where table_schema = %s
                   and table_name = %s
                   and column_name = any(%s)
                 order by column_name
                """,
                (schema_name, table_name, list(required_columns)),
            )

        column_rows = _runtime_verify_step(
            progress,
            f"substrate_interface.relation_{relation_index}.columns",
            _fetch_relation_columns,
        )
        present_columns = {str(row[0]) for row in column_rows}
        missing_columns = [column for column in required_columns if column not in present_columns]
        if missing_columns:
            failures.append(f"{relation_name} missing columns: {missing_columns!r}")

        observed[relation_name] = {
            "present": True,
            "required_columns": list(required_columns),
            "missing_columns": missing_columns,
        }

    if failures:
        raise BaselineV2Error("Supabase substrate interface mismatch: " + "; ".join(failures))

    return observed


def _verify_v2_schema(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
    verification: dict[str, object] | None = None,
) -> dict[str, object]:
    failures: list[str] = []
    verification = _runtime_verify_step(
        progress,
        "schema.contract_load",
        _schema_verification if verification is None else lambda: verification,
    )
    expected_counts = {
        str(key): int(value)
        for key, value in dict(verification["expected_counts"]).items()
    }
    forbidden_legacy_columns = tuple(
        str(column) for column in verification.get("forbidden_legacy_columns", ())
    )
    expected_relations = dict(verification.get("expected_relations", {}))
    runtime_media_expectation = dict(expected_relations.get("app.runtime_media", {}))
    expected_runtime_media_relkind = str(runtime_media_expectation.get("relkind", "v"))
    required_triggers = tuple(
        dict(item) for item in verification.get("required_triggers", ())
    )
    forbidden_columns = tuple(
        dict(item) for item in verification.get("forbidden_columns", ())
    )
    expected_worker_functions = tuple(
        str(function)
        for function in verification.get("required_worker_functions", ())
    )
    expected_schema_hash = str(verification["expected_schema_hash"])
    substrate_interface = _runtime_verify_step(
        progress,
        "schema.substrate_interface",
        lambda: _verify_substrate_interface(conn, progress=progress),
    )

    counts = _runtime_verify_step(
        progress,
        "schema.counts",
        lambda: _schema_counts(conn, progress=progress),
    )
    if counts != expected_counts:
        failures.append(f"count mismatch: expected {expected_counts}, got {counts}")

    invalid_constraints = _runtime_verify_step(
        progress,
        "schema.invalid_constraints",
        lambda: _fetchall(
            conn,
            """
            select n.nspname, cls.relname, con.conname
             from pg_constraint con
              join pg_namespace n on n.oid = con.connamespace
              left join pg_class cls on cls.oid = con.conrelid
             where n.nspname = 'app'
               and con.convalidated = false
             order by 1, 2, 3
            """,
        ),
    )
    if invalid_constraints:
        failures.append(f"invalid constraints present: {invalid_constraints!r}")

    legacy_columns = _runtime_verify_step(
        progress,
        "schema.legacy_columns",
        lambda: _fetchall(
            conn,
            """
            select table_schema, table_name, column_name
              from information_schema.columns
              where table_schema = 'app'
                and column_name = any(%s)
              order by 1, 2, 3
            """,
            (list(forbidden_legacy_columns),),
        ),
    )
    if legacy_columns:
        failures.append(f"legacy columns present: {legacy_columns!r}")

    for forbidden_index, forbidden_column in enumerate(forbidden_columns, start=1):
        column_schema = str(forbidden_column.get("schema", ""))
        column_table = str(forbidden_column.get("table", ""))
        column_name = str(forbidden_column.get("column", ""))

        def _forbidden_column_count() -> object:
            return _scalar(
                conn,
                """
                select count(*)
                  from information_schema.columns
                 where table_schema = %s
                   and table_name = %s
                   and column_name = %s
                """,
                (column_schema, column_table, column_name),
            )

        column_count = _runtime_verify_step(
            progress,
            f"schema.forbidden_columns.{forbidden_index}",
            _forbidden_column_count,
        )
        if column_count:
            failures.append(f"{column_schema}.{column_table}.{column_name} is present")

    runtime_media_relkind = _runtime_verify_step(
        progress,
        "schema.runtime_media_relkind",
        lambda: _scalar(
            conn,
            """
            select c.relkind
              from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'app'
               and c.relname = 'runtime_media'
            """,
        ),
    )
    if runtime_media_relkind != expected_runtime_media_relkind:
        failures.append(
            f"runtime_media relkind is {runtime_media_relkind!r}, "
            f"expected {expected_runtime_media_relkind!r}"
        )

    for trigger_index, trigger in enumerate(required_triggers, start=1):
        trigger_schema = str(trigger.get("schema", ""))
        trigger_table = str(trigger.get("table", ""))
        trigger_name = str(trigger.get("trigger", ""))

        def _required_trigger_count() -> object:
            return _scalar(
                conn,
                """
                select count(*)
                  from pg_trigger tg
                  join pg_class cls on cls.oid = tg.tgrelid
                  join pg_namespace n on n.oid = cls.relnamespace
                 where n.nspname = %s
                   and cls.relname = %s
                   and tg.tgname = %s
                   and not tg.tgisinternal
                """,
                (trigger_schema, trigger_table, trigger_name),
            )

        trigger_count = _runtime_verify_step(
            progress,
            f"schema.required_triggers.{trigger_index}",
            _required_trigger_count,
        )
        if trigger_count != 1:
            failures.append(f"{trigger_schema}.{trigger_table}.{trigger_name} trigger is missing")

    observed_worker_functions = [
        str(row[0])
        for row in _runtime_verify_step(
            progress,
            "schema.worker_functions",
            lambda: _fetchall(
                conn,
                """
                select p.proname
                  from pg_proc p
                  join pg_namespace n on n.oid = p.pronamespace
                 where n.nspname = 'app'
                    and p.proname = any(%s)
                  order by 1
                """,
                (list(expected_worker_functions),),
            ),
        )
    ]
    if tuple(observed_worker_functions) != expected_worker_functions:
        failures.append(f"worker functions mismatch: {observed_worker_functions!r}")

    schema_hash = _runtime_verify_step(
        progress,
        "schema.fingerprint",
        lambda: _schema_fingerprint(conn, progress=progress),
    )
    if schema_hash != expected_schema_hash:
        failures.append(
            f"schema hash mismatch: expected {expected_schema_hash}, got {schema_hash}"
        )

    def _verify_schema_comparison() -> None:
        if failures:
            raise BaselineV2Error("Baseline V2 mismatch: " + "; ".join(failures))

    _runtime_verify_step(progress, "schema.compare", _verify_schema_comparison)

    return {
        "schema_hash": schema_hash,
        "counts": counts,
        "substrate_interface": substrate_interface,
        "runtime_media_relkind": runtime_media_relkind,
        "forbidden_columns": [item for item in forbidden_columns],
    }


def ensure_v2_baseline(database_url: str | None = None) -> dict[str, object]:
    mode = baseline_mode()
    if mode != DEFAULT_BASELINE_MODE:
        raise BaselineV2Error(
            f"unsupported {BASELINE_MODE_ENV}={mode!r}; only {DEFAULT_BASELINE_MODE} is allowed"
        )
    profile = baseline_profile()

    url = _database_url(database_url)
    if profile == LOCAL_DEV_PROFILE:
        _require_local_database(url)
    else:
        validate_runtime_database_url(url)

    with psycopg.connect(url, connect_timeout=5) as conn:
        app_schema_empty = _db_is_empty(conn)

    if app_schema_empty:
        with psycopg.connect(url, connect_timeout=5) as conn:
            _replay_v2(conn, profile=profile)
            state = "replayed"
            verification = _verify_v2_schema(conn)
    elif profile == LOCAL_DEV_PROFILE:
        from backend.bootstrap import baseline_v2_cutover

        cutover = baseline_v2_cutover.run_local_cutover(database_url=url)
        state = "verified" if cutover["action"] == "noop" else "cutover_applied"
        with psycopg.connect(url, connect_timeout=5) as conn:
            verification = _verify_v2_schema(conn)
    else:
        with psycopg.connect(url, connect_timeout=5) as conn:
            state = "verified"
            verification = _verify_v2_schema(conn)

    return {
        "mode": mode,
        "profile": profile,
        "state": state,
        **verification,
    }


def _parse_timeout_setting_ms(raw_value: str) -> int | None:
    raw = str(raw_value).strip().lower()
    match = _TIMEOUT_VALUE_RE.fullmatch(raw)
    if not match:
        return None
    magnitude = int(match.group("value"))
    unit = match.group("unit")
    return magnitude * _TIMEOUT_UNIT_TO_MS[unit]


def _runtime_timeout_expectations_ms(connect_options: str) -> dict[str, int]:
    expectations: dict[str, int] = {}
    tokens = shlex.split(connect_options) if connect_options else []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        assignment = ""
        if token == "-c" and index + 1 < len(tokens):
            assignment = tokens[index + 1]
            index += 1
        elif token.startswith("-c") and len(token) > 2:
            assignment = token[2:]

        if "=" in assignment:
            key, raw_value = assignment.split("=", 1)
            normalized_key = key.strip().lower()
            if normalized_key in RUNTIME_TIMEOUT_GUCS:
                parsed = _parse_timeout_setting_ms(raw_value)
                if parsed is None:
                    raise BaselineV2Error(
                        f"invalid timeout option for {normalized_key}: {raw_value!r}"
                    )
                expectations[normalized_key] = parsed
        index += 1
    return expectations


def _read_runtime_timeout_gucs(conn: psycopg.Connection) -> dict[str, str]:
    rows = _fetchall(
        conn,
        """
        select
            current_setting('statement_timeout'),
            current_setting('lock_timeout'),
            current_setting('idle_in_transaction_session_timeout')
        """,
    )
    if not rows:
        raise BaselineV2Error("failed to read effective runtime timeout GUCs")
    row = rows[0]
    return {
        "statement_timeout": str(row[0]),
        "lock_timeout": str(row[1]),
        "idle_in_transaction_session_timeout": str(row[2]),
    }


def _effective_timeout_gucs_ms(values: dict[str, str]) -> dict[str, int | None]:
    return {
        key: _parse_timeout_setting_ms(values[key])
        for key in RUNTIME_TIMEOUT_GUCS
    }


def _apply_runtime_session_timeout_fallback(
    conn: psycopg.Connection,
    expectations_ms: dict[str, int],
) -> None:
    for key, value in expectations_ms.items():
        conn.execute(f"set session {key} = '{value}ms'")


def _ensure_effective_runtime_timeout_gucs(
    conn: psycopg.Connection,
    *,
    expectations_ms: dict[str, int],
    progress: RuntimeVerifyProgress | None = None,
) -> dict[str, object]:
    if not expectations_ms:
        return {
            "checked": False,
            "startup_options_effective": None,
            "session_fallback_applied": False,
            "expected_ms": {},
            "before": {},
            "before_ms": {},
            "after": {},
            "after_ms": {},
        }

    before = _runtime_verify_step(
        progress,
        "runtime_timeout_gucs.read_before",
        lambda: _read_runtime_timeout_gucs(conn),
    )
    before_ms = _runtime_verify_step(
        progress,
        "runtime_timeout_gucs.parse_before",
        lambda: _effective_timeout_gucs_ms(before),
    )
    startup_effective = all(
        before_ms.get(key) == value for key, value in expectations_ms.items()
    )
    if startup_effective:
        return {
            "checked": True,
            "startup_options_effective": True,
            "session_fallback_applied": False,
            "expected_ms": dict(expectations_ms),
            "before": before,
            "before_ms": before_ms,
            "after": before,
            "after_ms": before_ms,
        }

    _runtime_verify_step(
        progress,
        "runtime_timeout_gucs.apply_session_fallback",
        lambda: _apply_runtime_session_timeout_fallback(conn, expectations_ms),
    )
    after = _runtime_verify_step(
        progress,
        "runtime_timeout_gucs.read_after",
        lambda: _read_runtime_timeout_gucs(conn),
    )
    after_ms = _runtime_verify_step(
        progress,
        "runtime_timeout_gucs.parse_after",
        lambda: _effective_timeout_gucs_ms(after),
    )
    fallback_effective = all(
        after_ms.get(key) == value for key, value in expectations_ms.items()
    )
    if not fallback_effective:
        raise BaselineV2Error(
            "runtime timeout GUC enforcement failed after session fallback: "
            f"expected_ms={expectations_ms}, observed={after}, observed_ms={after_ms}"
        )

    return {
        "checked": True,
        "startup_options_effective": False,
        "session_fallback_applied": True,
        "expected_ms": dict(expectations_ms),
        "before": before,
        "before_ms": before_ms,
        "after": after,
        "after_ms": after_ms,
    }


def _runtime_verify_connect_options(connect_options: str | None = None) -> str:
    custom_options = str(connect_options or "").strip()
    if "default_transaction_read_only" in custom_options.lower():
        raise BaselineV2Error(
            "Runtime verification must not set session-level "
            "default_transaction_read_only; use transaction-scoped readonly "
            "verification instead"
        )
    return custom_options


def _verify_v2_schema_in_readonly_transaction(
    conn: psycopg.Connection,
    *,
    progress: RuntimeVerifyProgress | None = None,
) -> dict[str, object]:
    _runtime_verify_step(
        progress,
        "readonly_transaction.begin",
        lambda: conn.execute("BEGIN READ ONLY"),
    )
    schema_verification_succeeded = False
    try:
        if _runtime_verify_step(progress, "schema.empty_check", lambda: _db_is_empty(conn)):
            _emit_runtime_verify_progress(
                progress,
                "runtime_verify.schema.empty_check.fail",
                0.0,
            )
            raise BaselineV2Error(
                "Baseline V2 runtime schema is empty; runtime startup will not replay"
            )
        if progress is None:
            verification = _verify_v2_schema(conn)
        else:
            verification = _verify_v2_schema(conn, progress=progress)
        if verification.get("schema_hash") == (
            "20e5b1997034f51339dbed98c7c173414e1fe88aefcbc61675e2e57ef0575ccc"
        ):
            raise BaselineV2Error("Private release ACL binding is unavailable in the public source profile")
        schema_verification_succeeded = True
        return verification
    finally:
        _rollback_readonly_transaction(
            conn,
            schema_verification_succeeded=schema_verification_succeeded,
            progress=progress,
        )


def verify_v2_runtime(
    database_url: str | None = None,
    *,
    connect_timeout: int = 5,
    connect_options: str | None = None,
    progress: RuntimeVerifyProgress | None = None,
) -> dict[str, object]:
    mode = _runtime_verify_step(progress, "mode_check", baseline_mode)
    if mode != DEFAULT_BASELINE_MODE:
        _emit_runtime_verify_progress(progress, "runtime_verify.mode_check.fail", 0.0)
        raise BaselineV2Error(
            f"unsupported {BASELINE_MODE_ENV}={mode!r}; only {DEFAULT_BASELINE_MODE} is allowed"
        )
    profile = _runtime_verify_step(progress, "profile_read", baseline_profile)

    _runtime_verify_step(progress, "lock_verify", verify_v2_lock)
    url = _runtime_verify_step(
        progress,
        "database_url.resolve",
        lambda: _database_url(database_url),
    )
    _runtime_verify_step(
        progress,
        "database_url.validate",
        lambda: validate_runtime_database_url(url),
    )
    connect_kwargs: dict[str, object] = {"connect_timeout": connect_timeout}
    runtime_options = _runtime_verify_step(
        progress,
        "connect_options.validate",
        lambda: _runtime_verify_connect_options(connect_options),
    )
    if runtime_options:
        connect_kwargs["options"] = runtime_options
    timeout_expectations_ms = _runtime_verify_step(
        progress,
        "timeout_expectations.parse",
        lambda: _runtime_timeout_expectations_ms(runtime_options),
    )
    with _runtime_verify_step(
        progress,
        "database.connect",
        lambda: psycopg.connect(url, **connect_kwargs),
    ) as conn:
        timeout_guc_proof = _runtime_verify_step(
            progress,
            "runtime_timeout_gucs.ensure",
            lambda: _ensure_effective_runtime_timeout_gucs(
                conn,
                expectations_ms=timeout_expectations_ms,
                progress=progress,
            ),
        )
        verification = _runtime_verify_step(
            progress,
            "schema.readonly_verify",
            lambda: _verify_v2_schema_in_readonly_transaction(conn, progress=progress),
        )

    return {
        "mode": mode,
        "profile": profile,
        "state": "verified",
        "timeout_guc_proof": timeout_guc_proof,
        **verification,
    }


def main() -> int:
    try:
        status = ensure_v2_baseline()
    except Exception as exc:
        print("BASELINE_V2_STATUS=FAIL")
        print(f"FAILURE={exc}")
        return 1

    print("BASELINE_V2_STATUS=PASS")
    print(f"BASELINE_MODE={status['mode']}")
    print(f"BASELINE_PROFILE={status['profile']}")
    print(f"BASELINE_STATE={status['state']}")
    print(f"SCHEMA_HASH={status['schema_hash']}")
    print(f"COUNTS={json.dumps(status['counts'], sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
