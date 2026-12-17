from types import SimpleNamespace
from unittest.mock import Mock
from datetime import date, datetime
from uuid import UUID

import pytest
from app.services.session_settlement import (
    validate,
    check_stripe,
    archive_id,
    STOCKHOLM,
)
from app.services.session_stripe_receipts import Review
from app.stripe_account_guard import StripeAccountVerificationError

B = dict(
    account="acct_seller",
    binding_mode="test",
    origin="ja_fact",
    transfer_group="group",
    charge_ref="ch_original",
)
DAY = "2026-01-10"
BASE = dict(
    mode="test",
    booking=str(UUID(int=10)),
    seller=str(UUID(int=11)),
    currency="SEK",
    group="group",
    charge="ch_original",
    transfer="tr_exact",
    destination="acct_seller",
    day=DAY,
    amount=40000,
)
CREDIT = dict(
    BASE, kind="credited", credit_voucher="c1", fee_voucher="f1", tax=0, fee=10000
)
BANK = dict(
    BASE,
    kind="payout_verified",
    credit_original=str(archive_id(CREDIT)),
    payout="po_batch",
    line="py_exact",
    batch_amount=90000,
    automatic=True,
    status="paid",
)


def api():
    ts = int(datetime.fromisoformat(DAY).replace(tzinfo=STOCKHOLM).timestamp())
    tr = dict(
        object="transfer",
        id="tr_exact",
        livemode=False,
        currency="sek",
        amount=40000,
        reversed=False,
        amount_reversed=0,
        destination="acct_seller",
        transfer_group="group",
        source_transaction="ch_original",
        destination_payment="py_exact",
        created=ts,
    )
    po = dict(
        object="payout",
        id="po_batch",
        livemode=False,
        automatic=True,
        currency="sek",
        amount=90000,
        type="bank_account",
        status="paid",
        arrival_date=ts,
    )
    return SimpleNamespace(
        transfers=SimpleNamespace(retrieve=Mock(return_value=tr)),
        payouts=SimpleNamespace(retrieve=Mock(return_value=po)),
    )


def test_combined_payout_preserves_one_booking_share():
    client = api()
    for f in (CREDIT, BANK):
        assert validate(f) == date.fromisoformat(DAY)
        check_stripe(client, B, f)
    client.payouts.retrieve.assert_called_once_with(
        "po_batch", options={"stripe_account": "acct_seller"}
    )


@pytest.mark.parametrize(
    "obj,key,value",
    [
        ("transfers", "destination", "acct_other"),
        ("transfers", "transfer_group", "other"),
        ("transfers", "source_transaction", "ch_other"),
        ("transfers", "amount", 39999),
        ("transfers", "amount_reversed", 12),
        ("transfers", "livemode", True),
        ("transfers", "destination_payment", "py_another"),
        ("payouts", "automatic", False),
        ("payouts", "status", "pending"),
        ("payouts", "status", "failed"),
        ("payouts", "type", "card"),
        ("payouts", "livemode", True),
        ("payouts", "arrival_date", 0),
        ("payouts", "amount", 40000),
    ],
)
def test_unmatched_provider_original_is_rejected(obj, key, value):
    client = api()
    getattr(client, obj).retrieve.return_value[key] = value
    with pytest.raises(Review):
        check_stripe(client, B, BANK)


@pytest.mark.parametrize("changed", [dict(origin="probe"), dict(binding_mode="live")])
def test_scoped_payout_needs_affirmative_test_binding(changed):
    client = api()
    with pytest.raises(StripeAccountVerificationError):
        check_stripe(client, dict(B, **changed), BANK)
    client.payouts.retrieve.assert_not_called()


@pytest.mark.parametrize(
    "fact,changed",
    [
        (CREDIT, dict(tax=None)),
        (CREDIT, dict(fee_voucher="c1")),
        (BANK, dict(status="pending")),
        (BANK, dict(automatic=False)),
        (BANK, dict(batch_amount=1)),
        (BANK, dict(mode="live")),
    ],
)
def test_missing_or_inconsistent_original(fact, changed):
    with pytest.raises(Review):
        validate(dict(fact, **changed))
