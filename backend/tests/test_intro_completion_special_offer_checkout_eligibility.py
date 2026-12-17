from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services import intro_completion_special_offer_checkout_eligibility as service
from app.services import special_offer_checkout_service

pytestmark = pytest.mark.anyio("asyncio")

USER_ID = "11111111-1111-1111-1111-111111111111"
OFFER_ID = "22222222-2222-2222-2222-222222222222"
ELIGIBILITY_ID = "33333333-3333-3333-3333-333333333333"
ORDER_ID = "44444444-4444-4444-4444-444444444444"
COURSE_GROUP_ID = "77777777-7777-7777-7777-777777777777"
BINDING_ID = "88888888-8888-8888-8888-888888888888"
CHECKOUT_ID = "cs_intro_completion"
CONFIG_ID = f"premium_offer_family_binding:{BINDING_ID}"
CAMPAIGN_ID = "intro-completion-v1"


def _completion_basis(**overrides) -> dict[str, object]:
    data: dict[str, object] = {
        "version": "test",
        "source_authority": service.ELIGIBILITY_SOURCE_AUTHORITY,
        "premium_offer_family_binding": {
            "binding_id": BINDING_ID,
            "course_group_id": COURSE_GROUP_ID,
            "special_offer_id": OFFER_ID,
        },
        "offer_binding": {
            "offer_config_id": CONFIG_ID,
            "special_offer_id": OFFER_ID,
            "package_id": OFFER_ID,
        },
    }
    data.update(overrides)
    return data


def _row(**overrides) -> dict[str, object]:
    now = datetime(2026, 6, 5, 12, tzinfo=timezone.utc)
    data: dict[str, object] = {
        "id": ELIGIBILITY_ID,
        "user_id": USER_ID,
        "intro_enrollment_id": "55555555-5555-5555-5555-555555555555",
        "intro_course_id": "66666666-6666-6666-6666-666666666666",
        "special_offer_id": OFFER_ID,
        "package_id": OFFER_ID,
        "offer_config_id": CONFIG_ID,
        "campaign_id": CAMPAIGN_ID,
        "completion_basis": _completion_basis(),
        "completion_basis_hash": "a" * 64,
        "idempotency_key_hash": "b" * 64,
        "eligibility_started_at": now - timedelta(days=1),
        "eligibility_ends_at": now + timedelta(days=6),
        "state": "active",
        "action_status": "unavailable",
    }
    data.update(overrides)
    return data


def _authority_kwargs() -> dict[str, str]:
    return {
        "course_group_id": COURSE_GROUP_ID,
        "premium_offer_family_binding_id": BINDING_ID,
        "authority_special_offer_id": OFFER_ID,
    }


def _install_repo(
    monkeypatch: pytest.MonkeyPatch,
    row: dict[str, object] | None,
    events: list[dict[str, object]],
    *,
    owned: bool = False,
    ownership_calls: list[dict[str, object]] | None = None,
) -> None:
    async def fake_get_eligibility_by_id(**kwargs):
        assert kwargs["eligibility_id"] == ELIGIBILITY_ID
        return row

    async def fake_record_eligibility_event(**kwargs):
        events.append(kwargs)

    async def fake_read_ownership(**kwargs):
        if ownership_calls is not None:
            ownership_calls.append(kwargs)
        return owned

    monkeypatch.setattr(service.repo, "get_eligibility_by_id", fake_get_eligibility_by_id)
    monkeypatch.setattr(
        service.repo,
        "record_eligibility_event",
        fake_record_eligibility_event,
    )
    monkeypatch.setattr(
        service.repo,
        "read_intro_offer_ownership_suppression",
        fake_read_ownership,
    )

    async def fake_resolve(_conn, *, course_group_id):
        assert course_group_id == COURSE_GROUP_ID
        return {
            "binding_id": BINDING_ID,
            "course_group_id": COURSE_GROUP_ID,
            "binding_special_offer_id": OFFER_ID,
            "rollout_state": "write",
            "special_offer_id": OFFER_ID,
            "package_id": OFFER_ID,
            "source": "family_binding",
        }

    monkeypatch.setattr(
        service.family_offer_display_resolution,
        "resolve_displayed_family_offer",
        fake_resolve,
    )


