from __future__ import annotations

import importlib
from pathlib import Path
import re
import subprocess

import pytest

from backend.bootstrap.load_env import parse_env_file


load_env_module = importlib.import_module("backend.bootstrap.load_env")


def _prepare_process_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Path:
    for key in (
        "AVELI_ENV_LOADED",
        load_env_module.ENV_SOURCE_AUTHORITY_KEY,
        "APP_ENV",
        "MCP_MODE",
        "DATABASE_URL",
        *load_env_module.CLOUD_RUNTIME_ENV_KEYS,
    ):
        monkeypatch.delenv(key, raising=False)

    local_env = tmp_path / "backend" / ".env.local"
    monkeypatch.setattr(load_env_module, "LOCAL_BACKEND_ENV_FILE", local_env)
    return local_env


def _write_local_env(local_env: Path, *, include_database: bool = True) -> None:
    lines = ["APP_ENV=local", "MCP_MODE=local"]
    if include_database:
        lines.append("DATABASE_URL=local-database-reference")
    local_env.parent.mkdir(parents=True, exist_ok=True)
    local_env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_parse_env_file_accepts_utf8_bom(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_bytes(b"\xef\xbb\xbfAPP_ENV=production\nDATABASE_URL=postgresql://example\n")

    parsed = parse_env_file(env_path)

    assert parsed["APP_ENV"] == "production"
    assert parsed["DATABASE_URL"] == "postgresql://example"


def test_load_env_local_requires_env_local(monkeypatch, tmp_path):
    _prepare_process_environment(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="Local backend environment is missing"):
        load_env_module.load_env()


def test_load_env_local_requires_database_url(monkeypatch, tmp_path):
    local_env = _prepare_process_environment(monkeypatch, tmp_path)
    _write_local_env(local_env, include_database=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL is missing in environment"):
        load_env_module.load_env()


def test_load_env_local_accepts_caller_supplied_database_url(monkeypatch, tmp_path):
    local_env = _prepare_process_environment(monkeypatch, tmp_path)
    _write_local_env(local_env)
    caller_supplied_database = "caller-supplied-database-reference"
    monkeypatch.setenv("DATABASE_URL", caller_supplied_database)

    load_env_module.load_env()

    assert load_env_module.os.environ["DATABASE_URL"] == caller_supplied_database


def test_process_authority_never_stats_or_reads_local_env(monkeypatch, tmp_path):
    local_env = _prepare_process_environment(monkeypatch, tmp_path)
    monkeypatch.setenv(load_env_module.ENV_SOURCE_AUTHORITY_KEY, "process")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("DATABASE_URL", "caller-supplied-database-reference")

    def fail_access(*_args, **_kwargs):
        raise AssertionError(f"env file access attempted: {local_env}")

    monkeypatch.setattr(Path, "is_file", fail_access)
    monkeypatch.setattr(Path, "read_text", fail_access)

    load_env_module.load_env()

    assert load_env_module.os.environ["DATABASE_URL"] == (
        "caller-supplied-database-reference"
    )


@pytest.mark.parametrize("missing_key", ("APP_ENV", "DATABASE_URL"))
def test_load_env_acceptance_runtime_requires_configuration(
    monkeypatch,
    tmp_path,
    missing_key,
):
    _prepare_process_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("FLY_APP_NAME", "ae-aveli-acceptance-v1")
    monkeypatch.setenv("APP_ENV", "acceptance")
    monkeypatch.setenv("DATABASE_URL", "caller-supplied-database-reference")
    monkeypatch.delenv(missing_key)

    with pytest.raises(RuntimeError, match=rf"{missing_key} is missing in runtime environment"):
        load_env_module.load_env()


def test_load_env_production_accepts_caller_supplied_configuration(
    monkeypatch,
    tmp_path,
):
    _prepare_process_environment(monkeypatch, tmp_path)
    caller_supplied_database = "caller-supplied-database-reference"
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", caller_supplied_database)

    load_env_module.load_env()

    assert load_env_module.os.environ["DATABASE_URL"] == caller_supplied_database


def test_backend_artifact_context_has_no_credential_bearing_database_url():
    repository_root = load_env_module.Path(__file__).resolve().parents[2]
    artifact_context_roots = (
        "backend/Dockerfile",
        "backend/pyproject.toml",
        "backend/poetry.lock",
        "backend/app",
        "backend/bootstrap",
        "backend/context7/__init__.py",
        "backend/context7/runtime",
        "backend/scripts/__init__.py",
        "backend/scripts/bootstrap_gate.py",
        "backend/assets",
        "backend/supabase/baseline_v2_slots.lock.json",
        "backend/supabase/baseline_v2_slots",
        "ops/sql",
    )
    credential_bearing_database_url = re.compile(
        rb"(?i)(?:postgres(?:ql)?|mysql|mariadb)://[^\s\"'/:]+:[^@\s\"']+@"
    )

    tracked_context = subprocess.run(
        ("git", "ls-files", "-z", "--", *artifact_context_roots),
        cwd=repository_root,
        check=True,
        capture_output=True,
    ).stdout.split(b"\0")

    for relative_path_bytes in tracked_context:
        if not relative_path_bytes:
            continue
        relative_path = relative_path_bytes.decode("utf-8")
        context_file = repository_root / relative_path
        assert credential_bearing_database_url.search(context_file.read_bytes()) is None, (
            f"credential-bearing database URL found in artifact context: {relative_path}"
        )
