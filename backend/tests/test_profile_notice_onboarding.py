"""DPC01: profile creation preserves authority and records only displayed information."""

from uuid import uuid4

import pytest

from app import db
from app.repositories import auth_subjects, profile_notices
from app.services import badge_projection_service as badges
from app.services import profile_notice_presentation_service as presentation
from tests.utils import auth_header, register_auth_user

pytestmark = pytest.mark.anyio("asyncio")


async def person(client):
    user = await register_auth_user(
        client,
        email=f"notice_{uuid4().hex}@example.com",
        password="Passw0rd!",
        display_name="Fixture",
    )
    return {**user, "headers": auth_header(user["access_token"])}


async def receipts(user_id):
    async with db.pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "select payload_json from app.notifications where user_id = %s::uuid and "
                "type = 'profile_window_information'",
                (user_id,),
            )
            return [row[0] for row in await cur.fetchall()]


async def test_notice_is_authenticated_pre_entry_and_has_only_presentation(
    async_client,
):
    assert (await async_client.get("/auth/onboarding/profile-notice")).status_code in {
        401,
        403,
    }
    user = await person(async_client)
    response = await async_client.get(
        "/auth/onboarding/profile-notice", headers=user["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json() == presentation.read_payload(active=False)
    assert response.headers["cache-control"] == "no-store"
    assert user["user_id"] not in response.text and user["email"] not in response.text
    assert (await auth_subjects.get_auth_subject(user["user_id"]))[
        "onboarding_state"
    ] == "incomplete"
    assert await receipts(user["user_id"]) == []


async def test_get_before_lighting_post_after_records_displayed_revision_once(
    async_client, monkeypatch
):
    user = await person(async_client)
    before = (
        await async_client.get(
            "/auth/onboarding/profile-notice", headers=user["headers"]
        )
    ).json()
    monkeypatch.setattr(badges, "SURFACE_LIT", True)
    after = (
        await async_client.get(
            "/auth/onboarding/profile-notice", headers=user["headers"]
        )
    ).json()
    assert before["notice_text_version"] != after["notice_text_version"]
    body = {
        "display_name": "Informed",
        "profile_notice_text_version": before["notice_text_version"],
    }
    saved = await async_client.post(
        "/auth/onboarding/create-profile", headers=user["headers"], json=body
    )
    assert saved.status_code == 200, saved.text
    assert await profile_notices.has_current_information(user_id=user["user_id"])
    [receipt] = await receipts(user["user_id"])
    assert before["notice_text_version"] in str(receipt)
    assert after["notice_text_version"] not in str(receipt)
    retry = await async_client.post(
        "/auth/onboarding/create-profile", headers=user["headers"], json=body
    )
    assert retry.status_code == 409
    assert await receipts(user["user_id"]) == [receipt]
    window = await async_client.get(
        f"/community/profiles/{user['user_id']}/window", headers=user["headers"]
    )
    assert window.status_code == 200, window.text
    assert (
        window.json()["self_view"] is True
        and window.json()["display_name"] == "Informed"
    )


@pytest.mark.parametrize("identity", [None, "unsupported"])
async def test_old_client_still_completes_but_window_is_neutral(
    async_client, monkeypatch, identity
):
    user = await person(async_client)
    viewer = await person(async_client)
    monkeypatch.setattr(badges, "SURFACE_LIT", True)
    body = {"display_name": "Uninformed", "bio": "Private fixture"}
    if identity is not None:
        body["profile_notice_text_version"] = identity
    saved = await async_client.post(
        "/auth/onboarding/create-profile", headers=user["headers"], json=body
    )
    assert saved.status_code == 200, saved.text
    assert (await auth_subjects.get_auth_subject(user["user_id"]))[
        "onboarding_state"
    ] == "completed"
    assert not await profile_notices.has_current_information(user_id=user["user_id"])
    assert await receipts(user["user_id"]) == []
    missing = await async_client.get(
        f"/community/profiles/{uuid4()}/window", headers=viewer["headers"]
    )
    for headers in (user["headers"], viewer["headers"]):
        denied = await async_client.get(
            f"/community/profiles/{user['user_id']}/window", headers=headers
        )
        assert denied.status_code == 404
        assert denied.json() == missing.json()
        assert "Uninformed" not in denied.text and "Private fixture" not in denied.text
        assert denied.headers["cache-control"] == "no-store"
    own = await async_client.get("/profiles/me", headers=user["headers"])
    assert own.status_code == 200 and own.json()["display_name"] == "Uninformed"
    assert await receipts(user["user_id"]) == []  # reads never enqueue information


async def test_receipt_failure_rolls_back_profile_and_onboarding(
    async_client, monkeypatch
):
    user = await person(async_client)

    async def fail(**kwargs):
        raise RuntimeError("synthetic receipt failure")

    monkeypatch.setattr(profile_notices, "record_profile_creation_notice", fail)
    with pytest.raises(RuntimeError, match="synthetic receipt failure"):
        await auth_subjects.save_onboarding_profile(
            user["user_id"],
            display_name="Must rollback",
            bio="Must rollback",
            profile_notice_text_version=presentation.CURRENT_TEXT_VERSIONS[False],
        )
    assert (await auth_subjects.get_auth_subject(user["user_id"]))[
        "onboarding_state"
    ] == "incomplete"
    own = await async_client.get("/profiles/me", headers=user["headers"])
    assert own.json()["display_name"] is None and own.json()["bio"] is None
    assert await receipts(user["user_id"]) == []
