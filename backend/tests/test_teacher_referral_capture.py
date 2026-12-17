"""Studio referral rendering at the existing SDK boundary, without SQL or I/O."""

from datetime import datetime, timezone
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from app import auth, models
from app.routes import studio
from app.services import email_service, referral_service


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["sent", "suppressed", "not_teacher", "sdk_error"])
async def test_studio_referral_delivery(monkeypatch, caplog, case):
    caplog.set_level("INFO", logger=email_service.__name__)
    teacher_id = str(UUID(int=1))
    recipient = "recipient@example.test"
    origin = "https://studio.example.test"
    code = "ABCDEFGH23"
    events = []
    mismatches = []

    async def current():
        return {"id": teacher_id}

    async def is_teacher(user_id):
        events.append("role")
        return user_id == teacher_id and case != "not_teacher"

    async def create(**fields):
        events.append("created")
        return {
            **fields,
            "id": UUID(int=2),
            "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            "active": True,
        }

    async def is_suppressed(address, *, conn):
        events.append("checked" if address == recipient else "wrong_destination")
        return case == "suppressed"

    def capture(payload, *, options):
        events.append("sdk")
        # Keep only safe check names. The rendered bodies and headers carry proofs.
        signup = f"{origin}/create-profile?referral_code={code}"
        unsubscribe = email_service.email_opt_out.unsubscribe_url(recipient)
        checks = {
            "recipient": payload["to"] == [recipient],
            "sender": payload["from"] == email_service.settings.email_from,
            "subject": payload["subject"] == "Din Aveli-inbjudan",
            "text_link": signup in payload["text"],
            "html_link": f'href="{signup}"' in payload["html"],
            "one_click": payload["headers"]["List-Unsubscribe"] == f"<{unsubscribe}>",
            "one_click_post": (
                payload["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
            ),
        }
        for field in ("text", "html"):
            body = payload[field]
            checks[f"{field}_copy"] = "fortsätt registreringen" in body and "2 månader" in body
            checks[f"{field}_code"] = f"Använd koden efter inloggning: {code}" in body
            checks[f"{field}_footer"] = unsubscribe in body
        mismatches.extend(name for name, valid in checks.items() if not valid)
        if case == "sdk_error":
            raise RuntimeError("synthetic transport failure")
        return {"id": "synthetic-receipt"}

    app = FastAPI()
    app.include_router(studio.router)
    app.dependency_overrides[auth.require_app_entry] = current
    monkeypatch.setattr(models, "is_teacher_user", is_teacher)
    monkeypatch.setattr(referral_service, "generate_referral_code", lambda: code)
    monkeypatch.setattr(referral_service.referrals_repo, "create_referral_code", create)
    monkeypatch.setattr(email_service.settings, "frontend_base_url", origin)
    monkeypatch.setattr(email_service.settings, "resend_api_key", "synthetic")
    monkeypatch.setattr(email_service.settings, "email_from", "service@example.test")
    monkeypatch.setattr(email_service.resend, "api_key", None)
    monkeypatch.setattr(email_service.email_opt_out, "is_suppressed", is_suppressed)
    monkeypatch.setattr(email_service.resend.Emails, "send", capture)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
        response = await client.post(
            "/studio/referrals/create", json={"email": recipient, "free_months": 2},
        )

    leaked = any(value in caplog.text for value in (code, recipient, "email-unsubscribe?t="))
    assert not leaked
    if case == "not_teacher":
        assert response.status_code == 403
        assert events == ["role"]
        return
    expected = ["role", "created", "checked"]
    if case != "suppressed":
        expected.append("sdk")
    assert events == expected
    assert mismatches == []
    if case == "sdk_error":
        assert response.status_code == 502
        return
    assert response.status_code == 201
    result = response.json()
    assert result["email_delivery"] == case
    referral = result["referral"]
    binding_preserved = (
        referral["code"] == code
        and referral["teacher_id"] == teacher_id
        and referral["email"] == recipient
        and referral["free_months"] == 2
        and referral["active"]
        and referral["redeemed_at"] is None
    )
    assert binding_preserved
