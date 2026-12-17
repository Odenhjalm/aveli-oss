from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.repositories import course_enrollments
from app.routes import stripe_webhooks
from app.services import membership_grant_service, subscription_service
from app.services import stripe_webhook_special_offer_service as service

pytestmark = pytest.mark.anyio("asyncio")


# TEACHER_SPECIAL_OFFER_FIXED_MODEL_IMPLEMENTATION_STEP_1_PRESERVATION_AND_RED
@pytest.mark.parametrize("field", ["status", "payment_status"])
@pytest.mark.parametrize("value", [None, ""], ids=["missing", "empty"])
async def test_fixed_model_r5_required_positive_payment_status(monkeypatch, field, value):
    from backend.tests.test_special_offer_fixed_model_transactions import _acquisition, _step3_session
    from app.repositories import payments

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    if value is None:
        session.pop(field)
    else:
        session[field] = value
    with pytest.raises(service.SpecialOfferCheckoutValidationError):
        await service.handle_checkout_session_completion(session, "checkout.session.completed")
    assert await payments.get_latest_payment_for_order(order["id"]) is None


@pytest.mark.parametrize("field,value", [("status", "open"), ("payment_status", "unpaid")])
async def test_fixed_model_r5_explicit_invalid_status_control(monkeypatch, field, value):
    order = _acquisition_order()
    calls, captured = _install_service_dependencies(monkeypatch, order=order)
    _install_membership_dependencies(monkeypatch, calls, captured, before=None)
    session = _form_2_session(mode="payment", **{field: value})
    with pytest.raises(service.SpecialOfferCheckoutValidationError):
        await service.handle_checkout_session_completion(
            session, "checkout.session.completed", conn=_FakeConn()
        )
    assert not captured.get("record_payment")

ORDER_ID = "00000000-0000-0000-0000-000000000010"
USER_ID = "00000000-0000-0000-0000-000000000020"
TEACHER_ID = "00000000-0000-0000-0000-000000000030"
OFFER_ID = "00000000-0000-0000-0000-000000000040"
COURSE_ONE_ID = "00000000-0000-0000-0000-000000000051"
COURSE_TWO_ID = "00000000-0000-0000-0000-000000000052"
CHECKOUT_ID = "cs_special_valid"
PAYMENT_INTENT = "pi_special_valid"
PRICE_ID = "price_special"
STATE_HASH = "a" * 64
SNAPSHOT_SIGNATURE = "b" * 64
ELIGIBILITY_ID = "00000000-0000-0000-0000-000000000080"


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def _order(**overrides) -> dict[str, object]:
    data: dict[str, object] = {
        "id": ORDER_ID,
        "user_id": USER_ID,
        "course_id": None,
        "bundle_id": None,
        "special_offer_id": OFFER_ID,
        "order_type": "special_offer",
        "amount_cents": 19900,
        "currency": "sek",
        "status": "pending",
        "stripe_checkout_id": CHECKOUT_ID,
        "stripe_payment_intent": None,
        "stripe_subscription_id": None,
        "stripe_customer_id": "cus_special",
        "metadata": {
            "checkout_type": "special_offer",
            "special_offer_id": OFFER_ID,
            "user_id": USER_ID,
            "teacher_id": TEACHER_ID,
            "price_id": PRICE_ID,
            "state_hash": STATE_HASH,
            "prepared_state_hash": STATE_HASH,
            "snapshot_signature": SNAPSHOT_SIGNATURE,
            "course_count": "2",
            "stripe_mode": "test",
            "idempotency_key_authority": "checkout_order",
            "product_key": f"special_offer:{OFFER_ID}:purchase",
        },
    }
    data.update(overrides)
    return data


def _session(**overrides) -> dict[str, object]:
    metadata = dict(_order()["metadata"])
    metadata.update(overrides.pop("metadata", {}))
    data: dict[str, object] = {
        "id": CHECKOUT_ID,
        "client_reference_id": ORDER_ID,
        "metadata": metadata,
        "payment_intent": PAYMENT_INTENT,
        "amount_total": 19900,
        "currency": "sek",
        "status": "complete",
        "payment_status": "paid",
        "customer": "cus_special",
    }
    data.update(overrides)
    return data


def _snapshot_rows() -> list[dict[str, object]]:
    return [
        {
            "id": "00000000-0000-0000-0000-000000000061",
            "order_id": ORDER_ID,
            "special_offer_id": OFFER_ID,
            "course_id": COURSE_ONE_ID,
            "teacher_id": TEACHER_ID,
            "course_title": "Kurs ett",
            "position": 1,
            "special_offer_state_hash": STATE_HASH,
            "snapshot_signature": SNAPSHOT_SIGNATURE,
        },
        {
            "id": "00000000-0000-0000-0000-000000000062",
            "order_id": ORDER_ID,
            "special_offer_id": OFFER_ID,
            "course_id": COURSE_TWO_ID,
            "teacher_id": TEACHER_ID,
            "course_title": "Kurs tva",
            "position": 2,
            "special_offer_state_hash": STATE_HASH,
            "snapshot_signature": SNAPSHOT_SIGNATURE,
        },
    ]


