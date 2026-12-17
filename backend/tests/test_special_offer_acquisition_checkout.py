from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import acquisition_intent_service
from app.services import special_offer_acquisition_checkout_service as service

pytestmark = pytest.mark.anyio("asyncio")

BUYER_ID = UUID("00000000-0000-0000-0000-000000000111")
TEACHER_ID = UUID("00000000-0000-0000-0000-000000000222")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000333")
COURSE_ONE_ID = UUID("00000000-0000-0000-0000-000000000444")
COURSE_TWO_ID = UUID("00000000-0000-0000-0000-000000000555")
ORDER_ID = UUID("00000000-0000-0000-0000-000000000666")
ATTEMPT_ID = UUID("00000000-0000-0000-0000-000000000777")
STATE_HASH = "a" * 64
SNAPSHOT_SIGNATURE = "b" * 64
ELIGIBILITY_ID = UUID("00000000-0000-0000-0000-000000000abc")
COURSE_GROUP_ID = UUID("00000000-0000-0000-0000-000000000def")
BINDING_ID = UUID("00000000-0000-0000-0000-000000000fed")


def _offer() -> SpecialOfferRead:
    return SpecialOfferRead(
        id=OFFER_ID,
        teacher_id=TEACHER_ID,
        price_amount_cents=19900,
        price_currency="sek",
        product_title="Specialpaket",
        product_description="Tva kurser tillsammans.",
        product_tagline="Starta lugnt",
        state_hash=STATE_HASH,
        prepared_state_hash=STATE_HASH,
        stripe_product_id="prod_special",
        active_stripe_price_id="price_special",
        sellable=True,
        lifecycle_status="active",
        courses=[
            SpecialOfferCourse(course_id=COURSE_ONE_ID, position=1),
            SpecialOfferCourse(course_id=COURSE_TWO_ID, position=2),
        ],
    )


def _readiness() -> dict[str, object]:
    return {
        "special_offer_id": str(OFFER_ID),
        "teacher_id": str(TEACHER_ID),
        "price_amount_cents": 19900,
        "price_currency": "sek",
        "state_hash": STATE_HASH,
        "prepared_state_hash": STATE_HASH,
        "prepared_at": object(),
        "stripe_product_id": "prod_special",
        "active_stripe_price_id": "price_special",
        "sellable": True,
        "lifecycle_status": "active",
        "active_output_id": "00000000-0000-0000-0000-000000000888",
        "active_media_asset_id": "00000000-0000-0000-0000-000000000999",
        "image_current": True,
        "checkout_ready": True,
        "checkout_available": False,
        "package_description_generation_id": "00000000-0000-0000-0000-000000000aaa",
        "product_description_ready": True,
        "product_surface_ready_for_discovery": True,
    }


def _course_rows() -> list[dict[str, object]]:
    return [
        {
            "special_offer_id": str(OFFER_ID),
            "course_id": str(COURSE_ONE_ID),
            "position": 1,
            "title": "Kurs ett",
        },
        {
            "special_offer_id": str(OFFER_ID),
            "course_id": str(COURSE_TWO_ID),
            "position": 2,
            "title": "Kurs tva",
        },
    ]


