"""DPP-M06 recipient wire fixtures from real M03/M04 commands on owned PG.

All people, telephone numbers and text below are synthetic. The exporter never
prints a projection, token, private note or command payload. Fixture files are
written only to the runner's explicitly declared DPP_M06_FIXTURE_DIR.
"""

import json
import os
from pathlib import Path
import traceback
from uuid import UUID, uuid4

from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.routes import practice_bookings as booking_routes
from app.routes import practice_reports as report_routes
from app.schemas.practice_bookings import BookingAccept, CommandWrite
from app.schemas.practice_reports import ConfirmationWrite, NoteRevision, Replace, Withdraw
from app.services import credential_service, text_catalog_service
from app.services.practice_booking_service import PracticeError
from app.services.practice_report_service import PracticeReportService
from tests.dpp_m01_m03 import booking_cases
from tests.dpp_m02_m04.fixtures import response_fixture, tx, verified_acceptance


def _require(value):
    if not value:
        raise AssertionError("DPP-M06 recipient invariant failed")


def _fixture_without_invitation_proofs(value):
    """Keep invitation bearers out of exported parser fixtures."""
    if isinstance(value, dict):
        return {
            key: "fixture-only" if key == "invitation_token"
            else _fixture_without_invitation_proofs(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_fixture_without_invitation_proofs(item) for item in value]
    return value


def _wire(data, *, report=False, recipient=False):
    route = report_routes if report else booking_routes
    return json.loads(route.envelope(data, recipient=report or recipient).body)


async def _command_wire(conn, service, actor, command_id):
    data = await tx(conn, lambda: service.command_read(actor, str(command_id)))
    recipient = await tx(conn, lambda: service.command_recipient_bundle(actor, str(command_id)))
    _require(recipient)
    return _wire(data, recipient=recipient)


def _report_service(conn):
    return PracticeReportService(
        conn, issuer=credential_service.issue_on_last_qualification,
        signing_key=booking_cases.KEY, frontend_url=booking_cases.BASE,
    )


async def run(conn, connect=None):
    """Runner-owned connection, returning only compact non-private results."""
    _require(conn.info.host in {"127.0.0.1", "localhost", "::1"})
    output = os.environ.get("DPP_M06_FIXTURE_DIR")
    _require(bool(output))
    results, fixtures = [], {"bootstrap": text_catalog_service.practice_bootstrap_bundle()}

    async def case(name, operation):
        try:
            await operation()
            results.append({"id": "m06.recipient." + name, "status": "PASS",
                            "detail": "Real M03/M04 PostgreSQL projection and command"})
        except Exception as exc:
            await conn.rollback()
            results.append({"id": "m06.recipient." + name, "status": "FAIL",
                            "detail": type(exc).__name__,
                            "constraint": getattr(getattr(exc, "diag", None), "constraint_name", None),
                            "frames": [Path(frame.filename).name + ":" + str(frame.lineno)
                                       for frame in traceback.extract_tb(exc.__traceback__)]})

    async def booking_flow():
        data = await booking_cases.seed_pending(conn)
        _, _, token, slot = await booking_cases.setup_offer(conn, data)
        service = booking_cases.service(conn)
        actor = str(data["recipient"])
        invitation = await tx(conn, lambda: service.invitation(actor, token))
        _require(invitation["slots"] and "phone" not in invitation)
        fixtures["invitation"] = _wire(invitation)
        command = BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"])
        booked, replay = await booking_cases.write(conn, actor, "booking_accept", command, token=token)
        _require(not replay and booked["viewer"] == "recipient" and booked["phone"])
        fixtures["booking"] = _wire(booked)
        repeated, replay = await booking_cases.write(conn, actor, "booking_accept", command, token=token)
        _require(replay and repeated["booking_ref"] == booked["booking_ref"])
        fixtures["booking_list"] = _wire(await tx(conn, lambda: service.booking_list(actor)))
        fixtures["accept_command"] = await _command_wire(conn, service, actor, command.command_id)
        cancel = CommandWrite(command_id=uuid4())
        cancelled, _ = await booking_cases.write(conn, actor, "booking_cancel", cancel, ref=booked["booking_ref"])
        _require(cancelled["state"] == "cancelled" and cancelled["phone"] is None)
        fixtures["cancelled_booking"] = _wire(cancelled)
        fixtures["cancel_command"] = await _command_wire(conn, service, actor, cancel.command_id)
        fixtures["invitation_token"] = token
        fixtures["booking_actor"] = actor
        fixtures["accept_command_id"] = str(command.command_id)
        fixtures["cancel_command_id"] = str(cancel.command_id)

    async def response_flow():
        data = await response_fixture(conn)
        service, actor = _report_service(conn), str(data["recipient_actor"])
        bookings = booking_cases.service(conn)
        empty = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        _require(empty["latest_response"] is None and empty["family_attestation"]["default_checked"] is False)
        fixtures["response_empty"] = _wire(empty, report=True)
        fixtures["response_booking"] = _wire(await tx(conn, lambda: bookings.booking_read(actor, data["booking"])))
        payload = ConfirmationWrite(command_id=uuid4(), held_as_booked=True,
                                    recommends_provider=True, not_family_attestation=True,
                                    note="Syntetisk egen anteckning.")
        receipt, replay = await tx(conn, lambda: service.response_write(actor, data["booking"], payload))
        _require(not replay and receipt["state"] == "not_counted" and "träning" in receipt["presentation"]["body"])
        fixtures["training_receipt"] = _wire(receipt, report=True)
        repeated, replay = await tx(conn, lambda: service.response_write(actor, data["booking"], payload))
        _require(replay and repeated["receipt_ref"] == receipt["receipt_ref"])
        fixtures["response_command"] = await _command_wire(conn, bookings, actor, payload.command_id)
        view = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        fixtures["response_submitted"] = _wire(view, report=True)
        current = view["latest_response"]
        note = NoteRevision(command_id=uuid4(), kind="note_revision",
                            expected_response_ref=current["response_ref"],
                            expected_note_revision_ref=current["note_revision_ref"], note="🦉" * 500)
        saved, _ = await tx(conn, lambda: service.response_write(actor, current["response_ref"], note, correction=True))
        _require(saved["state"] == "note_saved")
        fixtures["note_receipt"] = _wire(saved, report=True)
        fixtures["note_command"] = await _command_wire(conn, bookings, actor, note.command_id)
        view = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        fixtures["response_note_updated"] = _wire(view, report=True)
        _require(len(view["latest_response"]["note"]) == 500)
        oversized = note.model_copy(update={"command_id": uuid4(),
            "expected_note_revision_ref": UUID(saved["note_revision_ref"]), "note": "🦉" * 501})
        try:
            await tx(conn, lambda: service.response_write(actor, current["response_ref"], oversized, correction=True))
        except PracticeError as exc:
            _require(exc.code == "practice_note_too_long")
            fixtures["note_too_long_refusal"] = json.loads(report_routes.error_response(exc).body)
        else:
            raise AssertionError("501 Unicode code points admitted")
        corrected = Replace(command_id=uuid4(), kind="replace",
                            expected_response_ref=current["response_ref"],
                            expected_note_revision_ref=saved["note_revision_ref"],
                            held_as_booked=False, recommends_provider=False,
                            not_family_attestation=False, note=None)
        correction, _ = await tx(conn, lambda: service.response_write(actor, current["response_ref"], corrected, correction=True))
        _require(correction["state"] == "correction_recorded")
        fixtures["correction_receipt"] = _wire(correction, report=True)
        view = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        fixtures["response_corrected"] = _wire(view, report=True)
        head = view["latest_response"]["response_ref"]
        withdrawal = Withdraw(command_id=uuid4(), kind="withdraw", expected_response_ref=head)
        withdrawn, _ = await tx(conn, lambda: service.response_write(actor, head, withdrawal, correction=True))
        fixtures["withdrawal_receipt"] = _wire(withdrawn, report=True)
        view = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        _require(view["latest_response"]["withdrawn"] and view["latest_response"]["note"] is None)
        fixtures["response_withdrawn"] = _wire(view, report=True)
        for forbidden_actor in (data["provider"], data["other"]):
            try:
                await tx(conn, lambda: service.response_receipt(str(forbidden_actor), receipt["receipt_ref"]))
            except PracticeError as exc:
                _require(exc.code == "practice_not_found")
                fixtures["not_found_refusal"] = json.loads(report_routes.error_response(exc).body)
            else:
                raise AssertionError("Another party read recipient receipt")
        fixtures["response_actor"] = actor
        fixtures["response_command_id"] = str(payload.command_id)

    async def closed_contact_and_window():
        data = await response_fixture(conn, past_hours=169)
        actor, service = str(data["recipient_actor"]), _report_service(conn)
        booking = await tx(conn, lambda: booking_cases.service(conn).booking_read(actor, data["booking"]))
        response = await tx(conn, lambda: service.response_read(actor, data["booking"]))
        _require(booking["phone"] is None)
        _require(not any(action["kind"] == "respond" for action in response["actions"]))
        fixtures["contact_hidden_booking"] = _wire(booking)
        fixtures["response_window_closed"] = _wire(response, report=True)

    async def qualification_receipts():
        data = await response_fixture(conn, recipient="teacher")
        await verified_acceptance(conn, data)
        await conn.commit()
        actor, service = str(data["recipient_actor"]), _report_service(conn)
        payload = ConfirmationWrite(command_id=uuid4(), held_as_booked=True,
                                    recommends_provider=True, not_family_attestation=True, note=None)
        pending, _ = await tx(conn, lambda: service.response_write(actor, data["booking"], payload))
        _require(pending["state"] == "received_not_counted" and pending["processing"] == "retry_pending")
        fixtures["pending_receipt"] = _wire(pending, report=True)
        await tx(conn, lambda: service.process_receipt(pending["receipt_ref"]))
        counted = await tx(conn, lambda: service.response_receipt(actor, pending["receipt_ref"]))
        _require(counted["state"] == "counted")
        _require(not any(key in counted for key in ("credential", "attempt_id", "recovery_ref", "qualified_count")))
        fixtures["counted_receipt"] = _wire(counted, report=True)

    await case("booking_accept_replay_cancel_and_own_list", booking_flow)
    await case("own_response_training_note_correction_withdrawal_and_privacy", response_flow)
    await case("contact_cutoff_and_seven_day_actions", closed_contact_and_window)
    await case("real_pending_and_counted_Q_receipts", qualification_receipts)
    if all(result["status"] == "PASS" for result in results):
        target = Path(output)
        target.mkdir(parents=True, exist_ok=True)
        (target / "recipient.json").write_text(json.dumps(_fixture_without_invitation_proofs(fixtures), ensure_ascii=False, indent=2) + "\n")
    return results