def _intro_eligibility_metadata(
    *,
    ends_at: datetime,
    validation_at: datetime,
) -> dict[str, str]:
    return {
        "source_authority": service.intro_checkout_eligibility.SOURCE_AUTHORITY,
        "eligibility_id": ELIGIBILITY_ID,
        "eligibility_state": "active",
        "eligibility_action_status": "unavailable",
        "eligibility_started_at": "2026-06-05T12:00:00+00:00",
        "eligibility_ends_at": ends_at.isoformat(),
        "eligibility_validation_timestamp": validation_at.isoformat(),
        "eligibility_user_id": USER_ID,
        "eligibility_special_offer_id": OFFER_ID,
        "offer_config_id": "intro_completion_offer_v1",
        "eligibility_offer_config_id": "intro_completion_offer_v1",
        "eligibility_campaign_id": "intro-completion-v1",
        "campaign_id": "intro-completion-v1",
    }


def _install_service_dependencies(
    monkeypatch,
    *,
    order: dict[str, object] | None = None,
    locked_order: dict[str, object] | None = None,
    snapshot_rows: list[dict[str, object]] | None = None,
    existing_payment: dict[str, object] | None = None,
) -> tuple[list[str], dict[str, object]]:
    base_order = order or _order()
    call_order: list[str] = []
    captured: dict[str, object] = {}

    async def fake_queue_welcome(**kwargs):
        assert "fulfill_snapshot" in call_order
        assert kwargs["conn"].commits == 0
        captured.setdefault("welcome_emails", []).append(kwargs)

    monkeypatch.setattr(service.welcome_email_service, "queue_welcome_email", fake_queue_welcome)

    async def fake_prepare_order_scope(**kwargs):
        captured["prepared_order_scope"] = kwargs

    monkeypatch.setattr(course_enrollments, "prepare_order_enrollment_mutation", fake_prepare_order_scope)

    async def fake_get_order_by_checkout_id(checkout_id, *, conn=None):
        call_order.append("resolve_by_checkout")
        captured["resolve_by_checkout"] = {"checkout_id": checkout_id, "conn": conn}
        return base_order

    async def fake_get_order(order_id, *, conn=None):
        call_order.append("resolve_by_order")
        captured["resolve_by_order"] = {"order_id": order_id, "conn": conn}
        return base_order

    async def fake_get_order_for_update(order_id, *, conn):
        call_order.append("lock_order")
        captured["lock_order"] = {"order_id": order_id, "conn": conn}
        return locked_order or base_order

    async def fake_list_snapshot(order_id, *, conn=None):
        call_order.append("list_snapshot")
        captured.setdefault("snapshot_conns", []).append(conn)
        return snapshot_rows if snapshot_rows is not None else _snapshot_rows()

    async def fake_get_payment(order_id, provider_reference, *, status=None, conn=None):
        call_order.append("lookup_payment")
        captured["lookup_payment"] = {
            "order_id": order_id,
            "provider_reference": provider_reference,
            "status": status,
            "conn": conn,
        }
        return existing_payment

    async def fake_mark_order_paid(order_id, **kwargs):
        call_order.append("mark_order_paid")
        captured["mark_order_paid"] = {"order_id": order_id, **kwargs}
        return {
            **base_order,
            "status": "paid",
            "stripe_payment_intent": kwargs.get("payment_intent"),
        }

    async def fake_record_payment(**kwargs):
        call_order.append("record_payment")
        captured.setdefault("record_payment", []).append(kwargs)
        return {"id": "payment_special", **kwargs}

    async def fake_fulfill_snapshot(**kwargs):
        call_order.append("fulfill_snapshot")
        captured["fulfill_snapshot"] = kwargs
        return {
            "enrollments": [
                {"course_id": COURSE_ONE_ID, "source": "purchase"},
                {"course_id": COURSE_TWO_ID, "source": "purchase"},
            ],
            "created_count": 2,
            "existing_count": 0,
        }

    monkeypatch.setattr(
        service.orders_repo,
        "get_order_by_checkout_id",
        fake_get_order_by_checkout_id,
    )
    monkeypatch.setattr(service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        service.orders_repo, "get_order_for_update", fake_get_order_for_update
    )
    monkeypatch.setattr(
        service.orders_repo,
        "list_special_offer_order_courses",
        fake_list_snapshot,
    )
    monkeypatch.setattr(
        service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment,
    )
    monkeypatch.setattr(service.payments_repo, "mark_order_paid", fake_mark_order_paid)
    monkeypatch.setattr(service.payments_repo, "record_payment", fake_record_payment)
    monkeypatch.setattr(
        service.course_enrollments,
        "fulfill_special_offer_order_snapshot",
        fake_fulfill_snapshot,
    )
    return call_order, captured


@pytest.mark.parametrize(
    "payload",
    [
        {"metadata": {"checkout_type": "special_offer"}},
        {"metadata": {"product_key": f"special_offer:{OFFER_ID}:purchase"}},
    ],
)
async def test_special_offer_webhook_metadata_is_detected(payload) -> None:
    assert service.is_special_offer_checkout_session(payload) is True


@pytest.mark.parametrize(
    "payload",
    [
        {"metadata": {"checkout_type": "course"}},
        {"metadata": {"checkout_type": "bundle"}},
        {"metadata": {"checkout_type": "membership"}},
        {"mode": "subscription", "metadata": {}},
        {"metadata": {"product_key": f"course:{OFFER_ID}:purchase"}},
        {"metadata": {"product_key": f"bundle:{OFFER_ID}:purchase"}},
    ],
)
async def test_existing_webhook_metadata_is_not_misclassified(payload) -> None:
    assert service.is_special_offer_checkout_session(payload) is False


