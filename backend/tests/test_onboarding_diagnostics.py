"""FALSIFICATION TEST: onboarding observations are bounded, private and inert."""

import hashlib
import json
import logging
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.repositories import auth_subjects
from app.services import onboarding_diagnostics as diagnostics
from app.services.text_catalog_service import onboarding_recovery_texts
from tests.utils import auth_header, register_auth_user


def event(**extra):
    return {
        "attempt_id": str(uuid4()), "stage": "profile", "event": "viewed",
        "sequence": 1, "elapsed_ms": 0, **extra,
    }


@pytest.mark.parametrize("extra", [
    {"email": "private@example.test"}, {"bio": "private"},
    {"subject_id": str(uuid4())}, {"failure": "raw secret exception"},
    {"event": "onboarding_completed"}, {"sequence": 101},
    {"elapsed_ms": -1}, {"sequence": True},
])
def test_diagnostics_reject_contents_identity_and_unbounded_input(extra):
    with pytest.raises(ValidationError):
        diagnostics.OnboardingDiagnostic.model_validate(event(**extra))


def test_log_is_correlatable_without_form_or_direct_identity(caplog):
    subject_id = str(uuid4())
    with caplog.at_level(logging.INFO, logger=diagnostics.__name__):
        diagnostics.record(subject_id=subject_id,
                           event=diagnostics.OnboardingDiagnostic(**event()))
    [record] = [r for r in caplog.records if r.name == diagnostics.__name__]
    payload = json.loads(record.getMessage().split(" ", 1)[1])
    assert subject_id not in record.getMessage()
    assert payload["subject_ref"] == hashlib.sha256(
        ("onboarding-diagnostics-v1:" + subject_id).encode()
    ).hexdigest()
    assert payload["client_reported"] is True


def test_logging_failure_is_not_onboarding_failure(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("synthetic")
    monkeypatch.setattr(diagnostics.logger, "info", fail)
    diagnostics.record(subject_id=str(uuid4()),
                       event=diagnostics.OnboardingDiagnostic(**event()))


def test_per_subject_limit_expires(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(diagnostics.time, "monotonic", lambda: clock[0])
    subject_id = str(uuid4())
    assert all(diagnostics.allow(subject_id) for _ in range(60))
    assert diagnostics.allow(subject_id) is False
    clock[0] = 60.0
    assert diagnostics.allow(subject_id) is True


@pytest.mark.anyio
async def test_incomplete_account_can_report_without_completing_onboarding(async_client):
    path = "/auth/onboarding/diagnostics"
    assert (await async_client.post(path, json=event())).status_code in {401, 403}
    user = await register_auth_user(
        async_client, email=f"onb_{uuid4().hex}@example.test", password="Passw0rd!",
        display_name="Fixture",
    )
    headers = auth_header(user["access_token"])
    before = await auth_subjects.get_auth_subject(user["user_id"])
    response = await async_client.post(path, json=event(), headers=headers)
    assert response.status_code == 204, response.text
    assert await auth_subjects.get_auth_subject(user["user_id"]) == before
    rejected = await async_client.post(path, json=event(email="private"), headers=headers)
    assert rejected.status_code == 422
    entry = await async_client.get("/entry-state", headers=headers)
    assert entry.status_code == 200
    assert entry.json()["onboarding_ui"] == onboarding_recovery_texts()
