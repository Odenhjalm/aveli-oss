
from datetime import datetime, timezone
import hashlib
import logging
import os
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
import stripe

from ..config import settings
from ..stripe_client_facade import plain
from ..stripe_account_guard import ensure_expected_account
from ..stripe_mode import StripeContext, StripeMode
from .education_stripe_client import API_VERSION

logger = logging.getLogger(__name__)
NAMESPACE = UUID("c164c7ba-df09-54eb-83a4-31bd8729f1bb")
TARGET = "DPP_personal_service"
PAID = {
    "checkout.session.completed",
    "checkout.session.async_payment_succeeded",
    "payment_intent.succeeded",
}
REFUNDED = {"charge.refunded", "refund.updated"}
DISPUTED = {"charge.dispute.created", "charge.dispute.funds_withdrawn", "charge.dispute.closed"}
STOCKHOLM = ZoneInfo("Europe/Stockholm")


class Review(Exception):
    """An authenticated provider observation conflicts with a frozen fact."""


class Retry(Exception):
    """A provider object or an earlier delivery is not ready yet."""


def require(condition):
    if not condition:
        raise Review()


def reference(kind, value):
    return uuid5(NAMESPACE, f"test/{kind}/{value}")


def database():
    return psycopg.connect(
        settings.database_url.unicode_string(),
        row_factory=dict_row,
        connect_timeout=5,
        options="-c statement_timeout=15000 -c lock_timeout=5000",
    )


def record(event, payload):
    obj = event["data"]["object"]
    kind = event["type"]
    meta = obj.get("metadata") or {}
    candidate = None
    mode = "live" if event["livemode"] else "test"
    with database() as db:
        # Stripe Refund has no livemode field. Its signed envelope, the
        # account-bound test read and the original charge establish its mode.
        refund_without_mode = (
            kind == "refund.updated"
            and obj.get("object") == "refund"
            and "livemode" not in obj
        )
        if mode != "test" or (
            obj.get("livemode") is not False and not refund_without_mode
        ):
            outcome = "ignored_mode_mismatch"
        elif (
            event.get("account") or event.get("context") or kind not in PAID | REFUNDED | DISPUTED
        ):
            outcome = "ignored_unknown_type"
        else:
            try:
                reservation = (
                    UUID(meta["reservation_id"])
                    if meta.get("target") == TARGET
                    else None
                )
            except (TypeError, ValueError, KeyError):
                reservation = None
            if reservation:
                candidate = db.execute(
                    "select reservation_id from app.dpp_issued_checkout where reservation_id=%s and mode='test'",
                    (reservation,),
                ).fetchone()
                if not candidate:
                    # A fast completion can race the commit of the Checkout binding.
                    # Let Stripe redeliver genuine tagged events after issuance.
                    raise Retry()
            if not candidate and kind in REFUNDED | DISPUTED:
                charge = obj["id"] if kind == "charge.refunded" else obj.get("charge")
                candidate = db.execute(
                    "select reservation_id from app.dpp_verified_charge where mode='test' and charge_ref=%s and exists(select from app.dpp_issued_checkout i where i.reservation_id=dpp_verified_charge.reservation_id)",
                    (charge,),
                ).fetchone()
            outcome = "accepted" if candidate else "ignored_uncorrelated"
        digest = hashlib.sha256(payload).hexdigest()
        row = db.execute(
            """insert into app.dpp_money_event_receipt(event_id,event_type,api_version,mode,payload_sha256,reservation_id,object_ref,outcome,work_status)
            values(%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict(event_id) do nothing returning event_id""",
            (
                event["id"],
                kind,
                event.get("api_version") or "unknown",
                mode,
                digest,
                candidate["reservation_id"] if candidate else None,
                obj.get("id") if candidate else None,
                outcome,
                "pending" if candidate else "ignored",
            ),
        ).fetchone()
        if not row:
            existing = db.execute(
                "select event_type,mode,object_ref,reservation_id from app.dpp_money_event_receipt where event_id=%s",
                (event["id"],),
            ).fetchone()
            require(
                existing["event_type"] == kind
                and existing["mode"] == mode
                and (
                    existing["object_ref"] is None
                    or existing["object_ref"] == obj.get("id")
                )
            )


