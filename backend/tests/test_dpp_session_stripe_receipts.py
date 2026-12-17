from copy import deepcopy

import pytest
from app.services.session_stripe_receipts import checked_payment, Review, Retry, TARGET


def paid():
    base = dict(livemode=False, currency="sek")
    meta = dict(target=TARGET, reservation_id="r")
    charge = dict(
        base,
        id="ch",
        payment_intent="pi",
        amount=60000,
        amount_captured=60000,
        transfer_group="grp",
        paid=True,
        captured=True,
        status="succeeded",
    )
    intent = dict(
        base,
        id="pi",
        metadata=meta,
        transfer_group="grp",
        latest_charge=charge,
        amount=60000,
        amount_received=60000,
        status="succeeded",
    )
    return dict(
        base,
        id="cs",
        client_reference_id="r",
        mode="payment",
        status="complete",
        payment_status="paid",
        metadata=meta.copy(),
        amount_total=60000,
        payment_intent=intent,
    )


basis = dict(
    reservation_id="r", checkout_ref="cs", transfer_group="grp", gross_ore=60000
)


@pytest.mark.parametrize(
    "path,bad",
    [
        ("id", "other"),
        ("client_reference_id", "other"),
        ("metadata.target", "course"),
        ("payment_intent.metadata.reservation_id", "other"),
        ("payment_intent.transfer_group", "other"),
        ("payment_intent.latest_charge.amount_captured", 40000),
        ("payment_intent.latest_charge.currency", "eur"),
        ("payment_intent.latest_charge.paid", False),
        ("payment_intent.latest_charge.livemode", True),
        ("payment_intent.transfer_data", {"destination": "other"}),
        ("payment_intent.latest_charge.payment_intent", "other"),
    ],
)
def test_mismatched_provider_facts(path, bad):
    session = deepcopy(paid())
    target = session
    parts = path.split(".")
    for p in parts[:-1]:
        target = target[p]
    target[parts[-1]] = bad
    with pytest.raises(Review):
        checked_payment(session, basis)


def test_pending_and_paid():
    session = paid()
    assert checked_payment(session, basis)[1]["id"] == "ch"
    session["payment_status"] = "unpaid"
    with pytest.raises(Retry):
        checked_payment(session, basis)