def _install_common(monkeypatch, captured: dict[str, object]) -> None:
    now = datetime.now(timezone.utc)
    connection = SimpleNamespace(
        execute=AsyncMock(), commit=AsyncMock(), rollback=AsyncMock()
    )

    @asynccontextmanager
    async def subject_session(user_id):
        yield connection

    async def buyer_facts(user_id, *, conn):
        assert conn is connection
        return {
            "identity": {
                "user_id": user_id,
                "auth_user_id": user_id,
                "deletion_state": "active",
            },
            "membership": {
                "membership_id": str(uuid4()),
                "user_id": user_id,
                "source": "free",
                "status": "active",
                "effective_at": now,
            },
            "election": {"user_id": user_id, "elected_tier": "free", "elected_at": now},
            "orders": [],
            "customers": [],
        }

    async def intent_facts(intent_id, *, conn):
        assert conn is connection
        return {
            "id": intent_id,
            "user_id": str(BUYER_ID),
            "offer_id": str(OFFER_ID),
            "package_id": str(OFFER_ID),
            "status": "bound_to_user",
            "expires_at": now + timedelta(hours=1),
        }

    async def decision_clock(*, conn):
        # The freeze decides at the database's instant; here the facts' own.
        assert conn is connection
        return now

    monkeypatch.setattr(
        service.membership_support_repo, "membership_subject_session", subject_session
    )
    monkeypatch.setattr(
        service.membership_support_repo, "read_decision_clock", decision_clock
    )
    monkeypatch.setattr(
        service.membership_support_repo, "lock_membership_subject", AsyncMock()
    )
    monkeypatch.setattr(
        service.membership_support_repo,
        "lock_special_offer_acquisition_attempts",
        AsyncMock(),
    )
    monkeypatch.setattr(
        service.membership_support_repo, "read_special_offer_buyer_facts", buyer_facts
    )
    monkeypatch.setattr(
        service.membership_support_repo,
        "get_checkout_acquisition_context",
        intent_facts,
    )

    async def fake_load(*args, **kwargs):
        return _offer(), _readiness(), _course_rows()

    async def fake_quote(**kwargs):
        kwargs.pop("conn", None)
        return service.purchase_quotes.build_special_offer_purchase_quote(**kwargs)

    monkeypatch.setattr(service.purchase_quotes, "read_special_offer_purchase_quote", fake_quote)

    async def fake_customer(user):
        captured["customer_user"] = dict(user)
        return "cus_acquisition"

    async def fake_order(**kwargs):
        captured["order_kwargs"] = kwargs
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": None,
            "stripe_customer_id": "cus_acquisition",
            "metadata": {**kwargs["metadata"], "special_offer_composition": kwargs["composition"]},
        }

    async def fake_active_attempt(**kwargs):
        captured["active_attempt_query"] = kwargs
        return None

    async def fake_create_attempt(**kwargs):
        captured["create_attempt_kwargs"] = kwargs
        return {
            "id": ATTEMPT_ID,
            "order_id": None,
            "metadata": kwargs["metadata"],
        }

    async def fake_attach_attempt(**kwargs):
        captured["attach_attempt_kwargs"] = kwargs
        return {
            "id": ATTEMPT_ID,
            "order_id": kwargs["order_id"],
            "metadata": {"order_id": str(kwargs["order_id"])},
        }

    async def fake_mark_open(**kwargs):
        captured["mark_open_kwargs"] = kwargs
        return {"id": kwargs["attempt_id"], "state": "open"}

    async def fake_set_reference(**kwargs):
        captured["set_reference_kwargs"] = kwargs
        return None

    async def fake_mark_checkout_started(**kwargs):
        captured["mark_checkout_started_kwargs"] = kwargs

    async def fake_billing_log(**kwargs):
        captured.setdefault("billing_logs", []).append(kwargs)

    def fake_session_create(**kwargs):
        captured["session_kwargs"] = kwargs
        return {
            "id": "cs_acquisition",
            "url": "https://checkout.test/acquisition",
            "expires_at": 1_700_000_000,
            "created": 1_699_999_000,
        }

    def fake_session_retrieve(session_id, **kwargs):
        # A saved session is read at Stripe before it is handed out; here it
        # is still open, and its link is the one the order saved.
        captured.setdefault("retrieved_session_ids", []).append(session_id)
        return {
            "id": session_id,
            "status": "open",
            "payment_status": "unpaid",
            "url": None,
            "payment_intent": None,
        }

    monkeypatch.setattr(
        service.special_offer_checkout_service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        True,
    )
    monkeypatch.setattr(
        service.special_offer_checkout_service,
        "_load_checkout_authority",
        fake_load,
    )
    # A real test-mode context: the account guard checks the mode
    # by enum identity and the sk_test_ prefix, and refused the former
    # SimpleNamespace before any Stripe call.
    monkeypatch.setattr(
        service.special_offer_checkout_service.stripe_mode,
        "resolve_stripe_context",
        lambda: service.special_offer_checkout_service.stripe_mode.StripeContext(
            secret_key="sk_test_special_offer",
            secret_source="unit_test",
            mode=service.special_offer_checkout_service.stripe_mode.StripeMode.test,
        ),
    )
    # Use the offer price alone for package checkout.
    monkeypatch.setattr(
        service.stripe_customers_service,
        "ensure_customer_id",
        fake_customer,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_order,
    )
    monkeypatch.setattr(
        service.orders_repo,
        "find_pending_special_offer_checkout_order",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo,
        "get_active_compatible_attempt",
        fake_active_attempt,
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo, "create_attempt", fake_create_attempt
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo, "attach_order", fake_attach_attempt
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo, "mark_attempt_open", fake_mark_open
    )
    monkeypatch.setattr(
        service.repositories, "set_order_checkout_reference", fake_set_reference
    )
    monkeypatch.setattr(
        service.acquisition_intent_service,
        "mark_checkout_started",
        fake_mark_checkout_started,
    )
    monkeypatch.setattr(
        service.membership_support_repo,
        "insert_billing_log",
        fake_billing_log,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_session_retrieve)


async def test_acquisition_checkout_creates_one_payment_session(monkeypatch) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    intent_id = str(uuid4())
    token = "opaque-token"
    prepared = acquisition_intent_service.PreparedAcquisitionIntent(
        row={"id": intent_id},
        metadata={
            "acquisition_intent_id": intent_id,
            "offer_id": str(OFFER_ID),
            "package_id": str(OFFER_ID),
            "campaign_id": "ig_launch",
            "referrer_user_id": str(TEACHER_ID),
            "originating_path": f"/offers/{OFFER_ID}?campaign_id=ig_launch",
            "destination_path": f"/offers/{OFFER_ID}",
        },
        bound_to_user=True,
    )

    async def fake_prepare(**kwargs):
        captured["prepare_kwargs"] = kwargs
        return prepared

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=intent_id,
        acquisition_intent_token=token,
    )

    assert response.url == "https://checkout.test/acquisition"
    assert response.session_id == "cs_acquisition"
    assert response.order_id == str(ORDER_ID)

    session_kwargs = captured["session_kwargs"]
    assert session_kwargs["mode"] == "payment"
    assert "subscription_data" not in session_kwargs
    assert "payment_method_collection" not in session_kwargs
    assert session_kwargs["line_items"][0]["price_data"]["unit_amount"] == 19900
    assert session_kwargs["line_items"][0]["price_data"]["currency"] == "sek"
    assert session_kwargs["line_items"][0]["quantity"] == 1
    metadata = session_kwargs["metadata"]
    assert metadata["checkout_type"] == "special_offer_acquisition"
    assert metadata["membership_flow"] == "special_offer_acquisition"
    assert metadata["membership_period_days"] == "30"
    assert "membership_price_id" not in metadata
    assert "membership_trial_days" not in metadata
    assert metadata["product_key"] == f"special_offer:{OFFER_ID}:purchase"
    assert metadata["order_id"] == str(ORDER_ID)
    assert metadata["checkout_attempt_id"] == str(ATTEMPT_ID)
    assert metadata["acquisition_intent_id"] == intent_id
    assert metadata["referrer_user_id"] == str(TEACHER_ID)
    assert "acquisition_intent_token" not in metadata
    assert "subscription_id" not in captured["set_reference_kwargs"]
    assert (
        "stripe_subscription_id"
        not in captured["set_reference_kwargs"]["metadata_patch"]
    )

    order_kwargs = captured["order_kwargs"]
    assert order_kwargs["checkout_type"] == "special_offer_acquisition"
    assert order_kwargs["metadata"]["checkout_type"] == "special_offer_acquisition"
    assert order_kwargs["metadata"]["product_key"] == (
        f"special_offer:{OFFER_ID}:purchase"
    )
    assert order_kwargs["metadata"]["acquisition_intent_id"] == intent_id
    assert order_kwargs["metadata"]["referrer_user_id"] == str(TEACHER_ID)
    assert captured["active_attempt_query"]["product_key"] == (
        f"special_offer:{OFFER_ID}:purchase"
    )
    assert captured["create_attempt_kwargs"]["product_key"] == (
        f"special_offer:{OFFER_ID}:purchase"
    )
    protected_tokens = (
        "content_document",
        "content_markdown",
        "lesson_media_id",
        "resolved_url",
        "playback_url",
        "hls_url",
        "playlist_url",
        "signed_url",
        "download_url",
        "attachment_url",
        "storage_path",
        "object_key",
        "exercise_body",
    )
    metadata_text = str(
        {
            "session_metadata": metadata,
            "order_metadata": order_kwargs["metadata"],
        }
    ).lower()
    for token_name in protected_tokens:
        assert token_name not in metadata_text
    assert order_kwargs["snapshot_courses"] == [
        {
            "course_id": str(COURSE_ONE_ID),
            "position": 1,
            "course_title": "Kurs ett",
        },
        {
            "course_id": str(COURSE_TWO_ID),
            "position": 2,
            "course_title": "Kurs tva",
        },
    ]

    mark_kwargs = captured["mark_checkout_started_kwargs"]
    assert mark_kwargs["checkout_attempt_id"] == ATTEMPT_ID
    assert mark_kwargs["order_id"] == ORDER_ID
    assert captured["billing_logs"][0]["step"] == "acquisition_intent_bound_to_user"
    assert captured["billing_logs"][1]["step"] == "acquisition_intent_checkout_started"


