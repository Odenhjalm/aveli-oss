
from __future__ import annotations

import pytest
from pydantic import AnyUrl

from app.config import DEFAULT_SUPABASE_PROJECT_URL
from app.services import supabase_auth
from app.config import settings


PRODUCTION_URL = DEFAULT_SUPABASE_PROJECT_URL
NON_PRODUCTION_URL = "https://sample-bde39a.example.invalid"


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub():
    """Shadow the suite-wide stub: these tests must reach the real functions.

    `conftest._local_supabase_registration_stub` replaces `create_admin_user`
    and `delete_user` with in-memory fakes for every other test in the suite.
    A guard test running against those fakes would assert nothing about the
    guard, so this no-op of the same name shadows it for this test module.
    """

    yield


class _StaticUrl:
    """The plain shape the rest of the suite patches `supabase_url` with."""

    def __init__(self, url: str) -> None:
        self._url = url

    def unicode_string(self) -> str:
        return self._url


def _install_transport_spy(monkeypatch) -> list[dict[str, object]]:
    """Record every HTTP request the module would issue, and answer them."""

    requests: list[dict[str, object]] = []

    class DummyResponse:
        status_code = 200

        def json(self):
            return {"id": "00000000-0000-0000-0000-000000000001", "email": "x@y.z"}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def request(self, method, url, headers=None, content=None):
            requests.append({"method": method, "url": url})
            return DummyResponse()

    monkeypatch.setattr(supabase_auth.httpx, "AsyncClient", DummyAsyncClient)
    monkeypatch.setattr(supabase_auth, "_admin_api_key", lambda: "service-role-key")
    monkeypatch.setattr(supabase_auth, "_public_api_key", lambda: "public-key")
    return requests


def _point_at(monkeypatch, url: object) -> None:
    monkeypatch.setattr(settings, "supabase_url", url)


# ---------------------------------------------------------------------------
# Refusal: the production project
# ---------------------------------------------------------------------------


@pytest.mark.anyio("asyncio")
async def test_create_admin_user_refuses_production_project_without_calling_out(
    monkeypatch,
):
    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, AnyUrl(PRODUCTION_URL))

    with pytest.raises(supabase_auth.SupabaseAuthProductionGuardError) as excinfo:
        await supabase_auth.create_admin_user(
            email="person-82be5714@example.invalid",
            password="irrelevant",
        )

    assert requests == [], "the guard must refuse before any HTTP request is issued"
    assert excinfo.value.error_code == "supabase_auth_production_target_forbidden"
    assert "create_admin_user" in str(excinfo.value)


@pytest.mark.anyio("asyncio")
async def test_delete_user_refuses_production_project_without_calling_out(monkeypatch):
    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, AnyUrl(PRODUCTION_URL))

    with pytest.raises(supabase_auth.SupabaseAuthProductionGuardError) as excinfo:
        await supabase_auth.delete_user("00000000-0000-0000-0000-000000000001")

    assert requests == [], "the guard must refuse before any HTTP request is issued"
    assert excinfo.value.error_code == "supabase_auth_production_target_forbidden"
    assert "delete_user" in str(excinfo.value)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param(DEFAULT_SUPABASE_PROJECT_URL, id="exact"),
        pytest.param(DEFAULT_SUPABASE_PROJECT_URL + "/", id="trailing-slash"),
        pytest.param(DEFAULT_SUPABASE_PROJECT_URL.upper(), id="uppercase"),
        pytest.param(
            DEFAULT_SUPABASE_PROJECT_URL.replace("https://", "http://"),
            id="plain-http",
        ),
        pytest.param(
            DEFAULT_SUPABASE_PROJECT_URL + "/auth/v1",
            id="auth-v1-suffix",
        ),
    ],
)
async def test_every_spelling_of_the_production_project_is_refused(
    monkeypatch, spelling
):
    """The project is what is protected, not one spelling of its URL.

    `_auth_base_url` accepts a bare project URL *and* one that already carries
    `/auth/v1`, so both reach the same admin endpoint and both must be refused.
    """

    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, _StaticUrl(spelling))

    with pytest.raises(supabase_auth.SupabaseAuthProductionGuardError):
        await supabase_auth.create_admin_user(email="a@b.c", password="irrelevant")

    assert requests == []


@pytest.mark.anyio("asyncio")
async def test_guard_reads_a_plain_string_setting_too(monkeypatch):
    """Patched as a bare string, the setting must not slip past the guard."""

    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, PRODUCTION_URL)

    with pytest.raises(supabase_auth.SupabaseAuthProductionGuardError):
        await supabase_auth.delete_user("00000000-0000-0000-0000-000000000001")

    assert requests == []


# ---------------------------------------------------------------------------
# Pass-through: anything that is not the production project
# ---------------------------------------------------------------------------


@pytest.mark.anyio("asyncio")
async def test_create_admin_user_passes_the_guard_for_a_non_production_project(
    monkeypatch,
):
    """The guard must not fire. What happens after it is not this test's business.

    Reaching the transport at all is the proof that execution continued past
    the check; the stubbed response is incidental.
    """

    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, AnyUrl(NON_PRODUCTION_URL))

    await supabase_auth.create_admin_user(email="a@b.c", password="irrelevant")

    assert len(requests) == 1
    assert requests[0]["method"] == "POST"
    assert str(requests[0]["url"]).startswith(NON_PRODUCTION_URL)


@pytest.mark.anyio("asyncio")
async def test_delete_user_passes_the_guard_for_a_non_production_project(monkeypatch):
    requests = _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, AnyUrl(NON_PRODUCTION_URL))

    await supabase_auth.delete_user("00000000-0000-0000-0000-000000000001")

    assert len(requests) == 1
    assert requests[0]["method"] == "DELETE"
    assert str(requests[0]["url"]).startswith(NON_PRODUCTION_URL)


@pytest.mark.anyio("asyncio")
async def test_unconfigured_supabase_url_is_left_to_the_existing_error_path(
    monkeypatch,
):
    """No `SUPABASE_URL` is a configuration fault, not a production write.

    The guard stays out of it so the existing, more accurate
    `SupabaseAuthConfigurationError` keeps surfacing.
    """

    _install_transport_spy(monkeypatch)
    _point_at(monkeypatch, None)

    with pytest.raises(supabase_auth.SupabaseAuthConfigurationError):
        await supabase_auth.delete_user("00000000-0000-0000-0000-000000000001")


def test_guard_error_is_a_supabase_auth_error():
    """Existing callers that catch `SupabaseAuthError` still see the refusal."""

    assert issubclass(
        supabase_auth.SupabaseAuthProductionGuardError,
        supabase_auth.SupabaseAuthError,
    )
