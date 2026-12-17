from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.repositories import acquisition_intents as acquisition_intents_repo
from app.schemas.acquisition import AcquisitionIntentCreateRequest
from app.services import acquisition_intent_service, special_offer_share_link_service


def _row(
    *,
    intent_id: str,
    offer_id: str | None,
    token: str,
    user_id: str | None = None,
    status: str = "created",
    destination_path: str | None = None,
) -> dict[str, object]:
    return {
        "id": intent_id,
        "offer_id": offer_id,
        "campaign_id": "ig_launch",
        "package_id": offer_id,
        "referrer_user_id": None,
        "anonymous_token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "user_id": user_id,
        "originating_path": destination_path or f"/offers/{offer_id}",
        "destination_path": destination_path or f"/offers/{offer_id}",
        "checkout_attempt_id": None,
        "order_id": None,
        "status": status,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=30),
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }


@pytest.mark.anyio
async def test_create_intent_validates_public_offer_and_stores_only_token_hash(
    monkeypatch,
) -> None:
    offer_id = str(uuid4())
    captured: dict[str, object] = {}

    async def fake_read_special_offer_package_view(raw_offer_id: str) -> None:
        captured["validated_offer_id"] = raw_offer_id

    async def fake_create_intent(**kwargs):
        captured.update(kwargs)
        return _row(
            intent_id=str(kwargs["intent_id"]),
            offer_id=str(kwargs["offer_id"]),
            token="unused",
            status=str(kwargs["status"]),
            destination_path=str(kwargs["destination_path"]),
        ) | {
            "anonymous_token_hash": kwargs["anonymous_token_hash"],
            "expires_at": kwargs["expires_at"],
        }

    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        fake_read_special_offer_package_view,
    )
    monkeypatch.setattr(
        acquisition_intents_repo,
        "create_intent",
        fake_create_intent,
    )

    row, raw_token = await acquisition_intent_service.create_intent(
        AcquisitionIntentCreateRequest(
            offer_id=offer_id,
            originating_path=f"/offers/{offer_id}?campaign_id=ig_launch",
            destination_path=f"/offers/{offer_id}",
        )
    )

    assert captured["validated_offer_id"] == offer_id
    assert captured["offer_id"] == offer_id
    assert captured["package_id"] == offer_id
    assert captured["campaign_id"] is None
    assert captured["user_id"] is None
    assert captured["status"] == "created"
    assert captured["originating_path"] == f"/offers/{offer_id}"
    assert captured["anonymous_token_hash"] != raw_token
    assert len(str(captured["anonymous_token_hash"])) == 64
    assert row["destination_path"] == f"/offers/{offer_id}"


@pytest.mark.anyio
async def test_create_intent_resolves_offer_link_attribution_server_side(
    monkeypatch,
) -> None:
    offer_id = str(uuid4())
    teacher_id = str(uuid4())
    captured: dict[str, object] = {}

    async def fake_resolve_share_link_token(token: str):
        captured["share_link_token"] = token
        return special_offer_share_link_service.ResolvedSpecialOfferShareLink(
            row={},
            special_offer_id=offer_id,
            campaign_id="special_offer_share:abc123",
            referrer_user_id=teacher_id,
        )

    async def fake_read_special_offer_package_view(raw_offer_id: str) -> None:
        captured["validated_offer_id"] = raw_offer_id

    async def fake_create_intent(**kwargs):
        captured.update(kwargs)
        return _row(
            intent_id=str(kwargs["intent_id"]),
            offer_id=str(kwargs["offer_id"]),
            token="unused",
            status=str(kwargs["status"]),
            destination_path=str(kwargs["destination_path"]),
        ) | {
            "campaign_id": kwargs["campaign_id"],
            "referrer_user_id": kwargs["referrer_user_id"],
            "anonymous_token_hash": kwargs["anonymous_token_hash"],
            "expires_at": kwargs["expires_at"],
        }

    monkeypatch.setattr(
        acquisition_intent_service.special_offer_share_link_service,
        "resolve_share_link_token",
        fake_resolve_share_link_token,
    )
    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        fake_read_special_offer_package_view,
    )
    monkeypatch.setattr(
        acquisition_intents_repo,
        "create_intent",
        fake_create_intent,
    )

    row, raw_token = await acquisition_intent_service.create_intent(
        AcquisitionIntentCreateRequest(
            offer_id=offer_id,
            offer_link_token="opaque-offer-link-token",
            originating_path=(
                f"/offers/{offer_id}?offer_link=opaque-offer-link-token"
                "&referrer_user_id=forged&campaign_id=forged"
            ),
            destination_path=f"/offers/{offer_id}",
        )
    )

    assert captured["share_link_token"] == "opaque-offer-link-token"
    assert captured["validated_offer_id"] == offer_id
    assert captured["offer_id"] == offer_id
    assert captured["package_id"] == offer_id
    assert captured["campaign_id"] == "special_offer_share:abc123"
    assert captured["referrer_user_id"] == teacher_id
    assert captured["originating_path"] == f"/offers/{offer_id}"
    assert captured["anonymous_token_hash"] != raw_token
    assert "opaque-offer-link-token" not in str(row)