async def test_acquisition_checkout_requires_acquisition_intent(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)

    async def fake_prepare(**kwargs):
        raise AssertionError("missing acquisition intent must fail before prepare")

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
        )

    assert exc.value.error_code == "acquisition_intent_required"
    assert "session_kwargs" not in captured
    assert "order_kwargs" not in captured
    assert captured.get("billing_logs") is None


async def test_invalid_acquisition_intent_fails_before_stripe_session(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)

    async def fake_prepare(**kwargs):
        raise acquisition_intent_service.AcquisitionIntentError(
            "acquisition_intent_not_found",
            status_code=404,
        )

    def fail_session_create(**kwargs):
        raise AssertionError("Stripe session must not be created")

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_session_create)

    with pytest.raises(acquisition_intent_service.AcquisitionIntentError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="wrong",
        )

    assert exc.value.error_code == "acquisition_intent_not_found"
    assert "session_kwargs" not in captured


def _validated_intro_eligibility() -> (
    service.intro_checkout_eligibility.ValidatedIntroCompletionCheckoutEligibility
):
    starts_at = datetime(2026, 6, 5, 12, tzinfo=timezone.utc)
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    validated_at = datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc)
    metadata = {
        "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        "eligibility_id": str(ELIGIBILITY_ID),
        "eligibility_state": "active",
        "eligibility_action_status": "unavailable",
        "eligibility_started_at": starts_at.isoformat(),
        "eligibility_ends_at": ends_at.isoformat(),
        "eligibility_validation_timestamp": validated_at.isoformat(),
        "eligibility_user_id": str(BUYER_ID),
        "eligibility_special_offer_id": str(OFFER_ID),
        "eligibility_source_authority": (
            service.intro_checkout_eligibility.ELIGIBILITY_SOURCE_AUTHORITY
        ),
        "course_group_id": str(COURSE_GROUP_ID),
        "premium_offer_family_binding_id": str(BINDING_ID),
        "offer_config_id": "intro_completion_offer_v1",
        "eligibility_offer_config_id": "intro_completion_offer_v1",
        "eligibility_campaign_id": "intro-completion-v1",
        "campaign_id": "intro-completion-v1",
    }
    return (
        service.intro_checkout_eligibility.ValidatedIntroCompletionCheckoutEligibility(
            eligibility_id=str(ELIGIBILITY_ID),
            user_id=str(BUYER_ID),
            special_offer_id=str(OFFER_ID),
            course_group_id=str(COURSE_GROUP_ID),
            premium_offer_family_binding_id=str(BINDING_ID),
            eligibility_source_authority=(
                service.intro_checkout_eligibility.ELIGIBILITY_SOURCE_AUTHORITY
            ),
            package_id=None,
            offer_config_id="intro_completion_offer_v1",
            campaign_id="intro-completion-v1",
            eligibility_started_at=starts_at,
            eligibility_ends_at=ends_at,
            validation_timestamp=validated_at,
            state="active",
            action_status="unavailable",
            metadata=metadata,
        )
    )