def provider():
    key = os.environ.get("DPP_STRIPE_TEST_READ_KEY", "")
    expected = os.environ.get("DPP_STRIPE_TEST_ACCOUNT_ID", "")
    require(key.startswith("sk_test_") and expected.startswith("acct_"))
    ensure_expected_account(
        StripeContext(key, "DPP_STRIPE_TEST_READ_KEY", StripeMode.test)
    )
    client = stripe.StripeClient(
        key,
        stripe_version=API_VERSION,
        max_network_retries=0,
        http_client=stripe.RequestsClient(timeout=6),
    )
    require(client.v1.accounts.retrieve_current().id == expected)
    return client.v1


def checked_payment(session, basis):
    intent = session.get("payment_intent")
    if (
        not isinstance(intent, dict)
        or session.get("payment_status") != "paid"
        or intent.get("status") != "succeeded"
    ):
        raise Retry()
    charge = intent.get("latest_charge")
    require(isinstance(charge, dict))
    for item in [session, intent, charge]:
        require(item.get("livemode") is False and item.get("currency") == "sek")
    rid = str(basis["reservation_id"])
    for item in [session, intent]:
        require(
            item.get("metadata", {}).get("target") == TARGET
            and item["metadata"].get("reservation_id") == rid
        )
    require(
        session["id"] == basis["checkout_ref"]
        and session.get("client_reference_id") == rid
        and session.get("mode") == "payment"
        and session.get("status") == "complete"
        and intent.get("transfer_group") == basis["transfer_group"]
        and charge.get("transfer_group") == basis["transfer_group"]
        and charge.get("payment_intent") == intent["id"]
        and charge.get("paid") is True
        and charge.get("captured") is True
        and charge.get("status") == "succeeded"
    )
    for item in (intent, charge):
        require(
            not any(
                item.get(k)
                for k in (
                    "on_behalf_of",
                    "transfer_data",
                    "application_fee_amount",
                    "destination",
                )
            )
        )
    require(
        all(
            v == basis["gross_ore"]
            for v in (
                session.get("amount_total"),
                intent.get("amount_received"),
                intent.get("amount"),
                charge.get("amount"),
                charge.get("amount_captured"),
            )
        )
    )
    return intent, charge


