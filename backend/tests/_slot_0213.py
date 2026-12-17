"""Synthetic cases for the debt write-off and Aveli's fee invoices (slot 0213). Every fixture is rolled back."""
import importlib.util
from pathlib import Path
from uuid import uuid4

import psycopg

_spec = importlib.util.spec_from_file_location("slot210_fixtures", Path(__file__).with_name("_slot_0210.py"))
_f = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_f)
subject, existing_rows, snapshot_rows, paid_booking, binding = (
    _f.subject, _f.existing_rows, _f.snapshot_rows, _f.paid_booking, _f.binding)


def run(conn):
    cases = []

    def proof(name):
        cases.append({"case": name, "status": "PASS"})

    def refused(call, message=None):
        try:
            with conn.transaction():
                call()
        except psycopg.Error as exc:
            if message:
                assert message in str(exc), (message, str(exc)[:200])
        else:
            raise AssertionError("expected refusal: " + str(message))

    def transferred(seller, buyer, b):
        p = paid_booking(conn, seller, buyer)
        conn.execute("insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,transfer_group,"
                     "source_transaction,release_ground,idempotency_key) values(%s,%s,%s,%s,%s,'sek',%s,%s,'timer',%s)",
                     (p["booking"], seller, b["id"], b["account"], p["share"], p["group"], p["charge"], "dpp-transfer-" + str(p["booking"])))
        p["tr"] = "tr_" + p["booking"].hex[:12]
        conn.execute("insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,1,'created',%s)",
                     (p["booking"], p["tr"]))
        return p

    def upheld(p, buyer, reviewer):
        conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,'objection_opened',%s,'other',%s)",
                     (p["booking"], buyer, uuid4()))
        ev = conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,command_id) values(%s,'objection_upheld',%s,%s) returning id",
                          (p["booking"], reviewer, uuid4())).fetchone()[0]
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,'objection_upheld',%s,60000,%s)",
                     (p["booking"], ev, "dpp-refund-" + str(p["booking"])))
        conn.execute("insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key) values(%s,%s,%s,'objection_upheld',%s)",
                     (p["booking"], p["tr"], p["share"], "dpp-reversal-" + str(p["booking"])))

    def attempt(p, no, outcome, ref=None):
        conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,%s,%s,%s)",
                     (p["booking"], no, outcome, ref))

    def write_off(p, actor, amount=None):
        conn.execute("insert into app.dpp_seller_debt_writeoffs(booking_id,amount_ore,actor,command_id,note) values(%s,%s,%s,%s,'obetalbar')",
                     (p["booking"], amount or p["share"], actor, uuid4()))

    def basis(day, rate=2500, **over):
        cols = {"valid_from": day, "rate_bp": rate, "issuer_name": "Exempelbolag AB", "issuer_org_no": "000000-0000",
                "issuer_address": "Exempelgatan 1, 000 00 Teststad", "vat_number": "SE000000000001", "decided_by": owner,
                "decision_ref": "P10B roll 2", **over}
        return conn.execute(f"insert into app.dpp_fee_vat_basis({','.join(cols)}) values({','.join(['%s'] * len(cols))}) returning id",
                            tuple(cols.values())).fetchone()[0]

    def invoice(p, number, basis_id, day, *, kind="invoice", credits=None, fee=12000, vat=2400, rate=2500, seller=None):
        conn.execute("insert into app.dpp_fee_invoices(number,kind,booking_id,credits,seller,vat_basis_id,issued_on,fee_ore,rate_bp,vat_ore,net_ore) "
                     "values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (number, kind, p["booking"], credits, seller or p["seller"], basis_id, day, fee, rate, vat, fee - vat))
        return conn.execute("select id from app.dpp_fee_invoices where number=%s", (number,)).fetchone()[0]

    with conn.transaction(force_rollback=True):
        seller, buyer, reviewer, owner = subject(conn, "teacher"), subject(conn), subject(conn, "teacher"), subject(conn, "admin")
        b = binding(conn, seller)

        # The debt write-off.
        p = transferred(seller, buyer, b)
        upheld(p, buyer, reviewer)
        refused(lambda: write_off(p, owner), "dpp_debt_writeoff_no_open_debt")
        attempt(p, 1, "insufficient_funds")
        refused(lambda: write_off(p, owner, p["share"] - 1), "dpp_debt_writeoff_amount_mismatch")
        refused(lambda: write_off(p, seller), "dpp_debt_writeoff_party_cannot_decide")
        write_off(p, owner)
        refused(lambda: write_off(p, owner))
        proof("only_an_open_debt_is_written_off_once_in_full_by_a_non_party")
        refused(lambda: attempt(p, 2, "created", "trr_ABC"), "dpp_reversal_debt_written_off")
        refused(lambda: conn.execute("delete from app.dpp_seller_debt_writeoffs where booking_id=%s", (p["booking"],)))
        q = transferred(seller, buyer, b)
        upheld(q, buyer, reviewer)
        attempt(q, 1, "insufficient_funds")
        attempt(q, 2, "created", "trr_DEF")
        refused(lambda: write_off(q, owner), "dpp_debt_writeoff_no_open_debt")
        proof("a_written_off_debt_takes_no_reversal_and_a_recovered_one_is_not_written_off")

        # The VAT basis and the invoices.
        n = transferred(seller, buyer, b)
        n["seller"] = seller
        refused(lambda: basis("2026-12-01", vat_number="SE5595"))
        refused(lambda: basis("2026-12-01", rate=3000))
        refused(lambda: invoice(n, 1, uuid4(), "2026-12-02"))
        b1 = basis("2026-12-01")
        refused(lambda: basis("2026-12-01"))
        refused(lambda: invoice(n, 1, b1, "2026-11-30"), "dpp_fee_invoice_basis_mismatch")
        proof("an_invoice_needs_the_vat_basis_valid_on_its_day")
        refused(lambda: invoice(n, 2, b1, "2026-12-02"), "dpp_fee_invoice_number_not_next")
        refused(lambda: invoice(n, 1, b1, "2026-12-02", fee=12100, vat=2420), "dpp_fee_invoice_amount_mismatch")
        refused(lambda: invoice(n, 1, b1, "2026-12-02", vat=2401), "dpp_fee_invoice_amount_mismatch")
        refused(lambda: invoice(n, 1, b1, "2026-12-02", seller=buyer), "dpp_fee_invoice_amount_mismatch")
        unpaid = paid_booking(conn, seller, buyer)
        unpaid["seller"] = seller
        refused(lambda: invoice(unpaid, 1, b1, "2026-12-02"), "dpp_fee_invoice_fee_not_earned")
        first = invoice(n, 1, b1, "2026-12-02")
        refused(lambda: invoice(n, 2, b1, "2026-12-02"))
        refused(lambda: conn.execute("update app.dpp_fee_invoices set fee_ore=1 where id=%s", (first,)))
        proof("the_earned_fee_is_invoiced_once_with_vat_inside_it_and_the_next_number")
        b2 = basis("2027-01-01", rate=0)
        m = transferred(seller, buyer, b)
        m["seller"] = seller
        refused(lambda: invoice(m, 2, b1, "2027-01-02"), "dpp_fee_invoice_basis_mismatch")
        invoice(m, 2, b2, "2027-01-02", vat=0, rate=0)
        proof("a_later_basis_applies_from_its_own_day")
        refused(lambda: invoice(n, 3, b1, "2026-12-03", kind="credit_note", credits=first), "dpp_fee_invoice_refund_not_booked")
        charge = conn.execute("select evidence_ref from app.dpp_verified_charge c join app.dpp_paid_booking k using (reservation_id) where k.id=%s",
                              (n["booking"],)).fetchone()[0]
        conn.execute("set local session_replication_role=replica")
        conn.execute("insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,"
                     "event_kind,parent_ref,booked_on,amount_ore) select %s,k.id,k.reservation_id,'test',%s,%s,'re_X','refund',%s,current_date,60000 "
                     "from app.dpp_paid_booking k where k.id=%s", (uuid4(), n["charge"], charge, charge, n["booking"]))
        conn.execute("set local session_replication_role=origin")
        refused(lambda: invoice(n, 3, b1, "2026-12-03", kind="credit_note", credits=first, vat=2000), "dpp_fee_invoice_credit_mismatch")
        refused(lambda: invoice(n, 3, b1, "2026-12-01", kind="credit_note", credits=first), "dpp_fee_invoice_credit_mismatch")
        invoice(n, 3, b1, "2026-12-03", kind="credit_note", credits=first)
        refused(lambda: invoice(n, 4, b1, "2026-12-03", kind="credit_note", credits=first))
        proof("a_credit_note_repeats_its_invoice_once_after_the_refund_is_booked")
    return cases