async def test_intro_completion_checkout_binds_eligibility_metadata(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    prepared = acquisition_intent_service.PreparedAcquisitionIntent(
        row={"id": str(uuid4())},
        metadata={"acquisition_intent_id": str(uuid4())},
        bound_to_user=False,
    )

    async def fake_prepare(**kwargs):
        captured["prepare_kwargs"] = kwargs
        return prepared

    async def fake_validate_intro(**kwargs):
        captured["validate_intro_kwargs"] = kwargs
        return _validated_intro_eligibility()

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fake_validate_intro,
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(prepared.row["id"]),
        acquisition_intent_token="token",
        source_authority=service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        eligibility_id=str(ELIGIBILITY_ID),
        course_group_id=str(COURSE_GROUP_ID),
        premium_offer_family_binding_id=str(BINDING_ID),
        authority_special_offer_id=str(OFFER_ID),
    )

    assert response.session_id == "cs_acquisition"
    validate_kwargs = captured["validate_intro_kwargs"]
    assert validate_kwargs["eligibility_id"] == str(ELIGIBILITY_ID)
    assert validate_kwargs["special_offer_id"] == str(OFFER_ID)
    assert validate_kwargs["course_group_id"] == str(COURSE_GROUP_ID)
    assert validate_kwargs["premium_offer_family_binding_id"] == str(BINDING_ID)
    assert validate_kwargs["authority_special_offer_id"] == str(OFFER_ID)
    metadata = captured["session_kwargs"]["metadata"]
    assert (
        metadata["source_authority"]
        == service.intro_checkout_eligibility.SOURCE_AUTHORITY
    )
    assert metadata["eligibility_id"] == str(ELIGIBILITY_ID)
    assert metadata["eligibility_source_authority"] == (
        service.intro_checkout_eligibility.ELIGIBILITY_SOURCE_AUTHORITY
    )
    assert metadata["course_group_id"] == str(COURSE_GROUP_ID)
    assert metadata["premium_offer_family_binding_id"] == str(BINDING_ID)
    assert metadata["eligibility_action_status"] == "unavailable"
    assert metadata["offer_config_id"] == "intro_completion_offer_v1"
    assert captured["order_kwargs"]["metadata"]["eligibility_id"] == str(ELIGIBILITY_ID)
    assert captured["create_attempt_kwargs"]["metadata"]["eligibility_id"] == str(
        ELIGIBILITY_ID
    )




def _install_intro_offer(monkeypatch, captured: dict[str, object]) -> None:
    """Create a platform introductory offer instead of a teacher offer."""

    async def fake_load(*args, **kwargs):
        del args, kwargs
        intro_offer = _offer().model_copy(update={"offer_class": "intro_transition"})
        return intro_offer, _readiness(), _course_rows()

    async def fake_order(**kwargs):
        captured["order_kwargs"] = kwargs
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": None,
            "stripe_customer_id": None,
            "metadata": dict(kwargs["metadata"]),
        }

    monkeypatch.setattr(
        service.special_offer_checkout_service,
        "_load_checkout_authority",
        fake_load,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_order,
    )


def _install_prepare(monkeypatch, captured: dict[str, object]) -> None:
    async def fake_prepare(**kwargs):
        captured["prepare_kwargs"] = kwargs
        return acquisition_intent_service.PreparedAcquisitionIntent(
            row={"id": str(uuid4())},
            metadata={"acquisition_intent_id": str(uuid4())},
            bound_to_user=False,
        )

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )


def _forbid_own_window_lookup(monkeypatch) -> None:
    async def fail_resolve(**kwargs):
        del kwargs
        raise AssertionError("the own-window lookup must not run on this path")

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        fail_resolve,
    )


async def test_intro_offer_without_presented_context_resolves_own_open_window(
    monkeypatch,
    caplog,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)

    async def fake_resolve(**kwargs):
        captured["resolve_kwargs"] = kwargs
        return {
            "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
            "eligibility_id": str(ELIGIBILITY_ID),
            "course_group_id": str(COURSE_GROUP_ID),
            "premium_offer_family_binding_id": str(BINDING_ID),
            "special_offer_id": str(OFFER_ID),
            "eligibility_ends_at": datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
        }

    async def fake_validate_intro(**kwargs):
        captured["validate_intro_kwargs"] = kwargs
        return _validated_intro_eligibility()

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        fake_resolve,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fake_validate_intro,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
    )

    assert response.session_id == "cs_acquisition"
    assert captured["resolve_kwargs"] == {
        "user_id": str(BUYER_ID),
        "special_offer_id": str(OFFER_ID),
        "apply_ownership_suppression": False,
    }
    validate_kwargs = captured["validate_intro_kwargs"]
    assert validate_kwargs["source_authority"] == (
        service.intro_checkout_eligibility.SOURCE_AUTHORITY
    )
    assert validate_kwargs["eligibility_id"] == str(ELIGIBILITY_ID)
    assert validate_kwargs["course_group_id"] == str(COURSE_GROUP_ID)
    assert validate_kwargs["premium_offer_family_binding_id"] == str(BINDING_ID)
    assert validate_kwargs["authority_special_offer_id"] == str(OFFER_ID)
    assert validate_kwargs["user_id"] == str(BUYER_ID)
    assert validate_kwargs["special_offer_id"] == str(OFFER_ID)
    metadata = captured["session_kwargs"]["metadata"]
    assert metadata["eligibility_id"] == str(ELIGIBILITY_ID)
    assert metadata["source_authority"] == (
        service.intro_checkout_eligibility.SOURCE_AUTHORITY
    )
    # Keep origin details in logs and out of the order metadata used for reuse.
    assert "intro_checkout_context_origin" not in captured["order_kwargs"]["metadata"]
    assert "intro_checkout_context_origin=server_resolved_own_window" in caplog.text


async def test_intro_offer_without_context_and_no_open_window_gets_clear_refusal(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)

    async def no_window(**kwargs):
        captured["resolve_kwargs"] = kwargs
        return None

    async def fail_validate(**kwargs):
        del kwargs
        raise AssertionError("the refusal comes before any revalidation")

    async def fail_prepare(**kwargs):
        del kwargs
        raise AssertionError("the intent must not be prepared")

    def fail_session_create(**kwargs):
        del kwargs
        raise AssertionError("Stripe session must not be created")

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        no_window,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fail_validate,
    )
    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fail_prepare,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_session_create)

    with pytest.raises(service.IntroWindowNotOpenError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
        )

    # Return both the admission error code and a display message.
    assert isinstance(exc.value, service.SpecialOfferAdmissionError)
    assert exc.value.status_code == 409
    assert exc.value.error_code == "intro_offer_window_not_open"
    assert exc.value.message == (
        "Det här erbjudandet är inte öppet för ditt konto just nu. "
        "Tiden kan ha gått ut, erbjudandet kan ha bytts ut, eller så är du "
        "inloggad med ett annat konto än det som fick mejlet."
    )
    assert captured["resolve_kwargs"]["user_id"] == str(BUYER_ID)
    assert "order_kwargs" not in captured
    assert "session_kwargs" not in captured