@pytest.mark.anyio
async def test_create_intent_rejects_raw_referrer_user_id() -> None:
    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(referrer_user_id=uuid4())
        )

    assert exc.value.error_code == "referrer_user_id_not_allowed"


@pytest.mark.anyio
async def test_create_intent_rejects_forged_referrer_with_offer_link() -> None:
    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(
                offer_link_token="opaque-offer-link-token",
                referrer_user_id=uuid4(),
            )
        )

    assert exc.value.error_code == "referrer_user_id_not_allowed"


@pytest.mark.anyio
async def test_create_intent_rejects_raw_campaign_id_for_special_offer() -> None:
    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(
                offer_id=uuid4(),
                campaign_id="ig_launch",
            )
        )

    assert exc.value.error_code == "campaign_id_not_allowed"


@pytest.mark.anyio
async def test_create_intent_rejects_campaign_id_with_offer_link() -> None:
    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(
                offer_link_token="opaque-offer-link-token",
                campaign_id="forged_campaign",
            )
        )

    assert exc.value.error_code == "campaign_id_not_allowed"


@pytest.mark.anyio
async def test_create_intent_rejects_external_destination() -> None:
    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(
                destination_path="https://example.com/offers/not-ours",
            )
        )

    assert exc.value.error_code == "destination_path_invalid"


@pytest.mark.anyio
async def test_prepare_membership_checkout_binds_token_and_returns_metadata(
    monkeypatch,
) -> None:
    intent_id = str(uuid4())
    offer_id = str(uuid4())
    user_id = str(uuid4())
    token = "opaque-intent-token"
    stored_row = _row(intent_id=intent_id, offer_id=offer_id, token=token)
    bound_row = dict(stored_row, user_id=user_id, status="bound_to_user")

    async def fake_get_intent(raw_intent_id: str):
        assert raw_intent_id == intent_id
        return stored_row

    async def fake_bind_intent_to_user(*, intent_id: str, user_id: str):
        assert intent_id == stored_row["id"]
        assert user_id == bound_row["user_id"]
        return bound_row

    monkeypatch.setattr(acquisition_intents_repo, "get_intent", fake_get_intent)
    monkeypatch.setattr(
        acquisition_intents_repo,
        "bind_intent_to_user",
        fake_bind_intent_to_user,
    )

    prepared = await acquisition_intent_service.prepare_membership_checkout(
        user={"id": user_id},
        intent_id=intent_id,
        intent_token=token,
    )

    assert prepared is not None
    assert prepared.row["user_id"] == user_id
    assert prepared.metadata["acquisition_intent_id"] == intent_id
    assert prepared.metadata["offer_id"] == offer_id
    assert prepared.metadata["destination_path"] == f"/offers/{offer_id}"


@pytest.mark.anyio
async def test_prepare_special_offer_acquisition_checkout_validates_offer_and_path(
    monkeypatch,
) -> None:
    intent_id = str(uuid4())
    offer_id = str(uuid4())
    user_id = str(uuid4())
    token = "opaque-intent-token"
    stored_row = _row(intent_id=intent_id, offer_id=offer_id, token=token)
    bound_row = dict(stored_row, user_id=user_id, status="bound_to_user")
    captured: dict[str, object] = {}

    async def fake_read_special_offer_package_view(raw_offer_id: str) -> None:
        captured["validated_offer_id"] = raw_offer_id

    async def fake_get_intent(raw_intent_id: str):
        assert raw_intent_id == intent_id
        return stored_row

    async def fake_bind_intent_to_user(*, intent_id: str, user_id: str):
        assert intent_id == stored_row["id"]
        return bound_row

    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        fake_read_special_offer_package_view,
    )
    monkeypatch.setattr(acquisition_intents_repo, "get_intent", fake_get_intent)
    monkeypatch.setattr(
        acquisition_intents_repo,
        "bind_intent_to_user",
        fake_bind_intent_to_user,
    )

    prepared = (
        await acquisition_intent_service.prepare_special_offer_acquisition_checkout(
            user={"id": user_id},
            intent_id=intent_id,
            intent_token=token,
            special_offer_id=offer_id,
        )
    )

    assert prepared is not None
    assert prepared.bound_to_user is True
    assert captured["validated_offer_id"] == offer_id
    assert prepared.metadata["acquisition_intent_id"] == intent_id
    assert prepared.metadata["offer_id"] == offer_id
    assert prepared.metadata["package_id"] == offer_id


