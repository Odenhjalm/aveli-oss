from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest

from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import special_offer_checkout_service as service

pytestmark = pytest.mark.anyio("asyncio")

BUYER_ID = UUID("00000000-0000-0000-0000-000000000111")
TEACHER_ID = UUID("00000000-0000-0000-0000-000000000222")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000333")
COURSE_ONE_ID = UUID("00000000-0000-0000-0000-000000000444")
COURSE_TWO_ID = UUID("00000000-0000-0000-0000-000000000555")
ORDER_ID = UUID("00000000-0000-0000-0000-000000000666")
STATE_HASH = "a" * 64


def _offer(**overrides) -> SpecialOfferRead:
    data = {
        "id": OFFER_ID,
        "teacher_id": TEACHER_ID,
        "price_amount_cents": 19900,
        "price_currency": "sek",
        "product_title": "Specialpaket",
        "product_description": "Tva kurser tillsammans.",
        "product_tagline": "Starta lugnt",
        "state_hash": STATE_HASH,
        "prepared_state_hash": STATE_HASH,
        "stripe_product_id": "prod_special",
        "active_stripe_price_id": "price_special",
        "sellable": True,
        "lifecycle_status": "active",
        "courses": [
            SpecialOfferCourse(course_id=COURSE_ONE_ID, position=1),
            SpecialOfferCourse(course_id=COURSE_TWO_ID, position=2),
        ],
    }
    data.update(overrides)
    return SpecialOfferRead(**data)


def _readiness(**overrides) -> dict[str, object]:
    data: dict[str, object] = {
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
        "active_output_id": "00000000-0000-0000-0000-000000000777",
        "active_media_asset_id": "00000000-0000-0000-0000-000000000888",
        "image_current": True,
        "checkout_ready": True,
        "checkout_available": False,
        "package_description_generation_id": "00000000-0000-0000-0000-000000000999",
        "product_description_ready": True,
        "product_surface_ready_for_discovery": True,
    }
    data.update(overrides)
    return data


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


def _install_authority(
    monkeypatch,
    *,
    offer: SpecialOfferRead | None = None,
    readiness: dict[str, object] | None = None,
    course_rows: list[dict[str, object]] | None = None,
) -> None:
    async def fake_load(*args, **kwargs):
        return (
            offer or _offer(),
            readiness or _readiness(),
            course_rows or _course_rows(),
        )

    monkeypatch.setattr(service, "_load_checkout_authority", fake_load)


def _install_stripe_context(monkeypatch) -> None:
    monkeypatch.setattr(
        service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        True,
    )
    # A real test-mode context: the account guard checks the mode
    # by enum identity and the sk_test_ prefix, and refused the former
    # SimpleNamespace before any Stripe call.
    monkeypatch.setattr(
        service.stripe_mode,
        "resolve_stripe_context",
        lambda: service.stripe_mode.StripeContext(
            secret_key="sk_test_special_offer",
            secret_source="unit_test",
            mode=service.stripe_mode.StripeMode.test,
        ),
    )


async def test_active_prepared_offer_can_create_checkout_session(monkeypatch) -> None:
    _install_authority(monkeypatch)
    _install_stripe_context(monkeypatch)
    captured: dict[str, object] = {}

    async def fake_customer(user):
        captured["customer_user"] = dict(user)
        return "cus_special"

    async def fake_get_or_create_order(**kwargs):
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
            "stripe_payment_intent": None,
            "stripe_customer_id": "cus_special",
            "metadata": kwargs["metadata"],
        }

    async def fake_set_reference(**kwargs):
        captured["set_reference_kwargs"] = kwargs
        return None

    def fake_session_create(**kwargs):
        captured["session_kwargs"] = kwargs
        return {"id": "cs_special", "url": "https://checkout.test/special"}

    monkeypatch.setattr(
        service.stripe_customers_service, "ensure_customer_id", fake_customer
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_get_or_create_order,
    )
    monkeypatch.setattr(
        service.repositories,
        "set_order_checkout_reference",
        fake_set_reference,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
    )

    assert response.url == "https://checkout.test/special"
    assert response.session_id == "cs_special"
    assert response.order_id == str(ORDER_ID)

    order_kwargs = captured["order_kwargs"]
    assert order_kwargs["user_id"] == str(BUYER_ID)
    assert order_kwargs["special_offer_id"] == str(OFFER_ID)
    assert order_kwargs["teacher_id"] == str(TEACHER_ID)
    assert order_kwargs["price_id"] == "price_special"
    assert order_kwargs["special_offer_state_hash"] == STATE_HASH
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

    session_kwargs = captured["session_kwargs"]
    assert session_kwargs["mode"] == "payment"
    assert session_kwargs["line_items"] == [{"price": "price_special", "quantity": 1}]
    assert session_kwargs["client_reference_id"] == str(ORDER_ID)
    metadata = session_kwargs["metadata"]
    assert metadata["checkout_type"] == "special_offer"
    assert metadata["order_id"] == str(ORDER_ID)
    assert metadata["special_offer_id"] == str(OFFER_ID)
    assert metadata["user_id"] == str(BUYER_ID)
    assert metadata["teacher_id"] == str(TEACHER_ID)
    assert metadata["state_hash"] == STATE_HASH
    assert metadata["prepared_state_hash"] == STATE_HASH
    assert metadata["course_count"] == "2"
    assert metadata["stripe_mode"] == "test"
    assert metadata["idempotency_key_authority"] == "checkout_order"

    set_reference_kwargs = captured["set_reference_kwargs"]
    assert set_reference_kwargs["order_id"] == ORDER_ID
    assert set_reference_kwargs["checkout_id"] == "cs_special"
    assert set_reference_kwargs["customer_id"] == "cus_special"