async def test_intro_offer_with_presented_context_never_resolves(
    monkeypatch,
    caplog,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)

    async def fake_validate_intro(**kwargs):
        captured["validate_intro_kwargs"] = kwargs
        return _validated_intro_eligibility()

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fake_validate_intro,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        source_authority=service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        eligibility_id=str(ELIGIBILITY_ID),
        course_group_id=str(COURSE_GROUP_ID),
        premium_offer_family_binding_id=str(BINDING_ID),
        authority_special_offer_id=str(OFFER_ID),
    )

    assert response.session_id == "cs_acquisition"
    validate_kwargs = captured["validate_intro_kwargs"]
    assert validate_kwargs["source_authority"] == (
        service.intro_checkout_eligibility.SOURCE_AUTHORITY
    )
    assert validate_kwargs["eligibility_id"] == str(ELIGIBILITY_ID)
    assert validate_kwargs["course_group_id"] == str(COURSE_GROUP_ID)
    assert validate_kwargs["premium_offer_family_binding_id"] == str(BINDING_ID)
    assert validate_kwargs["authority_special_offer_id"] == str(OFFER_ID)
    assert "intro_checkout_context_origin=presented" in caplog.text


async def test_teacher_authored_offer_never_reads_intro_window(monkeypatch) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
    )

    assert response.session_id == "cs_acquisition"
    composition = captured["order_kwargs"]["composition"]
    assert composition["offer_class"] == "teacher_authored"
    assert "source_authority" not in captured["session_kwargs"]["metadata"]
    assert "eligibility_id" not in captured["session_kwargs"]["metadata"]


async def test_partial_presented_context_is_rejected_not_resolved(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)

    async def fail_prepare(**kwargs):
        del kwargs
        raise AssertionError("the intent must not be prepared")

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fail_prepare,
    )

    with pytest.raises(
        service.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            eligibility_id=str(ELIGIBILITY_ID),
        )

    assert exc.value.error_code == (
        service.intro_checkout_eligibility.ERROR_SOURCE_AUTHORITY_REQUIRED
    )
    assert exc.value.status_code == 400
    assert "session_kwargs" not in captured


async def test_intro_completion_pending_reuse_revalidates_and_blocks_expired(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    validate_calls = 0

    async def fake_prepare(**kwargs):
        del kwargs
        return acquisition_intent_service.PreparedAcquisitionIntent(
            row={"id": str(uuid4())},
            metadata={"acquisition_intent_id": str(uuid4())},
            bound_to_user=False,
        )

    async def fake_validate_intro(**kwargs):
        nonlocal validate_calls
        validate_calls += 1
        if validate_calls == 2:
            raise service.special_offer_checkout_service.SpecialOfferCheckoutError(
                service.intro_checkout_eligibility.ERROR_ELIGIBILITY_EXPIRED,
                status_code=409,
            )
        return _validated_intro_eligibility()

    async def fake_existing_order(**kwargs):
        # Introductory orders carry metadata without freezing a composition.
        metadata = {
            **kwargs["metadata"],
            "stripe_checkout_id": "cs_existing_intro",
            "stripe_checkout_url": "https://checkout.test/existing-intro",
        }
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_intro",
            "stripe_customer_id": None,
            "metadata": metadata,
        }

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fake_validate_intro,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )

    with pytest.raises(
        service.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            source_authority=service.intro_checkout_eligibility.SOURCE_AUTHORITY,
            eligibility_id=str(ELIGIBILITY_ID),
            course_group_id=str(COURSE_GROUP_ID),
            premium_offer_family_binding_id=str(BINDING_ID),
            authority_special_offer_id=str(OFFER_ID),
        )

    assert (
        exc.value.error_code
        == service.intro_checkout_eligibility.ERROR_ELIGIBILITY_EXPIRED
    )
    assert validate_calls == 2
    assert "session_kwargs" not in captured



# Record the introductory validation keys in both order and session metadata.
_INTRO_METADATA_KEYS = tuple(_validated_intro_eligibility().metadata)


def _orb_context(**overrides: str) -> dict[str, str]:
    """Reproduce the five fields Home includes in action.target."""
    return {
        "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        "eligibility_id": str(ELIGIBILITY_ID),
        "course_group_id": str(COURSE_GROUP_ID),
        "premium_offer_family_binding_id": str(BINDING_ID),
        "authority_special_offer_id": str(OFFER_ID),
        **overrides,
    }


def _own_open_window() -> dict[str, object]:
    """Return the learner's own open window for the teacher's offer."""
    return {
        "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        "eligibility_id": str(ELIGIBILITY_ID),
        "course_group_id": str(COURSE_GROUP_ID),
        "premium_offer_family_binding_id": str(BINDING_ID),
        "special_offer_id": str(OFFER_ID),
        "eligibility_ends_at": datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
    }


def _forbid_intro_validation(monkeypatch) -> None:
    async def fail_validate(**kwargs):
        del kwargs
        raise AssertionError("a teacher-authored offer must never be intro-validated")

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        fail_validate,
    )


def _assert_plain_teacher_checkout(captured: dict[str, object]) -> None:
    """Use the teacher's price without adding introductory checkout metadata."""
    session_kwargs = captured["session_kwargs"]
    assert session_kwargs["line_items"][0]["price_data"]["unit_amount"] == 19900
    composition = captured["order_kwargs"]["composition"]
    assert composition["offer_class"] == "teacher_authored"
    carriers = {
        "session": session_kwargs["metadata"],
        "order": captured["order_kwargs"]["metadata"],
        "authorized_acquisition_context": composition["authorized_acquisition_context"],
        "attempt": captured["create_attempt_kwargs"]["metadata"],
    }
    for carrier, metadata in carriers.items():
        leaked = [key for key in _INTRO_METADATA_KEYS if key in metadata]
        assert leaked == [], (carrier, leaked)
    # Settlement reads the same metadata and finds no introductory purchase.
    assert (
        service.intro_checkout_eligibility.validate_settlement_metadata(
            order={"id": str(ORDER_ID), "created_at": datetime.now(timezone.utc)},
            session={},
            order_metadata={
                **captured["order_kwargs"]["metadata"],
                "special_offer_composition": composition,
            },
            session_metadata=session_kwargs["metadata"],
            order_id=str(ORDER_ID),
            user_id=str(BUYER_ID),
            special_offer_id=str(OFFER_ID),
        )
        is None
    )


