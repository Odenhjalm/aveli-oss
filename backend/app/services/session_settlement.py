
import json
import logging
import re
from datetime import date, datetime
from uuid import UUID

import psycopg

from ..config import settings
from ..ku90.register import Register
from ..stripe_account_guard import read_test_binding_payout
from ..stripe_client_facade import plain
from .session_stripe_receipts import (
    STOCKHOLM,
    Retry,
    database,
    provider,
    reference,
    require,
)

logger = logging.getLogger(__name__)
KIND = "p05_test_settlement_v1"
FIXTURE = "P05 settlement fixture v1"
_cursor = 0
BASE = {
    "mode",
    "kind",
    "booking",
    "seller",
    "charge",
    "group",
    "currency",
    "day",
    "amount",
    "transfer",
    "destination",
}
CREDIT = {"fee", "tax", "credit_voucher", "fee_voucher"}
BANK = {"payout", "line", "batch_amount", "status", "automatic", "credit_original"}


def validate(f):
    require(isinstance(f, dict) and f.get("kind") in ("credited", "payout_verified"))
    credited = f["kind"] == "credited"
    require(set(f) == BASE | (CREDIT if credited else BANK))
    require(f["mode"] == "test" and f["currency"] == "SEK")
    for k in ("booking", "seller"):
        require(str(UUID(f[k])) == f[k])
    for k in ("group", "destination", "charge", "transfer") + (
        ("credit_voucher", "fee_voucher")
        if credited
        else ("line", "payout", "credit_original")
    ):
        require(isinstance(f[k], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", f[k]))
    require(type(f["amount"]) is int and f["amount"] > 0)
    day = date.fromisoformat(f["day"])
    require(day <= datetime.now(STOCKHOLM).date())
    if credited:
        require(f["credit_voucher"] != f["fee_voucher"])
        require(all(type(f[k]) is int and f[k] >= 0 for k in ("fee", "tax")))
    else:
        require(f["status"] == "paid" and f["automatic"] is True)
        require(type(f["batch_amount"]) is int and f["batch_amount"] >= f["amount"])
    return day


def archive(reg, actor, fact):
    """Custodian-only intake of a checked finance original, scoped to its year."""
    day = validate(fact)
    ref = archive_id(fact)
    with reg.db.transaction():
        reg.authorize(actor, day.year, "finance")
        reg.store(day.year, UUID(fact["seller"]), KIND, fact, ref=ref)
        reg.audit(actor, day.year, ref, "test_settlement_verified")
    return ref


def check_stripe(api, b, f):
    """Fresh platform transfer; bank allocation comes from the finance original."""
    require(re.fullmatch(r"tr_[A-Za-z0-9]+", f["transfer"]))
    transfer = plain(api.transfers.retrieve(f["transfer"]))
    require(
        transfer.get("object") == "transfer"
        and transfer.get("id") == f["transfer"]
        and transfer.get("livemode") is False
        and transfer.get("currency") == "sek"
        and transfer.get("amount") == f["amount"]
        and transfer.get("reversed") is False
        and transfer.get("amount_reversed") == 0
        and transfer.get("destination") == b["account"]
        and transfer.get("transfer_group") == b["transfer_group"]
        and transfer.get("source_transaction") == b["charge_ref"]
    )
    if f["kind"] == "credited":
        require(
            datetime.fromtimestamp(transfer["created"], STOCKHOLM).date()
            == date.fromisoformat(f["day"])
        )
    if f["kind"] == "payout_verified":
        # The line reference is the destination payment on the seller's bank
        # reconciliation statement; the payout total can cover other bookings.
        require(transfer.get("destination_payment") == f["line"])
        payout = plain(read_test_binding_payout(api, b, f["payout"]))
        require(
            payout.get("object") == "payout"
            and payout.get("id") == f["payout"]
            and payout.get("livemode") is False
            and payout.get("automatic") is True
            and payout.get("currency") == "sek"
            and payout.get("amount") == f["batch_amount"]
            and payout.get("type") == "bank_account"
            and payout.get("status") == "paid"
            and datetime.fromtimestamp(payout["arrival_date"], STOCKHOLM).date()
            == date.fromisoformat(f["day"])
        )


def project(db, source, f, *, provider_factory=provider):
    day = validate(f)
    b = db.execute(
        """select b.id as booking_id,b.reservation_id,s.seller,s.terms_ref,s.gross_ore,
          s.seller_ore,s.platform_ore,p.transfer_group,c.evidence_ref,c.charge_ref,c.verified_at,
          bind.provider_account_id as account,bind.origin,bind.mode as binding_mode
        from app.dpp_paid_booking b join app.dpp_price_snapshot s using(reservation_id)
        join app.dpp_session_payment p using(reservation_id,mode)
        join app.dpp_verified_charge c using(reservation_id,mode)
        left join app.connect_account_bindings bind on bind.user_id=s.seller and bind.mode='test'
          and bind.origin='ja_fact' and bind.closed_at is null
        where b.id=%s and s.mode='test' for update of b""",
        (f["booking"],),
    ).fetchone()
    return _project_test_original(db, source, f, b, day, provider_factory)


def _project_test_original(db, source, f, b, day, provider_factory):
    """Apply one original after reading its test booking and seller's JA binding."""
    require(
        b
        and str(b["seller"]) == f["seller"]
        and b["transfer_group"] == f["group"]
        and b["charge_ref"] == f["charge"]
        and b["verified_at"].astimezone(STOCKHOLM).date() <= day
    )
    fixture = b["terms_ref"] == FIXTURE
    if fixture:
        require(
            f["charge"] == "fixture-charge-" + f["booking"]
            and f["destination"] == "fixture-account-" + f["seller"]
            and f["transfer"] == "fixture-transfer-" + f["booking"]
        )
    else:
        require(
            b["account"]
            and b["account"] == f["destination"]
            and f["charge"].startswith("ch_")
        )
    kind = f["kind"]
    if kind == "credited":
        require(
            f["amount"] + f["tax"] == b["seller_ore"] and f["fee"] == b["platform_ore"]
        )
        parent = b["evidence_ref"]
        # Unique across bookings; independent archived document contains the fee original.
        original = "p05-transfer:" + f["transfer"]
    else:
        prior = db.execute(
            """select evidence_ref,source_ref,amount_ore,booked_on from app.dpp_booking_adjustment
          where booking_id=%s and event_kind='credited'""",
            (b["booking_id"],),
        ).fetchone()
        if not prior:
            raise Retry()
        require(
            prior["source_ref"] == "p05-transfer:" + f["transfer"]
            and str(prior["evidence_ref"]) == f["credit_original"]
            and prior["booked_on"] <= day
            and prior["amount_ore"] == f["amount"]
        )
        parent = prior["evidence_ref"]
        original = "p05-bank-line:" + f["destination"] + ":" + f["line"]
    ref = source
    # The archive ID binds the entire observation, including amount, payout and date.
    require(source == archive_id(f))
    existing = db.execute(
        """select evidence_ref,source_ref,booked_on,amount_ore,fee_ore,tax_ore,parent_ref
        from app.dpp_booking_adjustment where booking_id=%s and event_kind=%s""",
        (b["booking_id"], kind),
    ).fetchone()
    if existing:
        require(
            tuple(existing.values())
            == (ref, original, day, f["amount"], f.get("fee"), f.get("tax"), parent)
        )
        return "already_booked"
    if fixture and kind == "payout_verified":
        require(
            f["line"] == "fixture-destination-payment-" + f["booking"]
            and f["payout"].startswith("fixture-payout-")
        )
    if not fixture:
        check_stripe(provider_factory(), b, f)
    db.execute(
        """insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,
       charge_ref,payment_evidence_ref,source_ref,event_kind,parent_ref,booked_on,amount_ore,fee_ore,tax_ore)
       values(%s,%s,%s,'test',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            ref,
            b["booking_id"],
            b["reservation_id"],
            b["charge_ref"],
            b["evidence_ref"],
            original,
            kind,
            parent,
            day,
            f["amount"],
            f.get("fee"),
            f.get("tax"),
        ),
    )
    return "booked"


def archive_id(f):
    return reference(
        "finance-original", json.dumps(f, sort_keys=True, separators=(",", ":"))
    )


def drain(limit=12):
    global _cursor
    key_file = settings.ku90_reporter_key_file
    if not key_file:
        return
    with psycopg.connect(
        "service=ku90_reporter_read", connect_timeout=5, autocommit=True
    ) as private:
        require(private.info.user == "ku90_reporter_read")
        rows = private.execute(
            """select seq,id,period,subject,body from ku90.record
          where kind=%s and seq>%s order by seq limit %s""",
            (KIND, _cursor, limit),
        ).fetchall()
        if not rows:
            _cursor = 0
            return
        reg = Register(private, key_file.read_bytes(), schema=None)
        with database() as db:
            for seq, ref, year, seller, body in rows:
                try:
                    f = json.loads(reg.decrypt(body, f"{year}/{seller}/{KIND}/{ref}"))
                    require(str(seller) == f["seller"] and validate(f).year == year)
                    with db.transaction():
                        project(db, ref, f)
                except Retry:
                    pass  # Earlier/late original; revisit on next sweep.
                except Exception as exc:
                    logger.warning(
                        "P05 test settlement deferred: %s", type(exc).__name__
                    )
                _cursor = seq