@pytest.mark.parametrize(
    "event_type",
    ["checkout.session.completed", "checkout.session.async_payment_succeeded"],
)
async def test_special_offer_session_settles_pending_order(
    monkeypatch,
    event_type,
) -> None:
    call_order, captured = _install_service_dependencies(monkeypatch)
    conn = _FakeConn()

    result = await service.handle_checkout_session_completion(
        _session(),
        event_type,
        stripe_event_id="evt_special",
        conn=conn,
    )

    assert result == {
        "status": service.FULFILLED,
        "order_id": ORDER_ID,
        "created_count": 2,
        "existing_count": 0,
    }
    assert call_order == [
        "resolve_by_checkout",
        "list_snapshot",
        "lock_order",
        "list_snapshot",
        "lookup_payment",
        "mark_order_paid",
        "record_payment",
        "fulfill_snapshot",
    ]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert captured["welcome_emails"] == [{
        "user_id": USER_ID,
        "variant": "course",
        "order_id": ORDER_ID,
        "course_ids": (COURSE_ONE_ID, COURSE_TWO_ID),
        "conn": conn,
    }]
    assert captured["mark_order_paid"]["order_id"] == ORDER_ID
    assert captured["mark_order_paid"]["payment_intent"] == PAYMENT_INTENT
    assert captured["mark_order_paid"]["checkout_id"] == CHECKOUT_ID
    payment = captured["record_payment"][0]
    assert payment["order_id"] == ORDER_ID
    assert payment["provider_reference"] == PAYMENT_INTENT
    assert payment["amount_cents"] == 19900
    assert payment["currency"] == "sek"
    assert payment["metadata"]["price_id"] == PRICE_ID
    assert payment["metadata"]["special_offer_id"] == OFFER_ID
    assert captured["fulfill_snapshot"] == {
        "order_id": ORDER_ID,
        "user_id": USER_ID,
        "special_offer_id": OFFER_ID,
        "conn": conn,
    }


async def test_legacy_subscription_acquisition_session_still_settles_membership_and_package(
    monkeypatch,
) -> None:
    """Accept legacy sessions created in subscription mode."""
    acquisition_intent_id = "00000000-0000-0000-0000-000000000070"
    subscription_id = "sub_special_acquisition"
    metadata = {
        **_order()["metadata"],
        "checkout_type": "special_offer_acquisition",
        "membership_flow": "special_offer_acquisition",
        "membership_price_id": "price_membership_monthly",
        "membership_trial_days": "30",
        "acquisition_intent_id": acquisition_intent_id,
    }
    acquisition_order = _order(metadata=metadata)
    call_order, captured = _install_service_dependencies(
        monkeypatch,
        order=acquisition_order,
        locked_order=acquisition_order,
    )
    conn = _FakeConn()

    async def fake_upsert_membership(user_id, **kwargs):
        call_order.append("upsert_membership")
        captured["upsert_membership"] = {"user_id": user_id, **kwargs}
        return {
            "membership_id": "membership_special",
            "user_id": user_id,
            "status": kwargs["status"],
        }

    async def fake_billing_log(**kwargs):
        call_order.append(f"billing_log:{kwargs['step']}")
        captured.setdefault("billing_logs", []).append(kwargs)

    async def fake_sync_onboarding(user_id):
        call_order.append("sync_onboarding")
        captured["sync_onboarding_user_id"] = user_id

    async def fake_mark_membership_active(**kwargs):
        call_order.append("mark_intent_membership_active")
        captured["mark_membership_active"] = kwargs

    monkeypatch.setattr(
        service.memberships_repo, "upsert_membership_record", fake_upsert_membership
    )
    monkeypatch.setattr(
        service.membership_support_repo, "insert_billing_log", fake_billing_log
    )
    monkeypatch.setattr(service, "sync_onboarding_state", fake_sync_onboarding)
    monkeypatch.setattr(
        service.acquisition_intent_service,
        "mark_membership_active_by_order",
        fake_mark_membership_active,
    )

    result = await service.handle_checkout_session_completion(
        _session(
            metadata=metadata,
            payment_intent=None,
            subscription=subscription_id,
            created=1_700_000_000,
            subscription_details={"trial_end": 1_702_592_000},
        ),
        "checkout.session.completed",
        stripe_event_id="evt_special_acquisition",
        conn=conn,
    )

    assert result == {
        "status": service.FULFILLED,
        "order_id": ORDER_ID,
        "created_count": 2,
        "existing_count": 0,
    }
    assert call_order == [
        "resolve_by_checkout",
        "list_snapshot",
        "lock_order",
        "list_snapshot",
        "lookup_payment",
        "mark_order_paid",
        "record_payment",
        "upsert_membership",
        "billing_log:acquisition_intent_membership_granted",
        "fulfill_snapshot",
        "billing_log:acquisition_intent_package_granted",
        "sync_onboarding",
        "mark_intent_membership_active",
    ]
    payment = captured["record_payment"][0]
    assert payment["provider_reference"] == CHECKOUT_ID
    assert captured["mark_order_paid"]["subscription_id"] == subscription_id
    membership = captured["upsert_membership"]
    assert membership["user_id"] == USER_ID
    assert membership["status"] == "active"
    assert membership["source"] == "purchase"
    assert membership["provider"] == "stripe"
    assert membership["provider_subscription_id"] == subscription_id
    assert membership["expires_at"] == datetime.fromtimestamp(
        1_702_592_000,
        tz=timezone.utc,
    )
    assert captured["fulfill_snapshot"]["order_id"] == ORDER_ID
    assert captured["mark_membership_active"] == {
        "order_id": ORDER_ID,
        "user_id": USER_ID,
    }
    assert conn.commits == 1
    assert conn.rollbacks == 0