async def test_teacher_offer_from_orb_never_binds_intro_metadata(
    monkeypatch,
    caplog,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def own_window(**kwargs):
        captured["resolve_kwargs"] = kwargs
        return _own_open_window()

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        own_window,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    # Use the logged-in user ID for a logging-only lookup.
    assert captured["resolve_kwargs"] == {
        "user_id": str(BUYER_ID),
        "special_offer_id": str(OFFER_ID),
    }
    assert (
        "intro_checkout_context_origin=teacher_offer_window_context_ignored "
        f"special_offer_id={OFFER_ID} eligibility_id={ELIGIBILITY_ID} "
        "own_open_window=true"
    ) in caplog.text


async def test_teacher_offer_pending_reuse_from_orb_never_revalidates(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def own_window(**kwargs):
        del kwargs
        return _own_open_window()

    async def fake_existing_order(**kwargs):
        captured["order_kwargs"] = kwargs
        metadata = {
            **kwargs["metadata"],
            "special_offer_composition": kwargs["composition"],
            "stripe_checkout_id": "cs_existing_teacher",
            "stripe_checkout_url": "https://checkout.test/existing-teacher",
        }
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_teacher",
            "stripe_customer_id": "cus_acquisition",
            "metadata": metadata,
        }

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        own_window,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    # Reuse the pending teacher order independently of window eligibility.
    assert response.url == "https://checkout.test/existing-teacher"
    assert response.session_id == "cs_existing_teacher"
    assert "session_kwargs" not in captured
    order_metadata = captured["order_kwargs"]["metadata"]
    assert [key for key in _INTRO_METADATA_KEYS if key in order_metadata] == []


async def test_teacher_offer_from_orb_without_own_window_is_plain_teacher_checkout(
    monkeypatch,
    caplog,
) -> None:
    """Reject unavailable introductory windows or windows belonging to another learner."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def no_window(**kwargs):
        captured["resolve_kwargs"] = kwargs
        return None

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        no_window,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    assert captured["resolve_kwargs"]["user_id"] == str(BUYER_ID)
    assert "own_open_window=false" in caplog.text


@pytest.mark.parametrize(
    "differing_key",
    ["eligibility_id", "course_group_id", "premium_offer_family_binding_id"],
)
async def test_teacher_offer_from_orb_with_another_window_is_not_own_open_window(
    monkeypatch,
    caplog,
    differing_key,
) -> None:
    """Handle a prompt that points to another window despite an eligible window for the buyer."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def another_window(**kwargs):
        del kwargs
        return {**_own_open_window(), differing_key: str(uuid4())}

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        another_window,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    assert "own_open_window=false" in caplog.text
    assert "own_open_window=true" not in caplog.text


@pytest.mark.parametrize(
    "context",
    [
        {"eligibility_id": str(ELIGIBILITY_ID)},
        {
            "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
            "eligibility_id": str(ELIGIBILITY_ID),
        },
        {
            key: value
            for key, value in _orb_context().items()
            if key != "authority_special_offer_id"
        },
        _orb_context(authority_special_offer_id=str(uuid4())),
        _orb_context(source_authority="teacher_campaign"),
        _orb_context(eligibility_id="not-a-uuid"),
    ],
    ids=[
        "eligibility_only",
        "authority_and_eligibility",
        "four_fields",
        "other_offer",
        "other_source",
        "malformed_eligibility",
    ],
)
async def test_teacher_offer_with_partial_or_foreign_context_is_plain_teacher_checkout(
    monkeypatch,
    caplog,
    context,
) -> None:
    """Ignore partial or unrelated context when authorizing teacher offers."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)
    _forbid_own_window_lookup(monkeypatch)
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **context,
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    assert "intro_checkout_context_origin=teacher_offer_window_context_ignored" in (
        caplog.text
    )
    assert "own_open_window=false" in caplog.text


async def test_teacher_offer_window_lookup_failure_never_blocks_checkout(
    monkeypatch,
    caplog,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def broken_lookup(**kwargs):
        del kwargs
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        broken_lookup,
    )
    caplog.set_level(logging.INFO, logger=service.__name__)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    assert "intro_checkout_teacher_offer_window_lookup_failed type=RuntimeError" in (
        caplog.text
    )
    assert "own_open_window=unknown" in caplog.text



_FAMILY_COURSE_OWNED_MESSAGE = (
    "Du äger redan en kurs i den här kursfamiljen, så erbjudandet gäller inte "
    "längre för ditt konto. Du hittar dina kurser under Mina kurser."
)


def _ownership_refusal() -> (
    service.special_offer_checkout_service.SpecialOfferCheckoutError
):
    """Reject an introductory purchase when the learner already owns a paid family course."""
    return service.special_offer_checkout_service.SpecialOfferCheckoutError(
        service.intro_checkout_eligibility.ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED,
        status_code=409,
    )


def _assert_family_course_owned_refusal(error: Exception) -> None:
    # Return the admission error code with a learner-facing message.
    assert isinstance(error, service.IntroOfferFamilyCourseOwnedError)
    assert isinstance(error, service.SpecialOfferAdmissionError)
    assert error.status_code == 409
    assert error.error_code == "intro_completion_eligibility_family_course_owned"
    assert error.message == _FAMILY_COURSE_OWNED_MESSAGE


def _forbid_prepare_and_session(monkeypatch) -> None:
    async def fail_prepare(**kwargs):
        del kwargs
        raise AssertionError("the intent must not be prepared")

    def fail_session_create(**kwargs):
        del kwargs
        raise AssertionError("Stripe session must not be created")

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fail_prepare,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_session_create)


async def test_intro_offer_from_orb_is_refused_when_learner_owns_a_family_course(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    _forbid_prepare_and_session(monkeypatch)

    async def owns_family_course(**kwargs):
        captured["validate_intro_kwargs"] = kwargs
        raise _ownership_refusal()

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        owns_family_course,
    )

    with pytest.raises(service.IntroOfferFamilyCourseOwnedError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            **_orb_context(),
        )

    _assert_family_course_owned_refusal(exc.value)
    assert captured["validate_intro_kwargs"]["eligibility_id"] == str(ELIGIBILITY_ID)
    assert "order_kwargs" not in captured
    assert "session_kwargs" not in captured


async def test_intro_offer_from_email_link_is_refused_when_learner_owns_a_family_course(
    monkeypatch,
) -> None:
    """Resolve the window from an email link without context and enforce ownership during validation."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_prepare_and_session(monkeypatch)

    async def own_window_despite_ownership(**kwargs):
        captured["resolve_kwargs"] = kwargs
        return _own_open_window()

    async def owns_family_course(**kwargs):
        captured["validate_intro_kwargs"] = kwargs
        raise _ownership_refusal()

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        own_window_despite_ownership,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        owns_family_course,
    )

    with pytest.raises(service.IntroOfferFamilyCourseOwnedError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
        )

    _assert_family_course_owned_refusal(exc.value)
    assert captured["resolve_kwargs"] == {
        "user_id": str(BUYER_ID),
        "special_offer_id": str(OFFER_ID),
        "apply_ownership_suppression": False,
    }
    validate_kwargs = captured["validate_intro_kwargs"]
    assert validate_kwargs["eligibility_id"] == str(ELIGIBILITY_ID)
    assert validate_kwargs["course_group_id"] == str(COURSE_GROUP_ID)
    assert "order_kwargs" not in captured
    assert "session_kwargs" not in captured


