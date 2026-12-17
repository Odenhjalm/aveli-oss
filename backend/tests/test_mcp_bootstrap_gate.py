from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
GATE_SOURCE = ROOT / "backend" / "bootstrap" / "check_mcp.ps1"


def _powershell_executable() -> str:
    executable = shutil.which("pwsh") or shutil.which("powershell.exe")
    if executable is None:
        pytest.skip("PowerShell is not available")
    return executable


def _run_gate(
    tmp_path: Path,
    *,
    capability: str,
    servers: dict[str, object],
    process_bindings: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    fixture_root = tmp_path / "fixture"
    (fixture_root / "ops").mkdir(parents=True)
    (fixture_root / ".vscode").mkdir()
    shutil.copy2(GATE_SOURCE, fixture_root / "ops" / GATE_SOURCE.name)
    (fixture_root / ".vscode" / "mcp.json").write_text(
        json.dumps({"servers": servers}),
        encoding="utf-8",
    )
    executable = _powershell_executable()
    command = [executable, "-NoProfile"]
    if Path(executable).name.lower() == "powershell.exe":
        command += ["-ExecutionPolicy", "Bypass"]
    command += [
        "-File",
        str(fixture_root / "ops" / GATE_SOURCE.name),
        "-RequiredCapability",
        capability,
    ]
    return subprocess.run(
        command,
        cwd=fixture_root,
        env={**os.environ, **(process_bindings or {})},
        capture_output=True,
        text=True,
        check=False,
    )


def test_gate_source_is_capability_scoped_and_env_file_free() -> None:
    source = GATE_SOURCE.read_text(encoding="utf-8")

    assert "RequiredCapability" in source
    assert "Read-EnvFile" not in source
    assert 'Join-Path $RootDir ".env"' not in source
    assert "Invoke-WebRequest" not in source


def test_exact_required_mcp_server_passes_without_unrelated_servers(
    tmp_path: Path,
) -> None:
    result = _run_gate(
        tmp_path,
        capability="mcp:aveli-logs",
        servers={
            "aveli-logs": {
                "type": "http",
                "url": "http://127.0.0.1:8080/mcp/logs",
            }
        },
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "MCP_BOOTSTRAP_GATE_OK"


def test_missing_exact_required_mcp_server_fails_closed(tmp_path: Path) -> None:
    result = _run_gate(
        tmp_path,
        capability="mcp:aveli-logs",
        servers={"other": None},
    )

    assert result.returncode == 1
    assert result.stderr.strip() == "missing required MCP server binding: aveli-logs"


def test_unrelated_invalid_mcp_server_does_not_affect_declared_server(
    tmp_path: Path,
) -> None:
    result = _run_gate(
        tmp_path,
        capability="mcp:aveli-logs",
        servers={
            "aveli-logs": {
                "type": "http",
                "url": "http://127.0.0.1:8080/mcp/logs",
            },
            "unrelated": None,
        },
    )

    assert result.returncode == 0


def test_required_placeholder_binding_comes_only_from_process(
    tmp_path: Path,
) -> None:
    result = _run_gate(
        tmp_path,
        capability="mcp:context7",
        servers={
            "context7": {
                "type": "http",
                "url": "https://context7.example/mcp",
                "headers": {"Authorization": "Bearer ${CONTEXT7_TOKEN}"},
            }
        },
        process_bindings={"CONTEXT7_TOKEN": ""},
    )

    assert result.returncode == 1
    assert result.stderr.strip() == (
        "missing required MCP process binding: CONTEXT7_TOKEN"
    )


def test_non_mcp_capability_is_rejected(tmp_path: Path) -> None:
    result = _run_gate(
        tmp_path,
        capability="external:supabase",
        servers={},
    )

    assert result.returncode == 1
    assert result.stderr.strip() == "invalid MCP capability declaration"