async def test_repeated_call_reuses_existing_pending_checkout_session(
    monkeypatch,
) -> None:
    _install_authority(monkeypatch)
    _install_stripe_context(monkeypatch)

    async def fake_customer(user):
        return "cus_special"

    async def fake_get_or_create_order(**kwargs):
        return {
            "id": ORDER_ID,
            "stripe_checkout_id": "cs_existing",
            "metadata": {
                "stripe_checkout_id": "cs_existing",
                "stripe_checkout_url": "https://checkout.test/existing",
            },
        }

    def fail_session_create(**kwargs):
        raise AssertionError(
            "reused pending order must not create another Stripe session"
        )

    async def fail_set_reference(**kwargs):
        raise AssertionError(
            "reused pending order must not rewrite checkout references"
        )

    retrieved: list[str] = []

    def fake_session_retrieve(session_id, **kwargs):
        retrieved.append(session_id)
        return {"id": session_id, "status": "open", "url": None}

    monkeypatch.setattr(
        service.stripe_customers_service, "ensure_customer_id", fake_customer
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_get_or_create_order,
    )
    monkeypatch.setattr(
        service.repositories,
        "set_order_checkout_reference",
        fail_set_reference,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_session_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_session_retrieve)

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID},
    )

    assert response.url == "https://checkout.test/existing"
    assert response.session_id == "cs_existing"
    assert response.order_id == str(ORDER_ID)
    # The saved session is handed out on Stripe's word that it is still open.
    assert retrieved == ["cs_existing"]


def _pending_order_with_saved_session() -> dict[str, object]:
    return {
        "id": ORDER_ID,
        "user_id": BUYER_ID,
        "special_offer_id": OFFER_ID,
        "order_type": "special_offer",
        "amount_cents": 19900,
        "currency": "sek",
        "status": "pending",
        "stripe_checkout_id": "cs_existing",
        "stripe_payment_intent": None,
        "stripe_customer_id": "cus_special",
        "metadata": {
            "stripe_checkout_id": "cs_existing",
            "stripe_checkout_url": "https://checkout.test/existing",
        },
    }


def _install_saved_session_world(monkeypatch, captured: dict[str, object]) -> None:
    _install_authority(monkeypatch)
    _install_stripe_context(monkeypatch)

    async def fake_customer(user):
        return "cus_special"

    async def fake_get_or_create_order(**kwargs):
        return _pending_order_with_saved_session()

    async def fake_set_reference(**kwargs):
        captured["set_reference_kwargs"] = kwargs
        return None

    def fake_session_create(**kwargs):
        captured["session_kwargs"] = kwargs
        return {"id": "cs_replacement", "url": "https://checkout.test/replacement"}

    monkeypatch.setattr(
        service.stripe_customers_service, "ensure_customer_id", fake_customer
    )
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_special_offer_checkout_order",
        fake_get_or_create_order,
    )
    monkeypatch.setattr(
        service.repositories, "set_order_checkout_reference", fake_set_reference
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)