async def test_intro_pending_reuse_is_refused_after_a_family_course_was_bought(
    monkeypatch,
) -> None:
    """Recheck a pending introductory order after the learner acquires a course."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    validate_calls = 0

    async def bought_between_checks(**kwargs):
        nonlocal validate_calls
        del kwargs
        validate_calls += 1
        if validate_calls == 2:
            raise _ownership_refusal()
        return _validated_intro_eligibility()

    async def fake_existing_order(**kwargs):
        metadata = {
            **kwargs["metadata"],
            "stripe_checkout_id": "cs_existing_intro",
            "stripe_checkout_url": "https://checkout.test/existing-intro",
        }
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_intro",
            "stripe_customer_id": None,
            "metadata": metadata,
        }

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        bought_between_checks,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )

    with pytest.raises(service.IntroOfferFamilyCourseOwnedError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            **_orb_context(),
        )

    _assert_family_course_owned_refusal(exc.value)
    assert validate_calls == 2
    assert "session_kwargs" not in captured


async def test_intro_pending_recovery_is_refused_after_a_family_course_was_bought(
    monkeypatch,
) -> None:
    """Repeat the ownership check when recovering a missing checkout link from Stripe."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    validate_calls = 0

    async def bought_between_checks(**kwargs):
        nonlocal validate_calls
        del kwargs
        validate_calls += 1
        if validate_calls == 2:
            raise _ownership_refusal()
        return _validated_intro_eligibility()

    async def fake_existing_order(**kwargs):
        # The session exists at Stripe but its link has yet to be stored locally.
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_intro",
            "stripe_customer_id": None,
            "metadata": {
                **kwargs["metadata"],
                "stripe_checkout_id": "cs_existing_intro",
            },
        }

    def fake_retrieve(session_id, **kwargs):
        del kwargs
        captured["retrieved_session_id"] = session_id
        return {
            "id": session_id,
            "status": "open",
            "url": "https://checkout.test/recovered-intro",
            "payment_intent": None,
        }

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        bought_between_checks,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_retrieve)

    with pytest.raises(service.IntroOfferFamilyCourseOwnedError) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            **_orb_context(),
        )

    _assert_family_course_owned_refusal(exc.value)
    # Recover the session from Stripe before rechecking eligibility.
    assert captured["retrieved_session_id"] == "cs_existing_intro"
    assert validate_calls == 2
    assert "session_kwargs" not in captured


