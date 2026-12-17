"""Check that the client cannot silently start a server or bypass preflight."""

from pathlib import Path
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]


def test_ios_schemes_do_not_launch_backend_processes():
    schemes = list((ROOT / "frontend/ios").rglob("*.xcscheme"))
    assert schemes
    for scheme in schemes:
        config = ET.parse(scheme)
        assert not config.findall(".//PreActions//ExecutionAction")
        text = scheme.read_text()
        for forbidden in ("uvicorn", "poetry run", "launchctl", "xcode-prelaunch"):
            assert forbidden not in text


def test_explicit_server_start_requires_preflight():
    startup = (ROOT / "backend/bootstrap/run_server.py").read_text()
    assert startup.index("ensure_gate(") < startup.index("import uvicorn") < startup.index("uvicorn.run(")
    assert "backend_startup" in startup
    assert "reload=False" in startup