async def test_intro_completion_special_offer_settlement_consumes_eligibility(
    monkeypatch,
) -> None:
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    metadata = {
        **_order()["metadata"],
        **_intro_eligibility_metadata(
            ends_at=ends_at,
            validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        ),
    }
    intro_order = _order(
        metadata=metadata,
        created_at=datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc),
    )
    call_order, captured = _install_service_dependencies(
        monkeypatch,
        order=intro_order,
        locked_order=intro_order,
    )
    conn = _FakeConn()

    async def fake_consume_eligibility_for_order(**kwargs):
        call_order.append("consume_eligibility")
        captured["consume_eligibility"] = kwargs
        return (
            {
                "id": kwargs["eligibility_id"],
                "state": "consumed",
                "consumed_order_id": kwargs["order_id"],
            },
            True,
        )

    monkeypatch.setattr(
        service.intro_checkout_eligibility.repo,
        "consume_eligibility_for_order",
        fake_consume_eligibility_for_order,
    )

    result = await service.handle_checkout_session_completion(
        _session(
            metadata=metadata,
            created=int(
                datetime(2026, 6, 5, 12, 2, tzinfo=timezone.utc).timestamp()
            ),
        ),
        "checkout.session.completed",
        conn=conn,
    )

    assert result["status"] == service.FULFILLED
    assert call_order == [
        "resolve_by_checkout",
        "list_snapshot",
        "lock_order",
        "list_snapshot",
        "lookup_payment",
        "mark_order_paid",
        "record_payment",
        "consume_eligibility",
        "fulfill_snapshot",
    ]
    assert captured["consume_eligibility"]["eligibility_id"] == ELIGIBILITY_ID
    assert captured["consume_eligibility"]["order_id"] == ORDER_ID
    payment = captured["record_payment"][0]
    assert payment["metadata"]["source_authority"] == (
        service.intro_checkout_eligibility.SOURCE_AUTHORITY
    )
    assert payment["metadata"]["eligibility_id"] == ELIGIBILITY_ID
    assert conn.commits == 1
    assert conn.rollbacks == 0


async def test_intro_completion_payment_after_expiry_uses_pre_expiry_evidence(
    monkeypatch,
) -> None:
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    metadata = {
        **_order()["metadata"],
        **_intro_eligibility_metadata(
            ends_at=ends_at,
            validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        ),
    }
    intro_order = _order(
        metadata=metadata,
        created_at=datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc),
    )
    call_order, captured = _install_service_dependencies(
        monkeypatch,
        order=intro_order,
        locked_order=intro_order,
    )
    conn = _FakeConn()

    async def fake_consume_eligibility_for_order(**kwargs):
        call_order.append("consume_eligibility")
        captured["consume_eligibility"] = kwargs
        return (
            {
                "id": kwargs["eligibility_id"],
                "state": "consumed",
                "consumed_order_id": kwargs["order_id"],
            },
            True,
        )

    monkeypatch.setattr(
        service.intro_checkout_eligibility.repo,
        "consume_eligibility_for_order",
        fake_consume_eligibility_for_order,
    )

    result = await service.handle_checkout_session_completion(
        _session(
            metadata=metadata,
            created=int(
                datetime(2026, 6, 12, 11, 59, tzinfo=timezone.utc).timestamp()
            ),
        ),
        "checkout.session.async_payment_succeeded",
        conn=conn,
    )

    assert result["status"] == service.FULFILLED
    assert "consume_eligibility" in call_order
    assert conn.commits == 1


async def test_intro_completion_webhook_rejects_missing_eligibility_evidence(
    monkeypatch,
) -> None:
    metadata = {
        **_order()["metadata"],
        **_intro_eligibility_metadata(
            ends_at=datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
            validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        ),
    }
    intro_order = _order(
        metadata=metadata,
        created_at=datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc),
    )
    _install_service_dependencies(
        monkeypatch,
        order=intro_order,
        locked_order=intro_order,
    )

    with pytest.raises(
        service.SpecialOfferCheckoutValidationError,
        match="saknar behörighetsunderlag",
    ):
        await service.handle_checkout_session_completion(
            _session(
                metadata=_order()["metadata"],
                created=int(
                    datetime(2026, 6, 5, 12, 2, tzinfo=timezone.utc).timestamp()
                ),
            ),
            "checkout.session.completed",
            conn=_FakeConn(),
        )


async def test_intro_completion_webhook_rejects_late_session_creation(
    monkeypatch,
) -> None:
    ends_at = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
    metadata = {
        **_order()["metadata"],
        **_intro_eligibility_metadata(
            ends_at=ends_at,
            validation_at=datetime(2026, 6, 5, 12, tzinfo=timezone.utc),
        ),
    }
    intro_order = _order(
        metadata=metadata,
        created_at=datetime(2026, 6, 5, 12, 1, tzinfo=timezone.utc),
    )
    _install_service_dependencies(
        monkeypatch,
        order=intro_order,
        locked_order=intro_order,
    )

    with pytest.raises(
        service.SpecialOfferCheckoutValidationError,
        match="skapades efter giltighetstiden",
    ):
        await service.handle_checkout_session_completion(
            _session(
                metadata=metadata,
                created=int((ends_at + timedelta(seconds=1)).timestamp()),
            ),
            "checkout.session.completed",
            conn=_FakeConn(),
        )