def process(db, receipt, api):
    rid = receipt["reservation_id"]
    db.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
    basis = db.execute(
        """select i.*,s.slot_id,s.gross_ore,s.expires_at,s.start_at,s.frozen_at
        from app.dpp_issued_checkout i join app.dpp_price_snapshot s using(reservation_id,mode)
        where i.reservation_id=%s and i.mode='test' for update of i""",
        (rid,),
    ).fetchone()
    require(basis is not None)
    event = plain(api.events.retrieve(receipt["event_id"]))
    obj = event["data"]["object"]
    require(
        event["id"] == receipt["event_id"]
        and event.get("livemode") is False
        and not event.get("account")
        and not event.get("context")
        and event["type"] == receipt["event_type"]
        and obj["id"] == receipt["object_ref"]
    )
    kind = event["type"]
    if kind == "checkout.session.completed" and obj.get("payment_status") != "paid":
        return "await_async_payment"
    session = plain(
        api.checkout.sessions.retrieve(
            basis["checkout_ref"], {"expand": ["payment_intent.latest_charge"]}
        )
    )
    intent, charge = checked_payment(session, basis)
    evidence = reference("charge", charge["id"])
    book = reference("booking", rid)
    if kind in PAID:
        require(
            obj["id"]
            == (intent["id"] if kind == "payment_intent.succeeded" else session["id"])
        )
        if (
            kind == "payment_intent.succeeded"
            and charge.get("payment_method_details", {}).get("type") != "card"
        ):
            return "await_async_checkout"
        verified = datetime.fromtimestamp(event["created"], timezone.utc)
        require(verified >= basis["frozen_at"].replace(microsecond=0))
        db.execute(
            """insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode)
          values(%s,%s,%s,%s,%s,%s,'test') on conflict(reservation_id) do nothing""",
            (
                reference("attempt", rid),
                rid,
                session["id"],
                intent["id"],
                basis["transfer_group"],
                basis["command_id"],
            ),
        )
        payment = db.execute(
            "select * from app.dpp_session_payment where reservation_id=%s", (rid,)
        ).fetchone()
        require(
            payment["intent_ref"] == intent["id"]
            and payment["checkout_ref"] == session["id"]
            and payment["mode"] == "test"
            and payment["transfer_group"] == basis["transfer_group"]
        )
        db.execute(
            """insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at)
          values(%s,%s,'test',%s,%s,%s,%s,'SEK',%s) on conflict(reservation_id) do nothing""",
            (
                payment["id"],
                rid,
                evidence,
                event["id"],
                charge["id"],
                basis["gross_ore"],
                max(verified, basis["frozen_at"]),
            ),
        )
        original = db.execute(
            "select evidence_ref,verified_at from app.dpp_verified_charge where reservation_id=%s",
            (rid,),
        ).fetchone()
        require(original["evidence_ref"] == evidence)
        # Capture is a financial fact. The worker commits it before attempting any
        # booking, so a failed admission cannot roll back money already received.
        return "payment_captured"

    booked = db.execute(
        "select id from app.dpp_paid_booking where reservation_id=%s", (rid,)
    ).fetchone()
    unbooked = db.execute(
        "select reservation_id from app.dpp_unbooked_refund_requests where reservation_id=%s", (rid,)
    ).fetchone()
    if not booked and not unbooked:
        raise Retry()
    if kind in DISPUTED:
        # The booking dispute ledger has no fictitious-booking escape hatch.
        # Its accepted receipt also blocks unbooked automatic refund dispatch.
        if not booked:
            raise Review()
        return _dispute(db, api, event, obj, charge, basis, book)
    if kind == "charge.refunded":
        require(obj["id"] == charge["id"])
    else:
        require(obj.get("charge") == charge["id"])
    refunds = plain(api.refunds.list({"charge": charge["id"], "limit": 2}))
    require(not refunds["has_more"] and len(refunds["data"]) == 1)
    refund = refunds["data"][0]
    require(kind == "charge.refunded" or obj["id"] == refund["id"])
    if refund["status"] == "pending":
        raise Retry()
    require(
        refund["status"] == "succeeded"
        and refund.get("livemode", False) is False
        and refund["charge"] == charge["id"]
        and refund["payment_intent"] == intent["id"]
        and refund["currency"] == "sek"
        and refund["amount"] == basis["gross_ore"]
        and charge["amount_refunded"] == refund["amount"]
    )
    ref = reference("refund", refund["id"])
    if unbooked:
        existing = db.execute(
            "select evidence_ref, source_ref from app.dpp_unbooked_refund_receipts where reservation_id=%s", (rid,)
        ).fetchone()
        if existing:
            require(existing["evidence_ref"] == ref and existing["source_ref"] == refund["id"])
            return "unbooked_refund_already_verified"
        day = datetime.fromtimestamp(event["created"], STOCKHOLM).date()
        db.execute(
            """insert into app.dpp_unbooked_refund_receipts
            (reservation_id,evidence_ref,source_ref,event_ref,charge_ref,payment_evidence_ref,mode,amount_ore,currency,booked_on)
            values(%s,%s,%s,%s,%s,%s,'test',%s,'SEK',%s)""",
            (rid, ref, refund["id"], event["id"], charge["id"], evidence, refund["amount"], day),
        )
        return "unbooked_refund_verified"
    existing = db.execute(
        "select evidence_ref from app.dpp_booking_adjustment where booking_id=%s and event_kind='refund'",
        (book,),
    ).fetchone()
    if existing:
        require(existing["evidence_ref"] == ref)
        return "refund_already_booked"
    day = datetime.fromtimestamp(event["created"], STOCKHOLM).date()
    db.execute(
        """insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,
        source_ref,event_kind,parent_ref,booked_on,amount_ore) values(%s,%s,%s,'test',%s,%s,%s,'refund',%s,%s,%s)""",
        (
            ref,
            book,
            rid,
            charge["id"],
            evidence,
            refund["id"],
            evidence,
            day,
            refund["amount"],
        ),
    )
    return "refund_booked"


def _unbooked_basis(db, rid):
    return db.execute(
        """select s.*,c.charge_ref,c.evidence_ref,r.state as reservation_state
        from app.dpp_price_snapshot s join app.dpp_verified_charge c using(reservation_id,mode)
        join app.dpp_reservations r on r.id=s.reservation_id
        where s.reservation_id=%s and s.mode='test'""", (rid,),
    ).fetchone()