async def test_public_share_checkout_without_intro_authority_is_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_get(**kwargs):
        del kwargs
        raise AssertionError("public/share checkout must not read eligibility")

    monkeypatch.setattr(service.repo, "get_eligibility_by_id", fail_get)

    result = await service.validate_checkout_eligibility(
        source_authority=None,
        eligibility_id=None,
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
    )

    assert result is None


async def test_intro_checkout_requires_eligibility_id() -> None:
    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=None,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
        )

    assert exc.value.error_code == service.ERROR_ELIGIBILITY_ID_REQUIRED


async def test_intro_checkout_rejects_wrong_transport_source_authority() -> None:
    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority="intro_completion_special_offer_eligibility",
            eligibility_id=ELIGIBILITY_ID,
            **_authority_kwargs(),
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
        )

    assert exc.value.error_code == service.ERROR_SOURCE_AUTHORITY_INVALID


@pytest.mark.parametrize(
    ("authority_overrides", "expected_code"),
    [
        (
            {"authority_special_offer_id": None},
            service.ERROR_AUTHORITY_SPECIAL_OFFER_ID_REQUIRED,
        ),
        (
            {"authority_special_offer_id": "not-a-uuid"},
            service.ERROR_AUTHORITY_SPECIAL_OFFER_ID_INVALID,
        ),
        (
            {"course_group_id": None},
            service.ERROR_COURSE_GROUP_ID_REQUIRED,
        ),
        (
            {"course_group_id": "not-a-uuid"},
            service.ERROR_COURSE_GROUP_ID_INVALID,
        ),
        (
            {"premium_offer_family_binding_id": None},
            service.ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_REQUIRED,
        ),
        (
            {"premium_offer_family_binding_id": "not-a-uuid"},
            service.ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_INVALID,
        ),
        (
            {"authority_special_offer_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_OFFER_MISMATCH,
        ),
    ],
)
async def test_intro_checkout_requires_complete_authority_context(
    authority_overrides: dict[str, object],
    expected_code: str,
) -> None:
    authority_kwargs: dict[str, object] = _authority_kwargs()
    authority_kwargs.update(authority_overrides)

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **authority_kwargs,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        )

    assert exc.value.error_code == expected_code


async def test_valid_intro_completion_eligibility_allows_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[dict[str, object]] = []
    _install_repo(monkeypatch, _row(), events)

    result = await service.validate_checkout_eligibility(
        source_authority=service.SOURCE_AUTHORITY,
        eligibility_id=ELIGIBILITY_ID,
        **_authority_kwargs(),
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
        validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
    )

    assert result is not None
    assert result.eligibility_id == ELIGIBILITY_ID
    assert result.course_group_id == COURSE_GROUP_ID
    assert result.premium_offer_family_binding_id == BINDING_ID
    assert result.eligibility_source_authority == service.ELIGIBILITY_SOURCE_AUTHORITY
    assert result.metadata["source_authority"] == service.SOURCE_AUTHORITY
    assert result.metadata["eligibility_id"] == ELIGIBILITY_ID
    assert result.metadata["eligibility_source_authority"] == (
        service.ELIGIBILITY_SOURCE_AUTHORITY
    )
    assert result.metadata["course_group_id"] == COURSE_GROUP_ID
    assert result.metadata["premium_offer_family_binding_id"] == BINDING_ID
    assert result.metadata["offer_config_id"] == CONFIG_ID
    assert result.metadata["campaign_id"] == CAMPAIGN_ID
    assert result.metadata["eligibility_state"] == "active"
    assert result.metadata["eligibility_action_status"] == "unavailable"
    assert events[-1]["event_type"] == "checkout_revalidated"
    assert events[-1]["event_metadata"]["result"] == "passed"


