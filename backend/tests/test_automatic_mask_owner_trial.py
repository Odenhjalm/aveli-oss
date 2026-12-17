
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth, models
from app.routes import classrooms
from app.services import automatic_mask_owner_trial_service as trial

OWNER = "10000000-0000-4000-8000-000000000001"
OTHER = "10000000-0000-4000-8000-000000000002"
CLASSROOM = "000000-0000-4000-8000-000000000001"
PATH = f"/studio/classrooms/{CLASSROOM}/video-effects/owner-trial"


@pytest.fixture
def rig(monkeypatch):
    config = SimpleNamespace(
        automatic_mask_owner_trial_enabled=True,
        automatic_mask_owner_trial_subject_id=OWNER,
        automatic_mask_owner_trial_version=trial.CANDIDATE_VERSION,
    )
    authority = SimpleNamespace(
        allowed=True,
        role="teacher",
        authority_source="teacher_rights_course_family_ownership",
    )
    calls = []

    async def read(classroom_id, **kwargs):
        calls.append((classroom_id, kwargs))
        return SimpleNamespace(access=authority)

    async def entry():
        return {"id": OWNER}

    async def teacher(subject):
        return True

    monkeypatch.setattr(trial, "settings", config)
    monkeypatch.setattr(trial.time, "time", lambda: 1000)
    monkeypatch.setattr(trial.classroom_projection_service, "read_classroom_access", read)
    monkeypatch.setattr(models, "is_teacher_user", teacher)
    app = FastAPI()
    app.include_router(classrooms.studio_router)
    app.dependency_overrides[auth.require_app_entry] = entry
    return SimpleNamespace(app=app, config=config, authority=authority, calls=calls)


def test_owner_and_actual_teacher_authority_receive_bounded_projection(rig):
    with TestClient(rig.app) as client:
        response = client.get(PATH + "?subject_id=other&candidate_version=arbitrary")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["state"] == "available"
    assert body["candidate_version"] == trial.CANDIDATE_VERSION
    assert body["expires_at_ms"] == 1_300_000
    assert body["texts"]["start"] == "Prova automatisk föremålsmask"
    assert OWNER not in response.text
    assert CLASSROOM not in response.text
    assert len(rig.calls) == 1
    assert rig.calls[0][0] == CLASSROOM
    assert rig.calls[0][1]["user_id"] == OWNER


@pytest.mark.parametrize(
    "field,value",
    [
        ("automatic_mask_owner_trial_enabled", False),
        ("automatic_mask_owner_trial_subject_id", ""),
        ("automatic_mask_owner_trial_subject_id", "not-a-subject"),
        ("automatic_mask_owner_trial_subject_id", OTHER),
        ("automatic_mask_owner_trial_version", ""),
        ("automatic_mask_owner_trial_version", "unknown"),
    ],
)
def test_configuration_never_infers_a_cohort(rig, field, value):
    setattr(rig.config, field, value)
    with TestClient(rig.app) as client:
        body = client.get(PATH).json()
    assert body["state"] == "unavailable"
    assert body["candidate_version"] is None
    assert body["expires_at_ms"] is None
    assert not rig.calls


@pytest.mark.parametrize(
    "field,value",
    [("allowed", False), ("role", "learner"), ("authority_source", "admin")],
)
def test_teacher_role_alone_does_not_grant_this_classroom(rig, field, value):
    setattr(rig.authority, field, value)
    with TestClient(rig.app) as client:
        body = client.get(PATH).json()
    assert body["state"] == "unavailable"
    assert body["candidate_version"] is None


def test_missing_classroom_fails_closed(rig, monkeypatch):
    async def missing(*args, **kwargs):
        return None
    monkeypatch.setattr(trial.classroom_projection_service, "read_classroom_access", missing)
    with TestClient(rig.app) as client:
        assert client.get(PATH).json()["state"] == "unavailable"


def test_non_teacher_cannot_request_owner_trial(rig, monkeypatch):
    async def denied(subject):
        return False
    monkeypatch.setattr(models, "is_teacher_user", denied)
    with TestClient(rig.app) as client:
        assert client.get(PATH).status_code == 403
    assert not rig.calls


def test_anonymous_cannot_request_owner_trial():
    app = FastAPI()
    app.include_router(classrooms.studio_router)
    with TestClient(app) as client:
        assert client.get(PATH).status_code in {401, 403}


def test_settings_defaults_cannot_activate_trial():
    from app.config import Settings
    for field, expected in (
        ("automatic_mask_owner_trial_enabled", False),
        ("automatic_mask_owner_trial_subject_id", ""),
        ("automatic_mask_owner_trial_version", ""),
    ):
        assert Settings.model_fields[field].default == expected