def test_acquisition_checkout_is_not_classified_as_ordinary_membership() -> None:
    payload = {
        "mode": "subscription",
        "metadata": {"checkout_type": "special_offer_acquisition"},
    }

    assert service.is_special_offer_checkout_session(payload) is True
    assert subscription_service.is_membership_checkout_session(payload) is False


@pytest.mark.parametrize(
    ("session_overrides", "message"),
    [
        (
            {"metadata": {"user_id": "00000000-0000-0000-0000-000000000999"}},
            "Checkout-sessionens användare matchar inte ordern",
        ),
        (
            {"metadata": {"price_id": "price_wrong"}},
            "Checkout-sessionens pris matchar inte ordern",
        ),
        (
            {"metadata": {"state_hash": "c" * 64}},
            "Checkout-sessionens state_hash matchar inte ordern",
        ),
        (
            {"amount_total": 19000},
            "Checkout-sessionens belopp matchar inte ordern",
        ),
        (
            {"currency": "eur"},
            "Checkout-sessionens valuta matchar inte ordern",
        ),
    ],
)
async def test_special_offer_session_metadata_or_amount_mismatch_is_refused(
    monkeypatch,
    session_overrides,
    message,
) -> None:
    _install_service_dependencies(monkeypatch)
    conn = _FakeConn()

    with pytest.raises(service.SpecialOfferCheckoutValidationError, match=message):
        await service.handle_checkout_session_completion(
            _session(**session_overrides),
            "checkout.session.completed",
            conn=conn,
        )

    assert conn.commits == 0
    assert conn.rollbacks == 0


async def test_special_offer_session_wrong_order_type_refused(monkeypatch) -> None:
    _install_service_dependencies(monkeypatch, order=_order(order_type="bundle"))

    with pytest.raises(
        service.SpecialOfferCheckoutValidationError,
        match="Special Offer-köpets ordertyp är ogiltig",
    ):
        await service.handle_checkout_session_completion(
            _session(),
            "checkout.session.completed",
            conn=_FakeConn(),
        )


async def test_special_offer_session_missing_snapshot_refused(monkeypatch) -> None:
    _install_service_dependencies(monkeypatch, snapshot_rows=[])

    with pytest.raises(
        service.SpecialOfferCheckoutValidationError,
        match="Special Offer-ordern saknar giltig kurssnapshot",
    ):
        await service.handle_checkout_session_completion(
            _session(),
            "checkout.session.completed",
            conn=_FakeConn(),
        )


async def test_paid_special_offer_replay_does_not_duplicate_payment(
    monkeypatch,
) -> None:
    paid_order = _order(status="paid", stripe_payment_intent=PAYMENT_INTENT)
    call_order, captured = _install_service_dependencies(
        monkeypatch,
        order=paid_order,
        existing_payment={"id": "payment_existing"},
    )
    conn = _FakeConn()

    result = await service.handle_checkout_session_completion(
        _session(),
        "checkout.session.completed",
        conn=conn,
    )

    assert result["status"] == service.FULFILLED
    assert "mark_order_paid" not in call_order
    assert "record_payment" not in call_order
    assert call_order[-1] == "fulfill_snapshot"
    assert captured["fulfill_snapshot"]["conn"] is conn
    assert conn.commits == 1
    assert captured.get("welcome_emails", []) == []


async def test_paid_special_offer_replay_repairs_missing_payment_record(
    monkeypatch,
) -> None:
    paid_order = _order(status="paid", stripe_payment_intent=PAYMENT_INTENT)
    call_order, captured = _install_service_dependencies(
        monkeypatch,
        order=paid_order,
        existing_payment=None,
    )
    conn = _FakeConn()

    await service.handle_checkout_session_completion(
        _session(),
        "checkout.session.completed",
        conn=conn,
    )

    assert "mark_order_paid" not in call_order
    payment = captured["record_payment"][0]
    assert payment["metadata"]["repair"] == "missing_payment_record"
    assert payment["provider_reference"] == PAYMENT_INTENT
    assert conn.commits == 1
    assert captured.get("welcome_emails", []) == []