@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        (
            {"user_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_USER_MISMATCH,
        ),
        ({"state": "expired"}, service.ERROR_ELIGIBILITY_EXPIRED),
        ({"state": "consumed"}, service.ERROR_ELIGIBILITY_CONSUMED),
        (
            {"consumed_at": datetime(2026, 6, 5, 11, tzinfo=timezone.utc)},
            service.ERROR_ELIGIBILITY_CONSUMED,
        ),
        (
            {"consumed_order_id": ORDER_ID},
            service.ERROR_ELIGIBILITY_CONSUMED,
        ),
        ({"state": "revoked"}, service.ERROR_ELIGIBILITY_REVOKED),
        (
            {"state": "blocked", "action_status": "blocked"},
            service.ERROR_ELIGIBILITY_BLOCKED,
        ),
        ({"action_status": "blocked"}, service.ERROR_ELIGIBILITY_BLOCKED),
        (
            {"offer_config_id": "other_config"},
            service.ERROR_ELIGIBILITY_CONFIG_MISMATCH,
        ),
        (
            {
                "completion_basis": _completion_basis(
                    source_authority="lesson_completion"
                )
            },
            service.ERROR_ELIGIBILITY_SOURCE_AUTHORITY_MISMATCH,
        ),
        (
            {
                "completion_basis": _completion_basis(
                    premium_offer_family_binding={
                        "binding_id": BINDING_ID,
                        "course_group_id": "99999999-9999-9999-9999-999999999999",
                        "special_offer_id": OFFER_ID,
                    }
                )
            },
            service.ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH,
        ),
        (
            {"eligibility_ends_at": datetime(2026, 6, 5, 11, tzinfo=timezone.utc)},
            service.ERROR_ELIGIBILITY_EXPIRED,
        ),
    ],
)
async def test_invalid_intro_completion_eligibility_rejects_checkout(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
    expected_code: str,
) -> None:
    events: list[dict[str, object]] = []
    _install_repo(monkeypatch, _row(**overrides), events)

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **_authority_kwargs(),
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        )

    assert exc.value.error_code == expected_code
    assert events[-1]["event_type"] == "checkout_revalidated"
    assert events[-1]["event_metadata"]["result"] == "failed"


@pytest.mark.parametrize(
    ("authority_overrides", "expected_code"),
    [
        (
            {"course_group_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH,
        ),
        (
            {
                "premium_offer_family_binding_id": (
                    "99999999-9999-9999-9999-999999999999"
                )
            },
            service.ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH,
        ),
    ],
)
async def test_intro_checkout_rejects_request_authority_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    authority_overrides: dict[str, object],
    expected_code: str,
) -> None:
    events: list[dict[str, object]] = []
    authority_kwargs: dict[str, object] = _authority_kwargs()
    authority_kwargs.update(authority_overrides)
    _install_repo(monkeypatch, _row(), events)

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **authority_kwargs,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        )

    assert exc.value.error_code == expected_code
    assert events[-1]["event_metadata"]["result"] == "failed"




async def test_learner_owning_a_family_course_is_refused_before_the_display_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[dict[str, object]] = []
    ownership_calls: list[dict[str, object]] = []
    marker_conn = object()
    _install_repo(
        monkeypatch, _row(), events, owned=True, ownership_calls=ownership_calls
    )

    async def fail_resolve(_conn, *, course_group_id):
        del course_group_id
        raise AssertionError("ownership is decided before the display rule")

    monkeypatch.setattr(
        service.family_offer_display_resolution,
        "resolve_displayed_family_offer",
        fail_resolve,
    )

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **_authority_kwargs(),
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
            conn=marker_conn,
        )

    assert exc.value.error_code == service.ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED
    assert exc.value.status_code == 409
    # Resolve ownership using the window's family and learner, as in the display path.
    assert ownership_calls == [
        {"user_id": USER_ID, "course_group_id": COURSE_GROUP_ID, "conn": marker_conn}
    ]
    assert events[-1]["event_type"] == "checkout_revalidated"
    assert events[-1]["event_metadata"]["result"] == "failed"
    assert events[-1]["event_metadata"]["reason"] == "ownership_suppressed"