@pytest.mark.anyio
async def test_prepare_special_offer_acquisition_checkout_rejects_offer_mismatch(
    monkeypatch,
) -> None:
    intent_id = str(uuid4())
    offer_id = str(uuid4())
    other_offer_id = str(uuid4())
    token = "opaque-intent-token"
    stored_row = _row(intent_id=intent_id, offer_id=other_offer_id, token=token)

    async def fake_get_intent(raw_intent_id: str):
        return stored_row

    monkeypatch.setattr(acquisition_intents_repo, "get_intent", fake_get_intent)

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.prepare_special_offer_acquisition_checkout(
            user={"id": str(uuid4())},
            intent_id=intent_id,
            intent_token=token,
            special_offer_id=offer_id,
        )

    assert exc.value.error_code == "acquisition_intent_offer_mismatch"


@pytest.mark.anyio
async def test_resolve_next_destination_requires_entry_state_before_repository(
    monkeypatch,
) -> None:
    called = False

    async def fake_get_latest_resolvable_for_user(_user_id: str):
        nonlocal called
        called = True
        return None

    monkeypatch.setattr(
        acquisition_intents_repo,
        "get_latest_resolvable_for_user",
        fake_get_latest_resolvable_for_user,
    )

    (
        destination,
        status,
        reason,
    ) = await acquisition_intent_service.resolve_next_destination(
        user={"id": str(uuid4())},
        can_enter_app=False,
    )

    assert destination is None
    assert status == "blocked"
    assert reason == "entry_state_required"
    assert called is False



_CLOSED_MESSAGE = (
    "Erbjudandet är avslutat. Det här erbjudandet går inte längre att köpa."
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "closed_code", ["special_offer_archived", "special_offer_campaign_ended"]
)
async def test_share_link_to_closed_offer_gets_its_code_and_message(
    monkeypatch, closed_code: str
) -> None:
    """Return the stable closure code when a valid link points to a closed offer."""
    offer_id = str(uuid4())

    async def fake_resolve_share_link_token(token: str):
        return special_offer_share_link_service.ResolvedSpecialOfferShareLink(
            row={},
            special_offer_id=offer_id,
            campaign_id="special_offer_share:abc123",
            referrer_user_id=str(uuid4()),
        )

    async def closed_package_view(raw_offer_id: str) -> None:
        raise acquisition_intent_service.discovery_projection_service.DiscoveryProjectionError(
            closed_code, status_code=409
        )

    async def fail_create_intent(**_kwargs):
        raise AssertionError("no acquisition intent for a closed offer")

    monkeypatch.setattr(
        special_offer_share_link_service,
        "resolve_share_link_token",
        fake_resolve_share_link_token,
    )
    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        closed_package_view,
    )
    monkeypatch.setattr(acquisition_intents_repo, "create_intent", fail_create_intent)

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(offer_link_token="opaque-offer-token")
        )

    assert exc.value.error_code == closed_code
    assert exc.value.status_code == 409
    assert exc.value.message == _CLOSED_MESSAGE


@pytest.mark.anyio
async def test_unpublic_offer_keeps_its_old_code_without_message(monkeypatch) -> None:
    async def unavailable_package_view(raw_offer_id: str) -> None:
        raise acquisition_intent_service.discovery_projection_service.DiscoveryProjectionError(
            "special_offer_package_view_unavailable", status_code=409
        )

    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        unavailable_package_view,
    )

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(offer_id=str(uuid4()))
        )

    assert exc.value.error_code == "offer_not_public"
    assert exc.value.message is None


@pytest.mark.anyio
async def test_intent_route_returns_the_canonical_envelope_the_package_page_shows(
    monkeypatch,
) -> None:
    """The package purchase button displays AppFailure.message verbatim."""
    import json

    from app.routes import acquisition as acquisition_routes

    async def closed(*_args, **_kwargs):
        raise acquisition_intent_service.AcquisitionIntentError(
            "special_offer_archived", status_code=409, message=_CLOSED_MESSAGE
        )

    monkeypatch.setattr(acquisition_intent_service, "create_intent", closed)

    response = await acquisition_routes.create_acquisition_intent(
        AcquisitionIntentCreateRequest(offer_link_token="opaque-offer-token"), None
    )

    assert response.status_code == 409
    assert json.loads(response.body) == {
        "status": "error",
        "error_code": "special_offer_archived",
        "message": _CLOSED_MESSAGE,
    }


