import os
from pathlib import Path
import subprocess

from tests._bash import BASH

from app import config as app_config
from app import main as app_main


REPO_ROOT = Path(__file__).resolve().parents[2]
UNSET_KEYS_FILE = Path(__file__).with_name("test_process_unset_keys.txt")
PYTEST_ENTRY = REPO_ROOT / "backend" / "tests" / "run_isolated.sh"


def _unset_keys() -> tuple[str, ...]:
    return tuple(UNSET_KEYS_FILE.read_text(encoding="utf-8").splitlines())


def test_backend_test_process_key_list_is_strict_and_unique() -> None:
    keys = _unset_keys()

    assert keys
    assert len(keys) == len(set(keys))
    assert all(
        key[0].isalpha() and key == key.upper() and key.replace("_", "").isalnum()
        for key in keys
    )


def test_backend_test_process_profile_is_active_before_application_imports() -> None:
    assert app_config.backend_test_process_active() is True
    assert all(key not in os.environ for key in _unset_keys())
    assert os.environ["APP_ENV"] == "local"
    assert os.environ["MCP_MODE"] == "local"


def test_backend_pytest_entry_sanitizes_before_python_start(tmp_path: Path) -> None:
    probe = tmp_path / "backend" / ".venv" / "bin" / "python"
    probe.parent.mkdir(parents=True)
    entry = tmp_path / "backend" / "tests" / "run_isolated.sh"
    entry.parent.mkdir()
    entry.write_bytes(PYTEST_ENTRY.read_bytes())
    key_checks = "\n".join(
        f'if printenv "{key}" >/dev/null 2>&1; then exit 14; fi'
        for key in _unset_keys()
    )
    probe.write_text(
        "\n".join(
            (
                "#!/usr/bin/env bash",
                "set -euo pipefail",
                '[[ "${AVELI_BACKEND_TEST_PROCESS:-}" == "1" ]] || exit 10',
                '[[ "${APP_ENV:-}" == "local" ]] || exit 11',
                '[[ -z "${MCP_MODE:-}" ]] || exit 12',
                '[[ "${AVELI_ENV_SOURCE_AUTHORITY:-}" == "process" ]] || exit 17',
                '[[ "${AVELI_SETTINGS_ENV_FILE_PROFILE:-}" == "disabled" ]] || exit 18',
                '[[ -z "${AVELI_REQUIRES_CAPABILITIES:-}" ]] || exit 19',
                key_checks,
                '[[ "${1:-}" == "-m" ]] || exit 15',
                '[[ "${2:-}" == "pytest" ]] || exit 16',
            )
        )
        + "\n",
        encoding="utf-8",
    )
    probe.chmod(0o755)

    inherited = os.environ.copy()
    inherited.pop("AVELI_BACKEND_TEST_PROCESS", None)
    inherited.update(dict.fromkeys(_unset_keys(), "inherited-test-value"))
    inherited["AVELI_BACKEND_PYTHON"] = "unused-inherited-interpreter"

    completed = subprocess.run(
        [BASH, str(entry), "backend/tests"],
        cwd=REPO_ROOT,
        env=inherited,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0


def test_sentry_is_refused_before_settings_or_sdk_access(monkeypatch) -> None:
    class SettingsProbe:
        @property
        def sentry_dsn(self) -> str:
            raise AssertionError(
                "Sentry DSN must not be read in a backend test process"
            )

    def fail_init(*args, **kwargs) -> None:
        raise AssertionError("Sentry SDK must not initialize in a backend test process")

    monkeypatch.setattr(app_main, "settings", SettingsProbe())
    monkeypatch.setattr(app_main.sentry_sdk, "init", fail_init)

    app_main.setup_sentry()