async def test_special_offer_webhook_branch_exits_before_generic_settlement(
    async_client,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        stripe_webhooks.stripe_mode, "resolve_stripe_context", lambda: object()
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode,
        "resolve_webhook_secret",
        lambda kind, context: ("whsec_test", "default"),
    )

    def fake_construct_event(**kwargs):
        return {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": CHECKOUT_ID,
                    "metadata": {"checkout_type": "special_offer"},
                }
            },
        }

    async def fake_special_offer_handler(
        payload,
        event_type,
        *,
        stripe_event_id=None,
        conn=None,
    ):
        captured["payload"] = payload
        captured["event_type"] = event_type
        captured["stripe_event_id"] = stripe_event_id
        captured["conn"] = conn
        return {"status": service.FULFILLED}

    async def fail_generic_settlement(*args, **kwargs):
        raise AssertionError("Special Offer webhook must not reach generic settlement")

    monkeypatch.setattr(
        stripe_webhooks.stripe.Webhook, "construct_event", fake_construct_event
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_special_offer_service,
        "handle_checkout_session_completion",
        fake_special_offer_handler,
    )
    monkeypatch.setattr(
        stripe_webhooks,
        "_handle_checkout_session_completion",
        fail_generic_settlement,
    )

    response = await async_client.post(
        "/api/stripe/webhook",
        content=b"{}",
        headers={"stripe-signature": "signature"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert captured["event_type"] == "checkout.session.completed"
    assert captured["stripe_event_id"] is None
    assert captured["payload"] == {
        "id": CHECKOUT_ID,
        "metadata": {"checkout_type": "special_offer"},
    }


def test_special_offer_webhook_does_not_use_invitation_grants() -> None:
    source = Path(
        "backend/app/services/stripe_webhook_special_offer_service.py"
    ).read_text(encoding="utf-8")
    enrollment_source = Path(
        "backend/app/repositories/course_enrollments.py"
    ).read_text(encoding="utf-8")

    assert "invitation" not in source.lower()
    assert "invitation" not in enrollment_source.lower()


class _SpecialOfferCursor:
    def __init__(self, *, order, snapshot_rows, existing_courses=None) -> None:
        self.order = order
        self.snapshot_rows = snapshot_rows
        self.existing_courses = set(existing_courses or [])
        self.enrollment_calls = 0
        self.queries: list[str] = []
        self._last_kind: str | None = None
        self._last_course_id: str | None = None

    async def execute(self, query, params=()):
        self.queries.append(str(query))
        normalized = " ".join(str(query).lower().split())
        if "from app.orders" in normalized:
            self._last_kind = "order"
            return
        if "from app.special_offer_order_courses" in normalized:
            self._last_kind = "snapshot"
            return
        if "from app.course_enrollments as ce" in normalized:
            self._last_kind = "existing"
            self._last_course_id = str(params[1])
            return
        if "canonical_create_course_enrollment" in normalized:
            self._last_kind = "enrollment"
            self._last_course_id = str(params[2])
            self.enrollment_calls += 1
            return
        if "prepare_course_achievement_mutation" in normalized:
            self._last_kind = "passive_preparation"
            return
        self._last_kind = "other"

    async def fetchone(self):
        if self._last_kind == "passive_preparation":
            return (None,)
        if self._last_kind == "order":
            return self.order
        if (
            self._last_kind == "existing"
            and self._last_course_id in self.existing_courses
        ):
            return {
                "id": f"existing-{self._last_course_id}",
                "user_id": USER_ID,
                "course_id": self._last_course_id,
                "source": "purchase",
            }
        if self._last_kind == "enrollment":
            return {
                "id": f"enrollment-{self._last_course_id}",
                "user_id": USER_ID,
                "course_id": self._last_course_id,
                "source": "purchase",
            }
        return None

    async def fetchall(self):
        if self._last_kind == "snapshot":
            return self.snapshot_rows
        return []


class _CursorContext:
    def __init__(self, cursor) -> None:
        self.cursor = cursor

    async def __aenter__(self):
        return self.cursor

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _SpecialOfferConnection(_FakeConn):
    def __init__(self, cursor) -> None:
        super().__init__()
        self.cursor_instance = cursor

    def cursor(self, **kwargs):  # noqa: ARG002
        return _CursorContext(self.cursor_instance)

    async def execute(self, query, params=()):
        await self.cursor_instance.execute(query, params)
        return self.cursor_instance


class _PoolContext:
    def __init__(self, conn) -> None:
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Pool:
    def __init__(self, conn) -> None:
        self.conn = conn

    def connection(self):
        return _PoolContext(self.conn)


async def test_special_offer_snapshot_fulfillment_creates_purchase_enrollments(
    monkeypatch,
) -> None:
    cursor = _SpecialOfferCursor(
        order=_order(status="paid"),
        snapshot_rows=_snapshot_rows(),
        existing_courses={COURSE_ONE_ID},
    )
    conn = _SpecialOfferConnection(cursor)
    monkeypatch.setattr(course_enrollments, "pool", _Pool(conn))

    result = await course_enrollments.fulfill_special_offer_order_snapshot(
        order_id=ORDER_ID,
        user_id=USER_ID,
        special_offer_id=OFFER_ID,
    )

    assert result["created_count"] == 1
    assert result["existing_count"] == 1
    assert [row["course_id"] for row in result["enrollments"]] == [
        COURSE_ONE_ID,
        COURSE_TWO_ID,
    ]
    assert cursor.enrollment_calls == 2
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert all("invitation" not in query.lower() for query in cursor.queries)


# ----------------------------------------------------------------- Form 2

ACQUISITION_INTENT_ID = "00000000-0000-0000-0000-000000000070"
SESSION_CREATED = 1_700_000_000
CREATED_AT = datetime.fromtimestamp(SESSION_CREATED, tz=timezone.utc)
MONTH = timedelta(days=30)


def _acquisition_metadata() -> dict[str, str]:
    return {
        **_order()["metadata"],
        "checkout_type": "special_offer_acquisition",
        "membership_flow": "special_offer_acquisition",
        "membership_period_days": "30",
        "acquisition_intent_id": ACQUISITION_INTENT_ID,
    }


def _form_2_session(**overrides) -> dict[str, object]:
    """Represent a payment-mode session with a PaymentIntent and no subscription."""
    fields: dict[str, object] = {
        "metadata": _acquisition_metadata(),
        "payment_intent": PAYMENT_INTENT,
        "created": SESSION_CREATED,
    }
    fields.update(overrides)
    return _session(**fields)


def _install_membership_dependencies(
    monkeypatch,
    call_order: list[str],
    captured: dict[str, object],
    *,
    before: dict[str, object] | None,
    duplicate: bool = False,
) -> None:
    async def fake_get_for_update(user_id, *, conn):
        call_order.append("lock_membership")
        return dict(before) if before else None

    async def fake_has_grant(*, user_id, source, identity, conn):
        call_order.append("delivery_check")
        captured["delivery_check"] = {"user_id": user_id, "source": source, "identity": identity}
        return duplicate

    async def fake_upsert_membership(user_id, **kwargs):
        call_order.append("upsert_membership")
        captured["upsert_membership"] = {"user_id": user_id, **kwargs}
        return {
            "membership_id": "membership_special",
            "user_id": user_id,
            "status": kwargs["status"],
            "expires_at": kwargs["expires_at"],
        }

    async def fake_billing_log(**kwargs):
        call_order.append(f"billing_log:{kwargs['step']}")
        captured.setdefault("billing_logs", []).append(kwargs)

    async def fake_sync_onboarding(user_id):
        call_order.append("sync_onboarding")

    async def fake_mark_membership_active(**kwargs):
        call_order.append("mark_intent_membership_active")

    async def fake_defer(user_id, until, *, membership_before_grant=None):
        call_order.append("defer_billing")
        captured["defer_billing"] = {
            "user_id": user_id,
            "until": until,
            "membership_before_grant": membership_before_grant,
        }
        return "sub_deferred"

    monkeypatch.setattr(
        service.memberships_repo, "get_membership_for_update", fake_get_for_update
    )
    monkeypatch.setattr(
        service.membership_support_repo, "has_membership_grant", fake_has_grant
    )
    monkeypatch.setattr(
        service.memberships_repo, "upsert_membership_record", fake_upsert_membership
    )
    monkeypatch.setattr(
        service.membership_support_repo, "insert_billing_log", fake_billing_log
    )
    monkeypatch.setattr(service, "sync_onboarding_state", fake_sync_onboarding)
    monkeypatch.setattr(
        service.acquisition_intent_service,
        "mark_membership_active_by_order",
        fake_mark_membership_active,
    )
    monkeypatch.setattr(
        subscription_service, "defer_membership_billing_until", fake_defer
    )
    # Fix the clock at session creation to calculate additional time.
    monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: CREATED_AT)


def _acquisition_order() -> dict[str, object]:
    return _order(metadata=_acquisition_metadata())


def _membership_log(captured: dict[str, object]) -> dict[str, object]:
    return next(
        log for log in captured["billing_logs"]
        if log["step"] == service.ACQUISITION_MEMBERSHIP_GRANT_STEP
    )


async def test_paketet_i_betalningslage_ger_en_betalning_och_ingen_prenumeration(
    monkeypatch,
) -> None:
    """Complete a payment-mode session without a subscription."""
    order = _acquisition_order()
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(monkeypatch, call_order, captured, before=None)
    conn = _FakeConn()

    result = await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=conn
    )

    assert result["status"] == service.FULFILLED
    assert captured["mark_order_paid"]["subscription_id"] is None
    assert captured["mark_order_paid"]["payment_intent"] == PAYMENT_INTENT
    assert captured["record_payment"][0]["provider_reference"] == PAYMENT_INTENT
    assert len(captured["record_payment"]) == 1
    membership = captured["upsert_membership"]
    assert membership["source"] == "purchase"
    assert membership["status"] == "active"
    assert membership["provider"] == "stripe"
    assert membership["provider_customer_id"] == "cus_special"
    assert membership["provider_subscription_id"] is None
    assert membership["effective_at"] == CREATED_AT
    assert membership["expires_at"] == CREATED_AT + MONTH
    assert captured["delivery_check"]["identity"] == {"order_id": ORDER_ID}
    assert _membership_log(captured)["info"]["time_application"] == "additive_duration"
    assert "defer_billing" not in captured
    assert call_order.index("upsert_membership") < call_order.index("fulfill_snapshot")
    assert conn.commits == 1 and conn.rollbacks == 0