async def test_intro_refusals_other_than_ownership_keep_their_code(
    monkeypatch,
) -> None:
    """Change only the ownership rejection message and preserve other validation outcomes."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_intro_offer(monkeypatch, captured)
    _forbid_own_window_lookup(monkeypatch)
    _forbid_prepare_and_session(monkeypatch)

    async def expired(**kwargs):
        del kwargs
        raise service.special_offer_checkout_service.SpecialOfferCheckoutError(
            service.intro_checkout_eligibility.ERROR_ELIGIBILITY_EXPIRED,
            status_code=409,
        )

    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        expired,
    )

    with pytest.raises(
        service.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=str(uuid4()),
            acquisition_intent_token="token",
            **_orb_context(),
        )

    assert not isinstance(exc.value, service.SpecialOfferAdmissionError)
    assert exc.value.error_code == (
        service.intro_checkout_eligibility.ERROR_ELIGIBILITY_EXPIRED
    )


async def test_teacher_offer_from_orb_never_reads_the_intro_ownership_check(
    monkeypatch,
) -> None:
    """Keep introductory eligibility checks separate from the teacher purchase path."""
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    _install_prepare(monkeypatch, captured)
    _forbid_intro_validation(monkeypatch)

    async def fail_ownership(**kwargs):
        del kwargs
        raise AssertionError("a teacher-authored offer never reads the intro check")

    async def suppressed_window(**kwargs):
        # Match Home by hiding the window when the buyer already owns a course.
        captured["resolve_kwargs"] = kwargs
        return None

    monkeypatch.setattr(
        service.intro_checkout_eligibility.repo,
        "read_intro_offer_ownership_suppression",
        fail_ownership,
    )
    monkeypatch.setattr(
        service.intro_checkout_eligibility,
        "resolve_own_open_window_authority",
        suppressed_window,
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=str(uuid4()),
        acquisition_intent_token="token",
        **_orb_context(),
    )

    assert response.session_id == "cs_acquisition"
    _assert_plain_teacher_checkout(captured)
    # Apply the same ownership restriction to the measurement lookup as to Home.
    assert "apply_ownership_suppression" not in captured["resolve_kwargs"]


async def test_public_share_pending_reuse_remains_unchanged(monkeypatch) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    original_intent_id = str(uuid4())
    new_intent_id = str(uuid4())

    async def fake_prepare(**kwargs):
        captured["prepare_kwargs"] = kwargs
        return acquisition_intent_service.PreparedAcquisitionIntent(
            row={"id": new_intent_id},
            metadata={"acquisition_intent_id": new_intent_id},
            bound_to_user=False,
        )

    async def fake_existing_order(**kwargs):
        captured["order_kwargs"] = kwargs
        metadata = {**kwargs["metadata"], "special_offer_composition": kwargs["composition"]}
        metadata.update(
            {
                "acquisition_intent_id": original_intent_id,
                "stripe_checkout_id": "cs_existing_public",
                "stripe_checkout_url": "https://checkout.test/existing-public",
            }
        )
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_public",
            "stripe_customer_id": "cus_acquisition",
            "metadata": metadata,
        }

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=new_intent_id,
        acquisition_intent_token="token",
    )

    assert response.url == "https://checkout.test/existing-public"
    assert response.session_id == "cs_existing_public"
    assert response.order_id == str(ORDER_ID)
    assert captured["prepare_kwargs"]["intent_id"] == new_intent_id
    assert (
        captured["order_kwargs"]["metadata"]["acquisition_intent_id"] == new_intent_id
    )
    assert "session_kwargs" not in captured
    assert "set_reference_kwargs" not in captured
    # The saved session was read at Stripe before it was handed out.
    assert captured["retrieved_session_ids"] == ["cs_existing_public"]
    mark_kwargs = captured["mark_checkout_started_kwargs"]
    assert mark_kwargs["order_id"] == ORDER_ID
    assert mark_kwargs["prepared"].row["id"] == new_intent_id
    assert captured["billing_logs"][-1]["step"] == "acquisition_intent_checkout_resumed"


async def test_reusable_checkout_attempt_allows_new_acquisition_intent(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    original_intent_id = str(uuid4())
    new_intent_id = str(uuid4())
    existing_attempt = {
        "id": ATTEMPT_ID,
        "order_id": str(ORDER_ID),
        "metadata": {
            "checkout_type": "special_offer_acquisition",
            "special_offer_id": str(OFFER_ID),
            "user_id": str(BUYER_ID),
            "price_id": "price_special",
            "membership_price_id": "price_membership_monthly",
            "acquisition_intent_id": original_intent_id,
        },
    }
    expected_metadata = {
        **existing_attempt["metadata"],
        "acquisition_intent_id": new_intent_id,
    }

    async def fake_active_attempt(**kwargs):
        captured["active_attempt_query"] = kwargs
        return existing_attempt

    async def fail_create_attempt(**kwargs):
        raise AssertionError("compatible active attempt must be reused")

    async def fail_attach_order(**kwargs):
        raise AssertionError("already attached active attempt must not be rebound")

    monkeypatch.setattr(
        service.checkout_attempts_repo,
        "get_active_compatible_attempt",
        fake_active_attempt,
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo,
        "create_attempt",
        fail_create_attempt,
    )
    monkeypatch.setattr(
        service.checkout_attempts_repo,
        "attach_order",
        fail_attach_order,
    )

    attempt = await service._create_or_reuse_checkout_attempt(
        user_id=str(BUYER_ID),
        email="buyer@example.test",
        customer_id="cus_acquisition",
        special_offer_id=str(OFFER_ID),
        order_id=str(ORDER_ID),
        provider_idempotency_key_hash="hash",
        metadata=expected_metadata,
    )

    assert attempt is existing_attempt
    assert captured["active_attempt_query"] == {
        "user_id": str(BUYER_ID),
        "product_key": f"special_offer:{OFFER_ID}:purchase",
        "interval": "month",
        "runtime_channel": "special_offer_acquisition",
    }


async def test_reusable_order_still_rejects_authority_mismatch(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    intent_id = str(uuid4())

    async def fake_prepare(**kwargs):
        del kwargs
        return acquisition_intent_service.PreparedAcquisitionIntent(
            row={"id": intent_id},
            metadata={"acquisition_intent_id": intent_id},
            bound_to_user=False,
        )

    async def fake_existing_order(**kwargs):
        metadata = {**kwargs["metadata"], "special_offer_composition": kwargs["composition"]}
        metadata.update(
            {
                "price_id": "price_other",
                "stripe_checkout_id": "cs_existing_public",
                "stripe_checkout_url": "https://checkout.test/existing-public",
            }
        )
        return {
            "id": ORDER_ID,
            "user_id": BUYER_ID,
            "special_offer_id": OFFER_ID,
            "order_type": "special_offer",
            "amount_cents": 19900,
            "currency": "sek",
            "status": "pending",
            "stripe_checkout_id": "cs_existing_public",
            "stripe_customer_id": "cus_acquisition",
            "metadata": metadata,
        }

    monkeypatch.setattr(
        service.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_existing_order,
    )

    with pytest.raises(
        service.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID, "email": "buyer@example.test"},
            acquisition_intent_id=intent_id,
            acquisition_intent_token="token",
        )

    assert exc.value.error_code == service.ACQUISITION_REUSE_CONFLICT
    assert exc.value.status_code == 409
    assert "session_kwargs" not in captured