async def test_expired_saved_session_is_replaced_on_the_same_order(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_saved_session_world(monkeypatch, captured)
    monkeypatch.setattr(
        'app.stripe_client_facade.checkout.Session.retrieve',
        lambda session_id, **kwargs: {"id": session_id, "status": "expired", "url": None},
    )

    response = await service.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID},
    )

    assert response.session_id == "cs_replacement"
    assert response.url == "https://checkout.test/replacement"
    assert response.order_id == str(ORDER_ID)
    session_kwargs = captured["session_kwargs"]
    assert session_kwargs["client_reference_id"] == str(ORDER_ID)
    unreplaced_key = service.derive_checkout_order_idempotency_key(
        stripe_mode="test",
        checkout_type="special_offer",
        order_id=ORDER_ID,
        logical_parts=[
            str(BUYER_ID),
            str(OFFER_ID),
            "price_special",
            19900,
            "sek",
            STATE_HASH,
            service._special_offer_snapshot_signature(
                service._snapshot_courses_for_offer(_offer(), _course_rows())
            ),
        ],
    )
    assert session_kwargs["idempotency_key"] != unreplaced_key
    patch = captured["set_reference_kwargs"]["metadata_patch"]
    assert patch["stripe_checkout_id"] == "cs_replacement"
    assert patch["replaced_stripe_checkout_id"] == "cs_existing"


async def test_completed_saved_session_means_payment_processing_never_a_new_one(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    _install_saved_session_world(monkeypatch, captured)
    monkeypatch.setattr(
        'app.stripe_client_facade.checkout.Session.retrieve',
        lambda session_id, **kwargs: {
            "id": session_id,
            "status": "complete",
            "payment_status": "paid",
            "url": None,
        },
    )

    with pytest.raises(service.SpecialOfferCheckoutError) as exc_info:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID},
        )

    assert exc_info.value.error_code == service.CHECKOUT_PAYMENT_PROCESSING
    assert exc_info.value.status_code == 409
    assert "session_kwargs" not in captured
    assert "set_reference_kwargs" not in captured


async def test_unreachable_stripe_refuses_the_saved_session_and_opens_nothing(
    monkeypatch,
) -> None:
    import stripe

    captured: dict[str, object] = {}
    _install_saved_session_world(monkeypatch, captured)

    def unreachable(session_id, **kwargs):
        raise stripe.error.APIConnectionError("synthetic outage")

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', unreachable)

    with pytest.raises(service.SpecialOfferCheckoutError) as exc_info:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID},
        )

    assert exc_info.value.error_code == service.CHECKOUT_SESSION_UNVERIFIED
    assert exc_info.value.status_code == 502
    assert "session_kwargs" not in captured
    assert "set_reference_kwargs" not in captured


@pytest.mark.parametrize(
    ("readiness_overrides", "expected_code"),
    [
        ({"lifecycle_status": "draft"}, service.OFFER_NOT_ACTIVE),
        ({"lifecycle_status": "prepared"}, service.OFFER_NOT_ACTIVE),
        ({"prepared_state_hash": "b" * 64}, service.OFFER_STATE_STALE),
        ({"active_stripe_price_id": None}, service.OFFER_MAPPING_MISSING),
        (
            {
                "package_description_generation_id": None,
                "product_description_ready": False,
            },
            service.PACKAGE_DESCRIPTION_NOT_CURRENT,
        ),
        ({"image_current": False}, service.IMAGE_NOT_CURRENT),
    ],
)
async def test_checkout_refuses_invalid_offer_state(
    monkeypatch,
    readiness_overrides,
    expected_code,
) -> None:
    _install_authority(monkeypatch, readiness=_readiness(**readiness_overrides))

    with pytest.raises(service.SpecialOfferCheckoutError) as exc_info:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID},
        )

    assert exc_info.value.error_code == expected_code
    assert exc_info.value.status_code == 409


async def test_checkout_refuses_unresolved_included_courses(monkeypatch) -> None:
    _install_authority(monkeypatch, course_rows=_course_rows()[:1])

    with pytest.raises(service.SpecialOfferCheckoutError) as exc_info:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID},
        )

    assert exc_info.value.error_code == service.INCLUDED_COURSES_NOT_READY


async def test_checkout_kill_switch_false_refuses_ready_offer(monkeypatch) -> None:
    _install_authority(monkeypatch)
    monkeypatch.setattr(
        service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        False,
    )

    with pytest.raises(service.SpecialOfferCheckoutError) as exc_info:
        await service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": BUYER_ID},
        )

    assert exc_info.value.error_code == service.COMMERCE_NOT_ENABLED
    assert exc_info.value.status_code == 409


def test_special_offer_checkout_session_creation_has_no_fulfillment_side_effects() -> (
    None
):
    source = Path("backend/app/services/special_offer_checkout_service.py").read_text(
        encoding="utf-8"
    )
    forbidden = (
        "mark_order_paid",
        "record_payment",
        "create_course_enrollment",
        "fulfill_bundle_order_snapshot",
        "handle_paid_checkout_order",
    )

    for token in forbidden:
        assert token not in source