def _owe_unbooked_refund(db, rid):
    basis = _unbooked_basis(db, rid)
    require(basis is not None)
    now = db.execute("select clock_timestamp() as instant").fetchone()["instant"]
    if basis["reservation_state"] == "released":
        reason = "released"
    elif now >= basis["start_at"]:
        reason = "started"
    elif basis["reservation_state"] == "expired" or now >= basis["expires_at"]:
        reason = "expired"
    else:
        reason = "fulfillment_failed"
    db.execute(
        """insert into app.dpp_unbooked_refund_requests
        (reservation_id,mode,charge_ref,payment_evidence_ref,amount_ore,currency,reason,idempotency_key)
        values(%s,'test',%s,%s,%s,'SEK',%s,%s) on conflict(reservation_id) do nothing""",
        (rid, basis["charge_ref"], basis["evidence_ref"], basis["gross_ore"], reason,
         "dpp-unbooked-refund-" + str(rid)),
    )
    # The obligation and release share the same admission locks and transaction.
    # The immutable capture and obligation remain after these time claims end.
    db.execute(
        """update app.dpp_reservations set state=case when expires_at<=clock_timestamp()
        then 'expired' else 'released' end,
        terminal_at=clock_timestamp() where id=%s and state='active'""", (rid,),
    )
    return "unbooked_refund_requested"


def fulfill(db, receipt):
    """Complete only a committed capture; an unrelated SQL failure stays retryable."""
    rid = receipt["reservation_id"]
    db.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
    basis = _unbooked_basis(db, rid)
    require(basis is not None)
    book = reference("booking", rid)
    booked = db.execute("select id from app.dpp_paid_booking where reservation_id=%s", (rid,)).fetchone()
    if booked:
        require(booked["id"] == book)
        return "payment_already_booked"
    if db.execute("select 1 from app.dpp_unbooked_refund_requests where reservation_id=%s", (rid,)).fetchone():
        return "unbooked_refund_requested"
    convertible = db.execute(
        "select app.dpp_paid_reservation_convertible(%s) as allowed", (rid,)
    ).fetchone()["allowed"]
    if not convertible:
        return _owe_unbooked_refund(db, rid)
    try:
        with db.transaction():
            db.execute(
                "insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)",
                (book, rid, basis["slot_id"]),
            )
    except psycopg.Error as exc:
        # A failed SQL operation is not itself a refund entitlement. Admission
        # may have become impossible at the boundary, but an otherwise valid
        # reservation keeps its verified capture and the receipt can resume.
        if db.execute("select app.dpp_paid_reservation_convertible(%s) as allowed", (rid,)).fetchone()["allowed"]:
            raise Retry() from exc
        return _owe_unbooked_refund(db, rid)
    return "payment_booked"


def reconcile_captures(db, limit=8):
    """Bounded DB-only recovery, independent of the event receipt's retry ceiling.

    A captured payment with no booking remains financially owned even when its
    event awaits review. Once time admission ends, the existing capture supplies
    the full obligation; no provider claim or old receipt is rewritten.
    """
    with db.transaction():
        rows = db.execute(
            """select c.reservation_id from app.dpp_verified_charge c
            join app.dpp_price_snapshot s using(reservation_id,mode)
            join app.dpp_reservations r on r.id=c.reservation_id
            where c.mode='test' and (r.state<>'active' or least(s.expires_at,s.start_at)<=clock_timestamp())
            and not exists(select from app.dpp_paid_booking b where b.reservation_id=c.reservation_id)
            and not exists(select from app.dpp_unbooked_refund_requests q where q.reservation_id=c.reservation_id)
            order by c.verified_at,c.reservation_id limit %s""", (limit,),
        ).fetchall()
    recovered = 0
    for row in rows:
        try:
            with db.transaction():
                rid = row["reservation_id"]
                db.execute("select app.dpp_lock_paid_reservation(%s)", (rid,))
                if db.execute("select 1 from app.dpp_paid_booking where reservation_id=%s", (rid,)).fetchone():
                    continue
                if db.execute("select 1 from app.dpp_unbooked_refund_requests where reservation_id=%s", (rid,)).fetchone():
                    continue
                if not db.execute("select app.dpp_paid_reservation_convertible(%s) as allowed", (rid,)).fetchone()["allowed"]:
                    _owe_unbooked_refund(db, rid)
                    recovered += 1
        except (psycopg.Error, Review):
            logger.warning("DPP captured payment reconciliation remains pending")
    return recovered


