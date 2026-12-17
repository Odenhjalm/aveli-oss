
from __future__ import annotations

import hashlib
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth, models
from app.routes import teacher_presence_assets
from app.services import live_background_runtime_service, text_catalog_service


PREFIX = "/api/teacher-presence/assets/effects"
SUBJECT = "10000000-0000-4000-8000-000000000001"


def _app(monkeypatch) -> FastAPI:
    app = FastAPI()
    app.include_router(teacher_presence_assets.router)

    async def entry():
        return {"id": SUBJECT}

    async def is_teacher(subject):
        assert subject == SUBJECT
        return True

    app.dependency_overrides[auth.require_app_entry] = entry
    monkeypatch.setattr(models, "is_teacher_user", is_teacher)
    return app


def test_teacher_warning_is_hash_bound_and_original_wire_is_unchanged(monkeypatch):
    app = _app(monkeypatch)
    with TestClient(app) as client:
        warning = client.get(f"{PREFIX}/fallback-warning/surface?locale=en-US&teacher_id=other")
        original = client.get(f"{PREFIX}/surface")
    assert warning.status_code == 200
    assert warning.headers["cache-control"] == "no-store"
    body = warning.json()
    assert set(body) == {"surface_id", "bundle_id", "text_bundles"}
    assert body["surface_id"] == body["bundle_id"] == (
        "media_system.live_background.fallback_warning.v1"
    )
    bundle, = body["text_bundles"]
    assert bundle["texts"] == {
        "media_system.live_background.fallback_warning.raw_camera_room_visible": (
            "Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. "
            "Ditt rum kan nu synas för deltagarna."
        )
    }
    digest = bundle.pop("hash")
    encoded = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    assert digest == "sha256:" + hashlib.sha256(encoded).hexdigest()
    assert hashlib.sha256(original.content).hexdigest() == (
        "5c0a24817235a2823dd72597a79ccd898ba05b3f64ba632c86611988eb4a0de5"
    )
    assert SUBJECT not in warning.text


def test_missing_warning_copy_fails_only_new_surface(monkeypatch):
    monkeypatch.delitem(
        text_catalog_service.LIVE_BACKGROUND_FALLBACK_WARNING_TEXTS,
        "media_system.live_background.fallback_warning.raw_camera_room_visible",
    )
    try:
        live_background_runtime_service.read_fallback_warning_surface()
        assert False, "missing warning text must fail closed"
    except text_catalog_service.TextCatalogError:
        pass
    assert live_background_runtime_service.read_surface().text_bundles[0].hash == (
        "sha256:abfa59ab0143cd13ce4e08106c6381b284456334db570503b9d61d7914b48c93"
    )


def test_anonymous_cannot_read_warning_surface():
    app = FastAPI()
    app.include_router(teacher_presence_assets.router)
    with TestClient(app) as client:
        response = client.get(f"{PREFIX}/fallback-warning/surface")
    assert response.status_code in {401, 403}