async def test_paketmanaden_laggs_efter_tid_som_redan_ags(monkeypatch) -> None:
    """Add one month after the current entitlement when no subscription can be deferred."""
    order = _acquisition_order()
    before = {
        "membership_id": "membership_before",
        "user_id": USER_ID,
        "status": "active",
        "source": "invitation",
        "effective_at": CREATED_AT - timedelta(days=10),
        "expires_at": CREATED_AT + timedelta(days=20),
        "provider": None,
        "provider_customer_id": None,
        "provider_subscription_id": None,
        "canceled_at": None,
        "ended_at": None,
    }
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(monkeypatch, call_order, captured, before=before)

    await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=_FakeConn()
    )

    membership = captured["upsert_membership"]
    assert membership["expires_at"] == CREATED_AT + timedelta(days=50)
    assert membership["source"] == "purchase"
    assert membership["provider"] == "stripe"
    assert membership["provider_subscription_id"] is None
    assert _membership_log(captured)["info"]["time_application"] == "additive_duration"
    assert "defer_billing" not in captured


async def test_paketmanaden_flyttar_prenumerantens_dragning_utan_extra_tid(
    monkeypatch,
) -> None:
    """Defer an active Stripe subscription to the new end date."""
    order = _acquisition_order()
    before = {
        "membership_id": "membership_before",
        "user_id": USER_ID,
        "status": "active",
        "source": "purchase",
        "effective_at": CREATED_AT - timedelta(days=10),
        "expires_at": CREATED_AT + timedelta(days=20),
        "provider": "stripe",
        "provider_customer_id": "cus_special",
        "provider_subscription_id": "sub_running_membership",
        "canceled_at": None,
        "ended_at": None,
    }
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(monkeypatch, call_order, captured, before=before)
    conn = _FakeConn()

    await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=conn
    )

    membership = captured["upsert_membership"]
    assert membership["expires_at"] == CREATED_AT + MONTH
    assert "provider_subscription_id" not in membership
    assert "provider" not in membership
    assert _membership_log(captured)["info"]["time_application"] == "billing_deferral"
    assert captured["defer_billing"] == {
        "user_id": USER_ID,
        "until": CREATED_AT + MONTH,
        "membership_before_grant": before,
    }
    # Apply the deferral only after the delivery transaction commits.
    assert call_order.index("defer_billing") > call_order.index("upsert_membership")
    assert conn.commits == 1