# Check the outcome when link and offer states disagree.


def _unusable_link(
    code: str, message: str, offer_id: str | None, *, status_code: int = 409
):
    async def refuse(_token: str):
        raise special_offer_share_link_service.SpecialOfferShareLinkError(
            code, status_code=status_code, message=message, special_offer_id=offer_id
        )

    return refuse


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("link_code", "link_message"),
    [
        (
            "special_offer_share_link_expired",
            special_offer_share_link_service.SHARE_LINK_EXPIRED_MESSAGE_SV,
        ),
        (
            "special_offer_share_link_inactive",
            special_offer_share_link_service.SHARE_LINK_INACTIVE_MESSAGE_SV,
        ),
    ],
)
@pytest.mark.parametrize(
    "closed_code", ["special_offer_archived", "special_offer_campaign_ended"]
)
async def test_unusable_link_to_closed_offer_answers_with_the_close(
    monkeypatch, link_code: str, link_message: str, closed_code: str
) -> None:
    """Verify closure handling when the link expires at campaign close or earlier."""
    offer_id = str(uuid4())
    looked_up: list[str] = []

    async def closed_package_view(raw_offer_id: str) -> None:
        looked_up.append(raw_offer_id)
        raise acquisition_intent_service.discovery_projection_service.DiscoveryProjectionError(
            closed_code, status_code=409
        )

    async def fail_create_intent(**_kwargs):
        raise AssertionError("no acquisition intent for an unusable link")

    monkeypatch.setattr(
        special_offer_share_link_service,
        "resolve_share_link_token",
        _unusable_link(link_code, link_message, offer_id),
    )
    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        closed_package_view,
    )
    monkeypatch.setattr(acquisition_intents_repo, "create_intent", fail_create_intent)

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(
                offer_id=offer_id, offer_link_token="opaque-offer-token"
            )
        )

    assert looked_up == [offer_id]
    assert exc.value.error_code == closed_code
    assert exc.value.status_code == 409
    assert exc.value.message == _CLOSED_MESSAGE


@pytest.mark.anyio
async def test_expired_link_to_open_offer_keeps_the_link_code_with_a_message(
    monkeypatch,
) -> None:
    """Report the link-specific error for an expired link to an otherwise purchasable offer."""
    offer_id = str(uuid4())

    async def open_package_view(raw_offer_id: str) -> None:
        return None

    async def fail_create_intent(**_kwargs):
        raise AssertionError("no acquisition intent for an unusable link")

    monkeypatch.setattr(
        special_offer_share_link_service,
        "resolve_share_link_token",
        _unusable_link(
            "special_offer_share_link_expired",
            special_offer_share_link_service.SHARE_LINK_EXPIRED_MESSAGE_SV,
            offer_id,
        ),
    )
    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        open_package_view,
    )
    monkeypatch.setattr(acquisition_intents_repo, "create_intent", fail_create_intent)

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(offer_link_token="opaque-offer-token")
        )

    assert exc.value.error_code == "special_offer_share_link_expired"
    assert exc.value.status_code == 409
    assert (
        exc.value.message
        == special_offer_share_link_service.SHARE_LINK_EXPIRED_MESSAGE_SV
    )


@pytest.mark.anyio
async def test_unknown_link_is_not_looked_up_as_an_offer(monkeypatch) -> None:
    async def fail_package_view(raw_offer_id: str) -> None:
        raise AssertionError("an unknown link names no offer")

    monkeypatch.setattr(
        special_offer_share_link_service,
        "resolve_share_link_token",
        _unusable_link(
            "special_offer_share_link_not_found",
            special_offer_share_link_service.SHARE_LINK_NOT_FOUND_MESSAGE_SV,
            None,
            status_code=404,
        ),
    )
    monkeypatch.setattr(
        acquisition_intent_service.discovery_projection_service,
        "read_special_offer_package_view",
        fail_package_view,
    )

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await acquisition_intent_service.create_intent(
            AcquisitionIntentCreateRequest(offer_link_token="opaque-offer-token")
        )

    assert exc.value.error_code == "special_offer_share_link_not_found"
    assert exc.value.status_code == 404
    assert (
        exc.value.message
        == special_offer_share_link_service.SHARE_LINK_NOT_FOUND_MESSAGE_SV
    )
