import pytest

from app import stripe_mode
from app.config import settings
from app.schemas.billing import SubscriptionInterval
from app.services import product_mapping


APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS = 12900
APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS = 129500
APPLE_MEMBERSHIP_CURRENCY = "sek"


def test_course_product_key_derivation():
    assert (
        product_mapping.course_purchase_product_key("course_123")
        == "course:course_123:purchase"
    )


def test_course_product_key_requires_course_id():
    with pytest.raises(product_mapping.ProductMappingError, match="course_id"):
        product_mapping.course_purchase_product_key(" ")


def test_course_mapping_resolves_existing_stripe_product_and_price():
    mapping = product_mapping.resolve_course_purchase_mapping(
        {
            "id": "course_123",
            "stripe_product_id": "prod_course_123",
            "active_stripe_price_id": "price_course_123",
        },
        require_stripe=True,
    )

    assert mapping.product_key == "course:course_123:purchase"
    assert mapping.stripe_product_id == "prod_course_123"
    assert mapping.stripe_price_id == "price_course_123"
    assert mapping.apple_product_id is None
    assert mapping.google_product_id is None


def test_course_mapping_missing_stripe_fails_closed():
    with pytest.raises(product_mapping.ProductMappingError, match="Stripe"):
        product_mapping.resolve_course_purchase_mapping(
            {
                "id": "course_123",
                "stripe_product_id": "prod_course_123",
                "active_stripe_price_id": None,
            },
            require_stripe=True,
        )


@pytest.mark.parametrize(
    ("interval", "expected_product_key"),
    [
        (SubscriptionInterval.month, "membership:month"),
        ("month", "membership:month"),
        (SubscriptionInterval.year, "membership:year"),
        ("year", "membership:year"),
    ],
)
def test_membership_product_key_derivation(interval, expected_product_key):
    assert product_mapping.membership_product_key(interval) == expected_product_key


def test_membership_product_key_rejects_unknown_interval():
    with pytest.raises(product_mapping.ProductMappingError, match="unsupported"):
        product_mapping.membership_product_key("week")


def test_membership_mapping_resolves_stripe_test_config(monkeypatch):
    monkeypatch.setattr(
        settings,
        "stripe_test_membership_product_id",
        "prod_membership_test",
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "stripe_test_membership_price_monthly",
        "price_membership_month_test",
        raising=True,
    )

    context = stripe_mode.StripeContext(
        secret_key="sk_test_product_mapping",
        secret_source="test",
        mode=stripe_mode.StripeMode.test,
    )
    mapping = product_mapping.resolve_membership_subscription_mapping(
        SubscriptionInterval.month,
        stripe_context=context,
    )

    assert mapping.product_key == "membership:month"
    assert mapping.stripe_product_id == "prod_membership_test"
    assert mapping.stripe_price_id == "price_membership_month_test"
    assert (
        mapping.apple_product_id
        == product_mapping.APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID
    )
    assert mapping.google_product_id is None


def test_membership_mapping_missing_stripe_config_fails_closed(monkeypatch):
    monkeypatch.setattr(
        settings,
        "stripe_test_membership_product_id",
        "prod_membership_test",
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "stripe_test_membership_price_monthly",
        None,
        raising=True,
    )

    context = stripe_mode.StripeContext(
        secret_key="sk_test_product_mapping",
        secret_source="test",
        mode=stripe_mode.StripeMode.test,
    )
    with pytest.raises(product_mapping.ProductMappingError):
        product_mapping.resolve_membership_subscription_mapping(
            SubscriptionInterval.month,
            stripe_context=context,
        )


def test_apple_membership_mapping_uses_channel_specific_authority(monkeypatch):
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_monthly_amount_cents",
        APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS,
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_annual_amount_cents",
        APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS,
        raising=True,
    )
    monkeypatch.setattr(
        settings,
        "apple_iap_membership_currency",
        APPLE_MEMBERSHIP_CURRENCY,
        raising=True,
    )

    monthly = product_mapping.resolve_membership_subscription_mapping(
        SubscriptionInterval.month,
        require_stripe=False,
    )
    annual = product_mapping.resolve_membership_subscription_mapping(
        SubscriptionInterval.year,
        require_stripe=False,
    )

    assert monthly.product_key == "membership:month"
    assert (
        monthly.apple_product_id
        == product_mapping.APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID
    )
    assert monthly.stripe_price_id is None
    assert monthly.amount_cents == APPLE_MEMBERSHIP_MONTHLY_AMOUNT_CENTS
    assert monthly.currency == APPLE_MEMBERSHIP_CURRENCY
    assert annual.product_key == "membership:year"
    assert (
        annual.apple_product_id
        == product_mapping.APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID
    )
    assert annual.stripe_price_id is None
    assert annual.amount_cents == APPLE_MEMBERSHIP_ANNUAL_AMOUNT_CENTS
    assert annual.currency == APPLE_MEMBERSHIP_CURRENCY