async def test_learner_owning_nothing_in_the_family_passes_the_ownership_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[dict[str, object]] = []
    ownership_calls: list[dict[str, object]] = []
    _install_repo(monkeypatch, _row(), events, ownership_calls=ownership_calls)

    result = await service.validate_checkout_eligibility(
        source_authority=service.SOURCE_AUTHORITY,
        eligibility_id=ELIGIBILITY_ID,
        **_authority_kwargs(),
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
        validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
    )

    assert result is not None
    assert result.special_offer_id == OFFER_ID
    assert ownership_calls == [
        {"user_id": USER_ID, "course_group_id": COURSE_GROUP_ID, "conn": None}
    ]
    assert events[-1]["event_metadata"]["result"] == "passed"


async def test_ownership_is_not_read_for_a_window_of_another_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Evaluate the restriction solely against the family associated with the offer window."""
    events: list[dict[str, object]] = []
    ownership_calls: list[dict[str, object]] = []
    _install_repo(
        monkeypatch, _row(), events, owned=True, ownership_calls=ownership_calls
    )
    authority_kwargs = {
        **_authority_kwargs(),
        "course_group_id": "99999999-9999-9999-9999-999999999999",
    }

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **authority_kwargs,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        )

    assert exc.value.error_code == service.ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH
    assert ownership_calls == []


def _intro_metadata(
    *,
    ends_at: datetime,
    validation_at: datetime,
) -> dict[str, str]:
    return {
        "source_authority": service.SOURCE_AUTHORITY,
        "eligibility_id": ELIGIBILITY_ID,
        "eligibility_state": "active",
        "eligibility_action_status": "unavailable",
        "eligibility_started_at": "2026-06-05T12:00:00+00:00",
        "eligibility_ends_at": ends_at.isoformat(),
        "eligibility_validation_timestamp": validation_at.isoformat(),
        "eligibility_user_id": USER_ID,
        "eligibility_special_offer_id": OFFER_ID,
        "offer_config_id": CONFIG_ID,
        "eligibility_offer_config_id": CONFIG_ID,
        "eligibility_campaign_id": CAMPAIGN_ID,
        "campaign_id": CAMPAIGN_ID,
    }


def test_settlement_metadata_accepts_pre_expiry_payment_after_expiry() -> None:
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    metadata = _intro_metadata(
        ends_at=ends_at,
        validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
    )

    result = service.validate_settlement_metadata(
        order={
            "created_at": datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc),
        },
        session={
            "created": int(datetime(2026, 6, 5, 12, 2, tzinfo=timezone.utc).timestamp()),
        },
        order_metadata=metadata,
        session_metadata=metadata,
        order_id=ORDER_ID,
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
    )

    assert result is not None
    assert result["eligibility_id"] == ELIGIBILITY_ID
    assert result["order_id"] == ORDER_ID


def test_settlement_metadata_rejects_missing_session_evidence() -> None:
    metadata = _intro_metadata(
        ends_at=datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
        validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
    )

    with pytest.raises(
        service.IntroCompletionSpecialOfferSettlementError,
        match="saknar behörighetsunderlag",
    ):
        service.validate_settlement_metadata(
            order={"created_at": datetime(2026, 6, 5, 12, tzinfo=timezone.utc)},
            session={"created": int(datetime(2026, 6, 5, 12, tzinfo=timezone.utc).timestamp())},
            order_metadata=metadata,
            session_metadata={},
            order_id=ORDER_ID,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
        )


def test_settlement_metadata_rejects_late_session_creation() -> None:
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    metadata = _intro_metadata(
        ends_at=ends_at,
        validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
    )

    with pytest.raises(
        service.IntroCompletionSpecialOfferSettlementError,
        match="skapades efter giltighetstiden",
    ):
        service.validate_settlement_metadata(
            order={"created_at": datetime(2026, 6, 5, 12, tzinfo=timezone.utc)},
            session={"created": int((ends_at + timedelta(seconds=1)).timestamp())},
            order_metadata=metadata,
            session_metadata=metadata,
            order_id=ORDER_ID,
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
        )


async def test_settlement_consumes_active_eligibility(monkeypatch: pytest.MonkeyPatch) -> None:
    consumed_calls: list[dict[str, object]] = []

    async def fake_consume_eligibility_for_order(**kwargs):
        consumed_calls.append(kwargs)
        return (
            {
                "id": kwargs["eligibility_id"],
                "state": "consumed",
                "consumed_order_id": kwargs["order_id"],
            },
            True,
        )

    monkeypatch.setattr(
        service.repo,
        "consume_eligibility_for_order",
        fake_consume_eligibility_for_order,
    )

    consumed = await service.consume_for_settlement(
        validated={
            "source_authority": service.SOURCE_AUTHORITY,
            "eligibility_id": ELIGIBILITY_ID,
            "order_id": ORDER_ID,
            "checkout_id": CHECKOUT_ID,
            "special_offer_id": OFFER_ID,
            "user_id": USER_ID,
            "offer_config_id": CONFIG_ID,
            "eligibility_ends_at": "2026-06-12T12:00:00+00:00",
            "eligibility_validation_timestamp": "2026-06-05T12:00:00+00:00",
        },
        session={"created": int(datetime(2026, 6, 5, 12, tzinfo=timezone.utc).timestamp())},
        conn=object(),
    )

    assert consumed is True
    assert consumed_calls[0]["eligibility_id"] == ELIGIBILITY_ID
    assert consumed_calls[0]["order_id"] == ORDER_ID


async def test_settlement_consumption_replay_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_consume_eligibility_for_order(**kwargs):
        return (
            {
                "id": kwargs["eligibility_id"],
                "state": "consumed",
                "consumed_order_id": kwargs["order_id"],
            },
            False,
        )

    monkeypatch.setattr(
        service.repo,
        "consume_eligibility_for_order",
        fake_consume_eligibility_for_order,
    )

    consumed = await service.consume_for_settlement(
        validated={
            "source_authority": service.SOURCE_AUTHORITY,
            "eligibility_id": ELIGIBILITY_ID,
            "order_id": ORDER_ID,
            "checkout_id": CHECKOUT_ID,
            "special_offer_id": OFFER_ID,
            "user_id": USER_ID,
            "offer_config_id": CONFIG_ID,
            "eligibility_ends_at": "2026-06-12T12:00:00+00:00",
            "eligibility_validation_timestamp": "2026-06-05T12:00:00+00:00",
        },
        session={"created": int(datetime(2026, 6, 5, 12, tzinfo=timezone.utc).timestamp())},
        conn=object(),
    )

    assert consumed is False


@pytest.mark.parametrize(
    ("resolved_override", "expected_code"),
    [
        (
            {"special_offer_id": "99999999-9999-9999-9999-999999999999",
             "package_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_OFFER_MISMATCH,
        ),
        (
            {"package_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_PACKAGE_MISMATCH,
        ),
        (
            {"binding_id": "99999999-9999-9999-9999-999999999999"},
            service.ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH,
        ),
        (None, service.ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH),
    ],
)
async def test_display_resolution_mismatch_rejects_checkout(
    monkeypatch: pytest.MonkeyPatch,
    resolved_override: dict[str, object] | None,
    expected_code: str,
) -> None:
    """Require the requested offer to match the offer resolved for display."""
    events: list[dict[str, object]] = []
    _install_repo(monkeypatch, _row(), events)

    async def fake_resolve(_conn, *, course_group_id):
        del course_group_id
        if resolved_override is None:
            return None
        return {
            "binding_id": BINDING_ID,
            "special_offer_id": OFFER_ID,
            "package_id": OFFER_ID,
            **resolved_override,
        }

    monkeypatch.setattr(
        service.family_offer_display_resolution,
        "resolve_displayed_family_offer",
        fake_resolve,
    )

    with pytest.raises(special_offer_checkout_service.SpecialOfferCheckoutError) as exc:
        await service.validate_checkout_eligibility(
            source_authority=service.SOURCE_AUTHORITY,
            eligibility_id=ELIGIBILITY_ID,
            **_authority_kwargs(),
            user_id=USER_ID,
            special_offer_id=OFFER_ID,
            validated_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        )

    assert exc.value.error_code == expected_code


def _own_window_row(**overrides) -> dict[str, object]:
    """Build the row returned by the Home repository after resolving the offer."""
    data: dict[str, object] = {
        **_row(),
        "course_group_id": COURSE_GROUP_ID,
        "premium_offer_family_binding_id": BINDING_ID,
        "milestone_special_offer_id": OFFER_ID,
        "displayed_offer_source": "family_binding",
    }
    data.update(overrides)
    return data


async def test_resolve_own_open_window_returns_home_target_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []
    now = datetime(2026, 6, 5, 12, tzinfo=timezone.utc)
    marker_conn = object()

    async def fake_list(**kwargs):
        calls.append(kwargs)
        return [_own_window_row()]

    monkeypatch.setattr(
        service.repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        fake_list,
    )

    result = await service.resolve_own_open_window_authority(
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
        now=now,
        conn=marker_conn,
    )

    assert calls == [
        {
            "user_id": USER_ID,
            "generated_at": now,
            "limit": 1,
            "displayed_special_offer_id": OFFER_ID,
            # Default to the Home selection rules including ownership exclusions.
            "apply_ownership_suppression": True,
            "conn": marker_conn,
        }
    ]
    # Include the five target fields and the window end.
    assert result == {
        "source_authority": service.SOURCE_AUTHORITY,
        "eligibility_id": ELIGIBILITY_ID,
        "course_group_id": COURSE_GROUP_ID,
        "premium_offer_family_binding_id": BINDING_ID,
        "special_offer_id": OFFER_ID,
        "eligibility_ends_at": _row()["eligibility_ends_at"],
    }


async def test_resolve_own_open_window_can_leave_ownership_to_the_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    async def fake_list(**kwargs):
        calls.append(kwargs)
        return [_own_window_row()]

    monkeypatch.setattr(
        service.repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        fake_list,
    )

    result = await service.resolve_own_open_window_authority(
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
        apply_ownership_suppression=False,
    )

    assert calls[0]["apply_ownership_suppression"] is False
    assert result is not None
    assert result["eligibility_id"] == ELIGIBILITY_ID


async def test_resolve_own_open_window_returns_none_without_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_list(**kwargs):
        del kwargs
        return []

    monkeypatch.setattr(
        service.repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        fake_list,
    )

    result = await service.resolve_own_open_window_authority(
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
    )

    assert result is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"premium_offer_family_binding_id": None},
        {"course_group_id": " "},
        {"special_offer_id": "99999999-9999-9999-9999-999999999999"},
    ],
)
async def test_resolve_own_open_window_refuses_incomplete_row(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
) -> None:
    async def fake_list(**kwargs):
        del kwargs
        return [_own_window_row(**overrides)]

    monkeypatch.setattr(
        service.repo,
        "list_home_entry_active_milestone_family_special_offer_eligibilities",
        fake_list,
    )

    result = await service.resolve_own_open_window_authority(
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
    )

    assert result is None
