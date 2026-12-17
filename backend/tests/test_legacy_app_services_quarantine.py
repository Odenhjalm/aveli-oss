from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_legacy_app_services_table_is_not_runtime_dependency() -> None:
    active_paths = [
        path
        for base in ("backend/app", "frontend/lib")
        for path in (ROOT / base).rglob("*")
        if path.is_file()
        and "backend/app/services" not in path.as_posix()
        and path.suffix in {".py", ".dart"}
    ]

    forbidden = (
        "app.services",
        "app.service_status",
        "/landing/services",
        "recentServicesProvider",
        "LandingService",
    )

    violations: list[str] = []
    for path in active_paths:
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                violations.append(f"{path.relative_to(ROOT)} contains {token}")

    assert violations == []


def test_legacy_services_repository_and_public_route_are_removed() -> None:
    assert not (ROOT / "backend/app/repositories/services.py").exists()
    assert not (ROOT / "backend/app/routes/api_services.py").exists()
    assert "/landing/services" not in _read("backend/app/capability_route_registry.py")
    assert "/landing/services" not in _read(
        "backend/tests/test_route_inventory_entry_authority.py"
    )


def test_legacy_context7_application_routes_remain_unmounted() -> None:
    from app.main import app

    mounted_paths = {
        str(getattr(route, "path", ""))
        for route in app.routes
        if getattr(route, "path", None)
    }
    assert not {
        path
        for path in mounted_paths
        if path.startswith("/api/context7") or path.startswith("/api/ai")
    }

    main_source = _read("backend/app/main.py")
    assert "api_context7" not in main_source
    assert "context7_builder" not in main_source