async def test_samma_paketorder_ger_manaden_en_gang(monkeypatch) -> None:
    """Deliver the courses and membership month only once across webhook retries."""
    order = _acquisition_order()
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(
        monkeypatch, call_order, captured, before=None, duplicate=True
    )

    result = await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=_FakeConn()
    )

    assert result["status"] == service.FULFILLED
    assert "upsert_membership" not in captured
    assert "billing_log:acquisition_membership_month_already_granted" in call_order
    assert "fulfill_snapshot" in call_order
    assert "defer_billing" not in captured


async def test_paid_acquisition_replay_does_not_queue_course_or_member_welcome(monkeypatch) -> None:
    order = {
        **_acquisition_order(),
        "status": "paid",
        "stripe_payment_intent": PAYMENT_INTENT,
    }
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order,
        existing_payment={"id": "payment_existing"},
    )
    _install_membership_dependencies(
        monkeypatch, call_order, captured, before=None, duplicate=True,
    )
    result = await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=_FakeConn(),
    )
    assert result["status"] == service.FULFILLED
    assert "fulfill_snapshot" in call_order
    assert captured.get("welcome_emails", []) == []
    assert "record_payment" not in call_order


async def test_nyfiken_som_koper_paketet_blir_medlem_for_manaden(monkeypatch) -> None:
    """Change only the membership tier when upgrading a free member."""
    order = _acquisition_order()
    before = {
        "membership_id": "membership_free",
        "user_id": USER_ID,
        "status": "active",
        "source": "free",
        "effective_at": CREATED_AT - timedelta(days=40),
        "expires_at": None,
        "provider": None,
        "provider_customer_id": None,
        "provider_subscription_id": None,
        "canceled_at": None,
        "ended_at": None,
    }
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(monkeypatch, call_order, captured, before=before)

    await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=_FakeConn()
    )

    membership = captured["upsert_membership"]
    assert membership["source"] == "purchase"
    assert membership["status"] == "active"
    assert membership["expires_at"] == CREATED_AT + MONTH
    assert membership["provider"] == "stripe"
    assert membership["provider_subscription_id"] is None
    assert _membership_log(captured)["info"]["time_application"] == "tier_upgrade_from_free"
    assert "defer_billing" not in captured


async def test_obegransad_betald_rad_behalls_orord(monkeypatch) -> None:
    """Preserve unlimited access for an existing non-free membership without an end date."""
    order = _acquisition_order()
    before = {
        "membership_id": "membership_unlimited",
        "user_id": USER_ID,
        "status": "active",
        "source": "coupon",
        "effective_at": CREATED_AT - timedelta(days=40),
        "expires_at": None,
        "provider": None,
        "provider_customer_id": None,
        "provider_subscription_id": None,
        "canceled_at": None,
        "ended_at": None,
    }
    call_order, captured = _install_service_dependencies(
        monkeypatch, order=order, locked_order=order
    )
    _install_membership_dependencies(monkeypatch, call_order, captured, before=before)

    result = await service.handle_checkout_session_completion(
        _form_2_session(), "checkout.session.completed", conn=_FakeConn()
    )

    assert result["status"] == service.FULFILLED
    assert "upsert_membership" not in captured
    assert "billing_log:acquisition_membership_month_unlimited_row_kept" in call_order
    assert "fulfill_snapshot" in call_order


async def test_paketsession_utan_betalningsreferens_och_utan_prenumeration_avvisas(
    monkeypatch,
) -> None:
    """Require a PaymentIntent except for legacy subscription sessions."""
    order = _acquisition_order()
    _install_service_dependencies(monkeypatch, order=order, locked_order=order)

    with pytest.raises(
        service.SpecialOfferCheckoutValidationError,
        match="saknar betalningsreferens",
    ):
        await service.handle_checkout_session_completion(
            _form_2_session(payment_intent=None),
            "checkout.session.completed",
            conn=_FakeConn(),
        )
