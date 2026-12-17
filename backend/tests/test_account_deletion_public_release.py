from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.config import settings
from app.schemas.account_deletion import AccountDeletionSelfServiceExecuteRequest
from app.services import account_deletion_service as service
from backend.tests.test_self_service_account_deletion import _base_dry_run

pytestmark = pytest.mark.anyio("asyncio")


def public_release(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(settings, "account_deletion_production_authority", "ratified")
    monkeypatch.setattr(
        settings, "account_deletion_self_service_executor_enabled", True
    )
    monkeypatch.setattr(settings, "account_deletion_self_service_execute_enabled", True)
    monkeypatch.setattr(settings, "account_deletion_self_service_internal_only", False)
    monkeypatch.setattr(
        settings, "account_deletion_self_service_pilot_subject_allowlist", ""
    )


@pytest.mark.parametrize(
    "missing", ["none", "master", "public", "authority", "production"]
)
def test_public_release_requires_all_gates(monkeypatch, missing):
    public_release(monkeypatch)
    if missing == "master":
        monkeypatch.setattr(
            settings, "account_deletion_self_service_executor_enabled", False
        )
    elif missing == "public":
        monkeypatch.setattr(
            settings, "account_deletion_self_service_execute_enabled", False
        )
    elif missing == "authority":
        monkeypatch.setattr(settings, "account_deletion_production_authority", "")
    elif missing == "production":
        monkeypatch.setenv("APP_ENV", "local")
    assert bool(service._self_service_execution_blockers(str(uuid4()))) == (
        missing != "none"
    )


@pytest.mark.parametrize(
    "scenario",
    ["missing", "wrong", "other_subject", "provider_down", "correct", "stale"],
)
async def test_public_password_check_precedes_all_mutations(monkeypatch, scenario):
    public_release(monkeypatch)
    uid = str(uuid4())
    dry_run = _base_dry_run(uid)
    mutations = []
    password_calls = []

    async def preflight(**kwargs):
        return dry_run

    async def login(user_id, email, password):
        assert user_id == uid
        password_calls.append((email, password))
        if scenario == "wrong":
            raise service.supabase_auth.SupabaseAuthInvalidCredentialsError("invalid")
        if scenario == "provider_down":
            raise service.supabase_auth.SupabaseAuthError("unavailable")
        return scenario != "other_subject"

    class MutationReached(Exception):
        pass

    async def mutate(**kwargs):
        mutations.append(kwargs["user_id"])
        raise MutationReached()

    monkeypatch.setattr(service, "build_account_deletion_dry_run", preflight)
    monkeypatch.setattr(service, "_provider_auth_authority_available", lambda: True)
    monkeypatch.setattr(
        service.supabase_auth, "verify_password_for_account_deletion", login
    )
    monkeypatch.setattr(
        service.account_deletion_repo, "execute_account_deletion_app_mutations", mutate
    )
    expected = (
        MutationReached
        if scenario == "correct"
        else service.AccountDeletionExecutionBlocked
    )
    with pytest.raises(expected):
        await service.execute_self_service_deletion_saga(
            {"id": uid, "deletion_state": "active"},
            preflight_digest="b" * 64
            if scenario == "stale"
            else dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=False,
            password=None if scenario == "missing" else "local-test-password",
        )
    assert mutations == ([uid] if scenario == "correct" else [])
    assert len(password_calls) == (0 if scenario in {"missing", "stale"} else 1)


async def test_public_preflight_demands_reauthentication_and_keeps_commerce_blockers(
    monkeypatch,
):
    public_release(monkeypatch)
    uid = str(uuid4())

    async def preflight(**kwargs):
        return _base_dry_run(uid, dependency_blocking=True)

    monkeypatch.setattr(service, "build_account_deletion_dry_run", preflight)
    result = await service.build_self_service_deletion_preflight({"id": uid})
    assert result["requires_reauthentication"] is True
    assert result["can_execute"] is False
    assert result["hard_blockers"]


def test_password_model_hides_secret_in_repr_and_serialization():
    body = AccountDeletionSelfServiceExecuteRequest(
        preflight_digest="a" * 64, password="local-test-password"
    )
    assert "local-test-password" not in repr(body)
    assert "local-test-password" not in body.model_dump_json()


@pytest.mark.parametrize("matches", [False, True])
async def test_password_check_closes_its_temporary_provider_session(
    monkeypatch, matches
):
    calls = []

    async def login(email, password):
        return SimpleNamespace(
            user_id="target" if matches else "other",
            access_token="temporary-test-token",
        )

    async def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {}

    monkeypatch.setattr(service.supabase_auth, "login_password", login)
    monkeypatch.setattr(service.supabase_auth, "_request", request)
    assert (
        await service.supabase_auth.verify_password_for_account_deletion(
            "target", "local@example.test", "local-password"
        )
        is matches
    )
    assert calls == [
        ("POST", "/logout?scope=local", {"bearer_token": "temporary-test-token"})
    ]


@pytest.mark.parametrize("limited", [False, True])
async def test_public_route_limits_password_attempts_before_execution(
    async_client, monkeypatch, limited
):
    from app.routes import account_deletion as route

    uid = str(uuid4())
    calls = []

    async def resolve(token):
        return {"id": uid, "email": "local@example.test", "deletion_state": "active"}

    async def execute(current, **kwargs):
        calls.append((current["id"], kwargs["password"]))
        raise service.AccountDeletionExecutionBlocked(
            "account_deletion_reauthentication_failed"
        )

    monkeypatch.setattr(
        service, "resolve_self_service_deletion_actor_for_replay", resolve
    )
    monkeypatch.setattr(
        service, "execute_or_replay_self_service_deletion_saga", execute
    )
    monkeypatch.setattr(
        route, "_enforce_login_rate_limit", lambda request, email: not limited
    )
    response = await async_client.post(
        "/account/deletion/execute",
        json={"preflight_digest": "a" * 64, "password": "local-test-password"},
        headers={"Authorization": "Bearer local-test-token"},
    )
    assert response.status_code == (429 if limited else 409)
    assert calls == ([] if limited else [(uid, "local-test-password")])
    assert "local-test-password" not in response.text
