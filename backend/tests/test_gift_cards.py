"""Gift purchase boundaries without external provider calls or shared DB writes."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from cryptography.fernet import Fernet
import pytest

from app.config import settings
from app.schemas.gift_cards import GiftCheckoutRequest
from app.services import gift_card_service as gifts
from app.services.education_membership_terms import add_calendar_months_utc


@pytest.fixture
def gift_config(monkeypatch):
    monkeypatch.setattr(settings, "gift_card_sales_enabled", True)
    monkeypatch.setattr(
        settings, "gift_card_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.example.test")


@pytest.mark.parametrize(
    "timestamp,expected",
    [
        ("2026-11-28T22:59:59+00:00", False),
        ("2026-11-28T23:00:00+00:00", True),
        ("2026-12-31T22:59:59+00:00", True),
        ("2026-12-31T23:00:00+00:00", False),
        ("2027-12-12T10:00:00+00:00", True),
    ],
)
def test_december_sales_uses_stockholm_boundary(gift_config, timestamp, expected):
    assert gifts.sales_open(datetime.fromisoformat(timestamp)) is expected


def test_disabled_sales_and_naive_clock(monkeypatch):
    monkeypatch.setattr(settings, "gift_card_sales_enabled", False)
    assert not gifts.sales_open(datetime(2026, 12, 24, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="timezone aware"):
        gifts.sales_open(datetime(2026, 12, 24))


def test_secret_code_is_encrypted_and_normalized(gift_config):
    digest, ciphertext = gifts.mint_code()
    clear = gifts._cipher().decrypt(ciphertext.encode()).decode()
    assert len(digest) == 64
    assert len(gifts.normalize_code(clear)) == 32
    assert bool(gifts.code_hash(clear.lower().replace("-", " ")) == digest)
    assert bool(clear not in ciphertext)


@pytest.mark.parametrize(
    "value",
    ["", "wrong", "A" * 31, "A" * 33, "0" * 32, "https://example.test/" + "A" * 32],
)
def test_invalid_codes_are_refused_without_echo(value):
    with pytest.raises(gifts.GiftCardError) as caught:
        gifts.normalize_code(value)
    assert caught.value.code == "invalid"


def payment_fixture():
    order = {
        "id": str(uuid4()),
        "user_id": str(uuid4()),
        "amount_cents": 390000,
        "currency": "sek",
        "provider_environment": "test",
        "stripe_customer_id": "cus_giftbuyer",
        "stripe_checkout_id": None,
        "stripe_payment_intent": None,
    }
    gift = {"terms_hash": "a" * 64, "title": "Utbildning", "status": "pending"}
    session = {
        "object": "checkout.session",
        "id": "cs_test_gift",
        "mode": "payment",
        "status": "complete",
        "payment_status": "paid",
        "payment_intent": "pi_giftpayment",
        "subscription": None,
        "livemode": False,
        "amount_total": 390000,
        "currency": "sek",
        "customer": "cus_giftbuyer",
        "client_reference_id": order["id"],
        "metadata": {
            "checkout_type": "gift_card",
            "terms_version": gifts.VERSION,
            "order_id": order["id"],
            "user_id": order["user_id"],
            "terms_hash": "a" * 64,
        },
    }
    return order, gift, session


@pytest.mark.parametrize(
    "field,value",
    [
        ("amount_total", 390001),
        ("amount_total", True),
        ("currency", "eur"),
        ("livemode", True),
        ("customer", "cus_example_review"),
        ("client_reference_id", str(uuid4())),
        ("subscription", "sub_forbidden"),
        ("mode", "subscription"),
        ("object", "payment_intent"),
        ("id", "wrong"),
    ],
)
def test_paid_session_binding_refuses_wrong_payment(field, value):
    order, gift, session = payment_fixture()
    session[field] = value
    with pytest.raises(ValueError, match="does not match"):
        gifts.validate_session_binding(order, gift, session)


def test_frozen_provider_params_have_no_payment_method_allowlist_or_code(gift_config):
    order, gift, _ = payment_fixture()
    params = gifts.checkout_parameters(order, gift)
    assert params["mode"] == "payment"
    assert params["customer"] == order["stripe_customer_id"]
    assert params["line_items"][0]["price_data"]["unit_amount"] == 390000
    assert "payment_method_types" not in params
    assert "code" not in params["metadata"]
    assert params["metadata"]["checkout_type"] == "gift_card"
    assert "/#/presentkort/order/" in params["success_url"]
    assert params["cancel_url"].endswith("?canceled=1")


def test_expiration_is_twelve_calendar_months():
    paid = datetime(2024, 2, 29, 14, 25, tzinfo=timezone.utc)
    assert add_calendar_months_utc(paid, 12) == datetime(
        2025, 2, 28, 14, 25, tzinfo=timezone.utc
    )


@pytest.mark.anyio
async def test_disabled_checkout_does_not_read_schema_or_create_provider(monkeypatch):
    monkeypatch.setattr(settings, "gift_card_sales_enabled", False)

    async def forbidden():
        pytest.fail("Disabled new sales must not access gift storage")

    monkeypatch.setattr(gifts, "_require_storage", forbidden)
    request = GiftCheckoutRequest(
        kind="course", product_id="kurs", terms_hash="a" * 64, request_id=uuid4()
    )
    with pytest.raises(gifts.GiftCardError) as caught:
        await gifts.create_checkout({"id": str(uuid4())}, request)
    assert caught.value.code == "unavailable"


@pytest.mark.anyio
async def test_availability_closed_before_any_catalog_or_provider(monkeypatch):
    monkeypatch.setattr(gifts, "sales_open", lambda: False)

    async def forbidden(*args, **kwargs):
        pytest.fail("Closed sales need no catalog read")

    monkeypatch.setattr(gifts, "_product_terms", forbidden)
    result = await gifts.availability("course", "kurs")
    assert result.available is False
    assert await gifts.december_packages() == []


class FakeConnection:
    def __init__(self):
        self.executions = []

    async def execute(self, sql, params=()):
        self.executions.append((sql, params))


def mock_payment_db(monkeypatch, order, gift, *, prior=None):
    connection = FakeConnection()

    @asynccontextmanager
    async def tx(conn=None):
        yield connection

    async def one(conn, sql, params=()):
        if "FROM app.orders WHERE id=" in sql:
            return order
        if "FROM app.gift_cards" in sql:
            return gift
        if "FROM app.stripe_customers" in sql:
            return {"user_id": order["user_id"]}
        if "FROM app.orders WHERE id<>" in sql:
            return None
        if "FROM app.payments" in sql:
            return prior
        raise AssertionError("Unexpected query")

    async def noop(*args, **kwargs):
        pass

    monkeypatch.setattr(gifts, "transaction", tx)
    monkeypatch.setattr(gifts, "_one", one)
    monkeypatch.setattr(gifts.payments, "lock_special_offer_payment_reference", noop)
    return connection


@pytest.mark.anyio
async def test_unpaid_completed_event_never_issues_code(monkeypatch, gift_config):
    order, gift, session = payment_fixture()
    session["payment_status"] = "unpaid"
    connection = mock_payment_db(monkeypatch, order, gift)

    def forbidden():
        pytest.fail("Unpaid checkout must not mint a code")

    monkeypatch.setattr(gifts, "mint_code", forbidden)
    await gifts.handle_checkout_event(
        {
            "id": "evt_unpaid",
            "type": "checkout.session.completed",
            "data": {"object": session},
        }
    )
    assert len(connection.executions) == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "event_type",
    ["checkout.session.completed", "checkout.session.async_payment_succeeded"],
)
async def test_paid_event_issues_code_after_payment_even_in_january(
    monkeypatch, gift_config, event_type
):
    order, gift, session = payment_fixture()
    connection = mock_payment_db(monkeypatch, order, gift)
    calls = []

    async def record(**kwargs):
        calls.append("payment")

    async def mark(*args, **kwargs):
        calls.append("paid")

    def mint():
        assert calls == ["payment", "paid"]
        return "b" * 64, "ciphertext"

    monkeypatch.setattr(gifts.payments, "record_payment", record)
    monkeypatch.setattr(gifts.payments, "mark_order_paid", mark)
    monkeypatch.setattr(gifts, "mint_code", mint)
    paid_at = datetime(2027, 1, 1, 0, 2, tzinfo=timezone.utc)
    await gifts.handle_checkout_event(
        {
            "id": "evt_paid",
            "type": event_type,
            "created": int(paid_at.timestamp()),
            "data": {"object": session},
        }
    )
    assert len(connection.executions) == 2
    assert "gift_card_mail" in connection.executions[1][0]
    sql, params = connection.executions[0]
    assert "status='issued'" in sql
    assert params[2] == paid_at
    assert params[3] == datetime(2028, 1, 1, 0, 2, tzinfo=timezone.utc)


@pytest.mark.anyio
@pytest.mark.parametrize("state", ["issued", "redeemed", "refunded", "review"])
async def test_duplicate_paid_event_never_reissues_or_reopens(
    monkeypatch, gift_config, state
):
    order, gift, session = payment_fixture()
    gift["status"] = state
    prior = {
        "order_id": order["id"],
        "amount_cents": order["amount_cents"],
        "currency": "sek",
        "provider_environment": "test",
    }
    connection = mock_payment_db(monkeypatch, order, gift, prior=prior)

    def forbidden():
        pytest.fail("Terminal or issued gift must never be reminted")

    monkeypatch.setattr(gifts, "mint_code", forbidden)
    await gifts.handle_checkout_event(
        {
            "id": "evt_again",
            "type": "checkout.session.completed",
            "created": 1796140800,
            "data": {"object": session},
        }
    )
    assert len(connection.executions) == 0


@pytest.mark.anyio
async def test_failed_then_paid_conflict_does_not_issue(monkeypatch, gift_config):
    order, gift, session = payment_fixture()
    gift["status"] = "failed"
    connection = mock_payment_db(monkeypatch, order, gift)
    with pytest.raises(ValueError, match="terminal state"):
        await gifts.handle_checkout_event(
            {
                "id": "evt_late",
                "type": "checkout.session.completed",
                "created": 1796140800,
                "data": {"object": session},
            }
        )
    assert len(connection.executions) == 0


@pytest.mark.anyio
async def test_receipt_without_verified_payment_hides_code(monkeypatch, gift_config):
    order_id = str(uuid4())
    row = {
        "status": "issued",
        "order_status": "paid",
        "payment_verified": False,
        "delivery_cards": [{"number":1,"status":"issued","email_state":None}],
        "buyer_email_state": None,
        "title": "Kurs",
        "amount_cents": 20000,
        "currency": "sek",
        "included_membership_months": 0,
        "expires_at": datetime(2027, 12, 1, tzinfo=timezone.utc),
    }

    @asynccontextmanager
    async def tx(conn=None):
        yield object()

    async def one(*args):
        return row

    async def ready():
        pass

    monkeypatch.setattr(gifts, "transaction", tx)
    monkeypatch.setattr(gifts, "_one", one)
    monkeypatch.setattr(gifts, "_require_storage", ready)
    result = await gifts.read_order(order_id, str(uuid4()))
    assert result.status == "review"
    assert result.code is None


@pytest.mark.anyio
async def test_early_refund_no_provider_calls_without_storage(monkeypatch):
    async def not_ready():
        return False

    monkeypatch.setattr(gifts, "_storage_ready", not_ready)

    def forbidden(*args):
        pytest.fail("Uninstalled gifts must not read provider")

    monkeypatch.setattr(gifts, "EducationStripeClient", forbidden)
    await gifts.capture_early_refund({"payment_intent": "pi_unrelated"}, object())


@pytest.mark.anyio
async def test_generic_payment_intent_does_not_mark_unsaved_gift_paid(monkeypatch):
    from app.services import checkout_service

    order = {
        "id": str(uuid4()),
        "order_type": "gift_card",
        "status": "pending",
        "stripe_checkout_id": None,
        "course_id": None,
    }

    async def no_direct(*args):
        return None

    async def by_id(*args):
        return order

    async def forbidden(*args, **kwargs):
        pytest.fail("Generic PaymentIntent handler must not mark a gift paid")

    monkeypatch.setattr(
        checkout_service.repositories, "get_order_by_payment_intent", no_direct
    )
    monkeypatch.setattr(checkout_service.repositories, "get_order", by_id)
    monkeypatch.setattr(checkout_service.payments_repo, "mark_order_paid", forbidden)
    result = await checkout_service.handle_payment_intent_succeeded(
        {"id": "pi_gift", "metadata": {"order_id": order["id"]}}
    )
    assert result["status"] == "pending"


@pytest.mark.anyio
async def test_early_refund_barrier_records_later_paid_proof_without_issuance(
    monkeypatch, gift_config
):
    order, gift, session = payment_fixture()
    gift["status"] = "review"
    connection = mock_payment_db(monkeypatch, order, gift)
    calls = []

    async def record(**kwargs):
        calls.append("paid_evidence")

    async def forbidden(*args, **kwargs):
        pytest.fail("Refund barrier must not mark paid or issue")

    monkeypatch.setattr(gifts.payments, "record_payment", record)
    monkeypatch.setattr(gifts.payments, "mark_order_paid", forbidden)
    monkeypatch.setattr(
        gifts, "mint_code", lambda: pytest.fail("Refund barrier must not issue")
    )
    await gifts.handle_checkout_event(
        {
            "id": "evt_after_refund",
            "type": "checkout.session.completed",
            "created": 1796140800,
            "data": {"object": session},
        }
    )
    assert calls == ["paid_evidence"]
    assert len(connection.executions) == 0


STOCKHOLM_BOUNDARIES = [
    ("2026-11-28T23:59:59+01:00", False),
    ("2026-12-01T00:00:00+01:00", True),
    ("2026-12-31T23:59:59+01:00", True),
    ("2027-01-01T00:00:00+01:00", False),
]


@pytest.fixture
def sellable(monkeypatch, gift_config):
    from app import stripe_mode

    async def ready():
        return None

    async def terms(kind, product_id, conn=None):
        return dict(
            kind=kind, product_id=product_id, title="En gåva", course_ids=[str(uuid4())],
            course_slug=product_id, teacher_id=str(uuid4()), included_membership_months=0,
            amount_cents=15000, currency="sek", version=gifts.VERSION, validity_months=12,
        )

    monkeypatch.setattr(gifts, "_require_storage", ready)
    monkeypatch.setattr(gifts, "_product_terms", terms)
    monkeypatch.setattr(stripe_mode, "resolve_stripe_context", lambda: object())
    return stripe_mode


@pytest.mark.parametrize("local,expected", STOCKHOLM_BOUNDARIES)
def test_sales_follow_stockholm_wall_clock(gift_config, local, expected):
    moment = datetime.fromisoformat(local)
    assert moment.astimezone(gifts.STOCKHOLM).utcoffset().total_seconds() == 3600
    assert gifts.sales_open(moment) is expected


@pytest.mark.anyio
@pytest.mark.parametrize("local,expected", STOCKHOLM_BOUNDARIES)
async def test_buy_button_opens_and_closes_without_manual_activation(
    monkeypatch, sellable, local, expected
):
    monkeypatch.setattr(gifts, "now_utc", lambda: datetime.fromisoformat(local))
    result = await gifts.availability("course", "en-kurs")
    assert result.available is expected
    assert (result.terms_hash is not None) is expected


@pytest.mark.anyio
@pytest.mark.parametrize("gap", ["no_key", "invalid_key", "http_return", "stripe", "schema", "disabled"])
async def test_missing_configuration_hides_the_buy_button(monkeypatch, sellable, gap):
    monkeypatch.setattr(gifts, "now_utc", lambda: datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
    assert (await gifts.availability("course", "en-kurs")).available is True
    if gap == "no_key":
        monkeypatch.setattr(settings, "gift_card_encryption_key", None)
    elif gap == "invalid_key":
        monkeypatch.setattr(settings, "gift_card_encryption_key", "not-a-fernet-key")
    elif gap == "http_return":
        monkeypatch.setattr(settings, "frontend_base_url", "http://app.example.test")
    elif gap == "stripe":
        def refuse():
            raise sellable.StripeConfigurationError("STRIPE_SECRET_KEY is missing")
        monkeypatch.setattr(sellable, "resolve_stripe_context", refuse)
    elif gap == "schema":
        async def missing():
            raise gifts.GiftCardError("unavailable", 503)
        monkeypatch.setattr(gifts, "_require_storage", missing)
    else:
        monkeypatch.setattr(settings, "gift_card_sales_enabled", False)
    assert (await gifts.availability("course", "en-kurs")).available is False


@pytest.mark.anyio
async def test_switching_sales_off_keeps_issued_codes_and_redemption(monkeypatch, gift_config):
    """GIFT_CARD_SALES_ENABLED=false stops new sales only; delivery and redemption remain."""
    monkeypatch.setattr(settings, "gift_card_sales_enabled", False)
    assert gifts.sales_open(datetime(2026, 12, 10, tzinfo=timezone.utc)) is False
    digest, ciphertext = gifts.mint_code()
    assert gifts._cipher().decrypt(ciphertext.encode()).decode()
    assert len(digest) == 64


@pytest.mark.parametrize(("instant","active"), [
    ("2026-11-28T22:59:59+00:00", False), ("2026-11-28T23:00:00+00:00", True),
    ("2026-12-31T22:59:59+00:00", True), ("2026-12-31T23:00:00+00:00", False),
    ("2027-12-01T12:00:00+00:00", False),
])
def test_three_for_two_is_only_the_2026_campaign(instant, active):
    assert gifts.advent_offer(datetime.fromisoformat(instant)) is active
