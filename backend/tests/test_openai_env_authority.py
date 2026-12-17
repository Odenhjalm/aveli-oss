from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.config import Settings


ROOT = Path(__file__).resolve().parents[2]
VERIFY_LOCAL_AUTHORITY = ROOT / "backend" / "scripts" / "verify_local_authority.py"
SECRET_SENTINEL = "sk-test-secret-should-not-print"


def _set_local_db_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_HOST", "127.0.0.1")
    monkeypatch.setenv("DATABASE_PORT", "5432")
    monkeypatch.setenv("DATABASE_NAME", "aveli_local")
    monkeypatch.setenv("DATABASE_USER", "postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "postgres")
    for key in ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO"):
        monkeypatch.delenv(key, raising=False)


def _clear_openai_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "OPENAI_API_KEY",
        "openai_api_key",
        "SPECIAL_OFFER_KEY_ART_PROVIDER",
        "SPECIAL_OFFER_KEY_ART_OPENAI_MODEL",
        "OPENAI_IMAGE_MODEL",
        "SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER",
        "SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_MODEL",
        "SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)


def _run_authority_verifier(env_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VERIFY_LOCAL_AUTHORITY), f"backend:{env_path}"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_settings_resolve_openai_key_from_canonical_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_PROVIDER", "openai")
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_OPENAI_MODEL", "gpt-image-2.5-sunburst")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-canonical")

    settings = Settings(_env_file=None)

    assert settings.openai_api_key == "sk-test-canonical"
    assert settings.special_offer_key_art_provider == "openai"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows folds openai_api_key into OPENAI_API_KEY; a distinct lowercase alias cannot exist there",
)
def test_settings_reject_lowercase_openai_alias_without_secret_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_PROVIDER", "openai")
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_OPENAI_MODEL", "gpt-image-2.5-sunburst")
    monkeypatch.setenv("openai_api_key", SECRET_SENTINEL)

    with pytest.raises(ValueError) as exc_info:
        Settings(_env_file=None)

    message = str(exc_info.value)
    assert "OPENAI_API_KEY" in message
    assert "openai_api_key" in message
    assert SECRET_SENTINEL not in message


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows folds openai_api_key into OPENAI_API_KEY; a distinct lowercase alias cannot exist there",
)
def test_settings_reject_lowercase_openai_alias_even_with_canonical_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_PROVIDER", "openai")
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_OPENAI_MODEL", "gpt-image-2.5-sunburst")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-canonical")
    monkeypatch.setenv("openai_api_key", SECRET_SENTINEL)

    with pytest.raises(ValueError) as exc_info:
        Settings(_env_file=None)

    message = str(exc_info.value)
    assert "OPENAI_API_KEY" in message
    assert "openai_api_key" in message
    assert SECRET_SENTINEL not in message


def test_settings_openai_provider_requires_canonical_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_PROVIDER", "openai")
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_OPENAI_MODEL", "gpt-image-2.5-sunburst")

    with pytest.raises(ValueError, match="requires OPENAI_API_KEY"):
        Settings(_env_file=None)


def test_settings_allow_missing_key_when_provider_is_not_openai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_KEY_ART_PROVIDER", "fake")

    settings = Settings(_env_file=None)

    assert settings.openai_api_key is None
    assert settings.special_offer_key_art_provider == "fake"
    assert settings.special_offer_package_description_provider == "fake"


def test_settings_package_description_provider_defaults_fake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.special_offer_package_description_provider == "fake"
    assert settings.special_offer_package_description_openai_model == "gpt-6-astra"
    assert settings.special_offer_package_description_openai_timeout_seconds == 60.0


def test_settings_package_description_provider_rejects_invalid_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER", "deterministic")

    with pytest.raises(
        ValueError,
        match="SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER must be one of",
    ):
        Settings(_env_file=None)


def test_settings_package_description_openai_provider_requires_canonical_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER", "openai")

    with pytest.raises(ValueError) as exc_info:
        Settings(_env_file=None)

    message = str(exc_info.value)
    assert "SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER=openai" in message
    assert "OPENAI_API_KEY" in message


def test_settings_package_description_openai_config_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_local_db_env(monkeypatch)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER", "openai")
    monkeypatch.setenv("SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_MODEL", "gpt-5.4")
    monkeypatch.setenv("SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_TIMEOUT_SECONDS", "31")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-canonical")

    settings = Settings(_env_file=None)

    assert settings.openai_api_key == "sk-test-canonical"
    assert settings.special_offer_package_description_provider == "openai"
    assert settings.special_offer_package_description_openai_model == "gpt-5.4"
    assert settings.special_offer_package_description_openai_timeout_seconds == 31


def test_local_authority_verifier_accepts_canonical_openai_key(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "backend.env"
    env_path.write_text(
        "\n".join(
            [
                "APP_ENV=local",
                "MCP_MODE=local",
                "DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/aveli_local",
                "SPECIAL_OFFER_KEY_ART_PROVIDER=openai",
                "OPENAI_API_KEY=sk-test-canonical",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = _run_authority_verifier(env_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: local authority verification passed" in result.stdout
    assert "sk-test-canonical" not in result.stdout
    assert "sk-test-canonical" not in result.stderr


def test_local_authority_verifier_rejects_lowercase_alias_without_secret_leak(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "backend.env"
    env_path.write_text(
        "\n".join(
            [
                "APP_ENV=local",
                "MCP_MODE=local",
                "DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/aveli_local",
                "SPECIAL_OFFER_KEY_ART_PROVIDER=openai",
                f"openai_api_key={SECRET_SENTINEL}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = _run_authority_verifier(env_path)

    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert "openai_api_key" in output
    assert "OPENAI_API_KEY" in output
    assert SECRET_SENTINEL not in output


def test_local_authority_verifier_rejects_openai_provider_without_key(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "backend.env"
    env_path.write_text(
        "\n".join(
            [
                "APP_ENV=local",
                "MCP_MODE=local",
                "DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/aveli_local",
                "SPECIAL_OFFER_KEY_ART_PROVIDER=openai",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = _run_authority_verifier(env_path)

    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert "SPECIAL_OFFER_KEY_ART_PROVIDER=openai requires OPENAI_API_KEY" in output