def _receipt_result(db, row, result, state):
    db.execute(
        """update app.dpp_money_event_receipt set work_status=%s,result=%s,attempts=attempts+1,
        next_attempt_at=now()+least(300,2^least(attempts,8))*interval '1 second' where event_id=%s""",
        (state, result, row["event_id"]),
    )
    if state == "review":
        logger.warning("DPP sessions receipt requires review: %s", result)


def drain(limit=8):
    if not os.environ.get("DPP_STRIPE_TEST_READ_KEY"):
        return
    with database() as db:
        reconcile_captures(db, limit)
        for _ in range(limit):
            captured = False
            with db.transaction():
                row = db.execute("""select * from app.dpp_money_event_receipt where work_status='pending' and mode='test' and next_attempt_at<=now()
                    order by next_attempt_at,received_at for update skip locked limit 1""").fetchone()
                if not row:
                    return
                try:
                    with db.transaction():
                        if row["result"] in ("payment_captured", "retry_fulfillment"):
                            result = "payment_captured"
                        else:
                            result = process(db, row, provider())
                    captured = result == "payment_captured"
                    if captured:
                        # Commit capture and its restart marker before fulfillment.
                        db.execute("update app.dpp_money_event_receipt set result='payment_captured' where event_id=%s", (row["event_id"],))
                    else:
                        _receipt_result(db, row, result, "done")
                except Review:
                    _receipt_result(db, row, "unmatched_provider_evidence", "review")
                except (Retry, stripe.StripeError, psycopg.Error):
                    _receipt_result(db, row, "retry_provider_or_source", "review" if row["attempts"] >= 11 else "pending")
            if captured:
                with db.transaction():
                    row = db.execute("select * from app.dpp_money_event_receipt where event_id=%s and work_status='pending' for update", (row["event_id"],)).fetchone()
                    if row is None:
                        continue  # another worker already completed this same capture
                    try:
                        with db.transaction():
                            result = fulfill(db, row)
                        _receipt_result(db, row, result, "done")
                    except Review:
                        _receipt_result(db, row, "unmatched_fulfillment_source", "review")
                    except (Retry, psycopg.Error):
                        _receipt_result(db, row, "retry_fulfillment", "review" if row["attempts"] >= 11 else "pending")


def _dispute(db, api, event, obj, charge, basis, book):
    dispute = plain(api.disputes.retrieve(obj["id"]))
    require(
        dispute.get("object") == "dispute"
        and dispute.get("livemode") is False
        and dispute.get("charge") == charge["id"]
        and dispute.get("currency") == "sek"
        and isinstance(dispute.get("amount"), int)
        and 0 < dispute["amount"] <= basis["gross_ore"]
    )
    opened = datetime.fromtimestamp(dispute["created"], timezone.utc)
    db.execute(
        """insert into app.dpp_session_disputes(dispute_ref,booking_id,charge_ref,amount_ore,currency,opened_at,evidence_event)
        values(%s,%s,%s,%s,'sek',%s,%s) on conflict(dispute_ref) do nothing""",
        (dispute["id"], book, charge["id"], dispute["amount"], opened, event["id"]),
    )
    known = db.execute(
        "select booking_id, amount_ore from app.dpp_session_disputes where dispute_ref=%s", (dispute["id"],)
    ).fetchone()
    require(known["booking_id"] == book and known["amount_ore"] == dispute["amount"])
    if event["type"] != "charge.dispute.closed":
        return "dispute_opened"
    if dispute.get("status") not in ("won", "lost"):
        return "dispute_closed_other"
    closed = datetime.fromtimestamp(event["created"], timezone.utc)
    credited = dispute["amount"] if dispute["status"] == "lost" else 0
    db.execute(
        """insert into app.dpp_dispute_outcomes(dispute_ref,outcome,credited_ore,closed_at,evidence_event)
        values(%s,%s,%s,%s,%s) on conflict(dispute_ref) do nothing""",
        (dispute["id"], dispute["status"], credited, max(closed, opened), event["id"]),
    )
    prior = db.execute(
        "select outcome, credited_ore from app.dpp_dispute_outcomes where dispute_ref=%s", (dispute["id"],)
    ).fetchone()
    require(prior["outcome"] == dispute["status"] and prior["credited_ore"] == credited)
    return "dispute_" + dispute["status"]
