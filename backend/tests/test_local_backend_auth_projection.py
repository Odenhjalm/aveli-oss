from dataclasses import dataclass

import pytest

from app import models


@dataclass(frozen=True)
class _Session:
    user_id: str
    email: str


@pytest.mark.anyio("asyncio")
async def test_local_login_mirrors_supabase_user_into_local_auth_schema(monkeypatch):
    calls: list[tuple[str, str]] = []

    async def fake_login_password(email: str, password: str) -> _Session:
        assert email == "learner@example.com"
        assert password == "Secret123!"
        return _Session(
            user_id="11111111-1111-4111-8111-111111111111",
            email=email,
        )

    async def fake_upsert_local_auth_user_projection(*, user_id: str, email: str):
        calls.append((user_id, email))

    async def fake_ensure_authenticated_auth_subject(user_id: str, *, email: str):
        return {"user_id": user_id, "email": email}

    monkeypatch.setattr(models.supabase_auth, "login_password", fake_login_password)
    monkeypatch.setattr(
        models,
        "repo_upsert_local_auth_user_projection",
        fake_upsert_local_auth_user_projection,
    )
    monkeypatch.setattr(
        models.auth_subjects_repo,
        "ensure_authenticated_auth_subject",
        fake_ensure_authenticated_auth_subject,
    )
    monkeypatch.setattr(models, "_local_auth_user_projection_required", lambda: True)

    user_id = await models.authenticate_user("learner@example.com", "Secret123!")

    assert user_id == "11111111-1111-4111-8111-111111111111"
    assert calls == [
        ("11111111-1111-4111-8111-111111111111", "learner@example.com")
    ]
