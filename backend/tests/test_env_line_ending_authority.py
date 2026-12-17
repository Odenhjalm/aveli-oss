"""Validate local settings without running a shell or accessing operator data."""

from pathlib import Path
import pytest

from backend.bootstrap.load_env import LOCAL_BACKEND_ENV_FILE, parse_env_file

ROOT = Path(__file__).resolve().parents[2]


def test_local_source_is_explicit_and_untracked():
    assert LOCAL_BACKEND_ENV_FILE == ROOT / "backend/.env.local"
    assert ".env.*" in (ROOT / ".gitignore").read_text().splitlines()


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_standard_line_endings_preserve_literal_values(tmp_path, newline):
    fixture = tmp_path / "input"
    marker = tmp_path / "must-not-exist"
    value = f"$(touch {marker})"
    fixture.write_bytes(newline.join([b"APP_ENV=local", f"VALUE={value}".encode(), b""]))
    assert parse_env_file(fixture) == {"APP_ENV": "local", "VALUE": value}
    assert not marker.exists()


@pytest.mark.parametrize("invalid", [b"KEY=0\rKEY=1", b"BAD-KEY=1", b"1KEY=1", b"=empty", b"KEY", b"KEY=0\x00"])
def test_reject_ambiguous_or_malformed_settings(tmp_path, invalid):
    fixture = tmp_path / "input"
    fixture.write_bytes(invalid)
    with pytest.raises(ValueError):
        parse_env_file(fixture)
