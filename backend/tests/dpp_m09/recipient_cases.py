"""DPP-M09 AC06/AC08 recipient chain on the 45-minute pin through the mounted routes with
real bearer auth: re-authentication, retry, cancellation, contact deadline, qualification
versus training, protective correction, neutral receipts, the mistaken reader, and closure."""

from uuid import uuid4

from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.repositories import practice_reports as repo
from app.services import practice_response_worker
from app.services.practice_booking_service import PracticeError
from tests.dpp_m05 import fixtures as m05
from tests.dpp_m09 import fixtures as fx


async def run(conn, connect=None):
    results = []
    async with fx.client() as http:
        async def reauthentication():
            d = await fx.round45(conn)
            p = await m05.peer(conn, d)
            await fx.auth_users(conn, p)
            b = await fx.booking45(conn, d, p, http=True)
            anonymous = await http.get("/practice/bookings/" + str(b))
            fx.require(anonymous.status_code == 401, anonymous.status_code)
            forged = await http.get("/practice/bookings/" + str(b), headers={"Authorization": "Bearer not-a-token"})
            fx.require(forged.status_code == 401, forged.status_code)
            own = await http.get("/practice/bookings/" + str(b), headers=fx.bearer(p))
            fx.require(own.status_code == 200 and own.json()["data"]["viewer"] == "recipient")
            await fx.tombstone_subject(conn, p)
            closed = await http.get("/practice/bookings/" + str(b), headers=fx.bearer(p))
            fx.require(closed.status_code == 401, closed.status_code)   # a tombstoned subject fails the current-user build
            fx.require(fx.PHONE not in anonymous.text + forged.text + closed.text)
            return "401 without and with a forged bearer; %d for a closed account's valid bearer" % closed.status_code
        await fx.case(results, "recipient.AC06_reauthentication_missing_invalid_and_closed_bearer_denied", reauthentication,
                      action="GET /practice/bookings/{b} anonymous, forged, own, then as a tombstoned subject", entity="a recipient's booking",
                      expected="401 for the anonymous, the forged and the tombstoned subject's bearer; 200 for the live recipient; phone never leaks")

        async def retry():
            d = await fx.round45(conn)
            p = await m05.peer(conn, d)
            await fx.auth_users(conn, p)
            _, _, token, slot = await fx.offer45(conn, d, hours=6, http=True)
            command = str(uuid4())
            first = await http.post("/practice/invitations/" + token + "/bookings", headers=fx.bearer(p), json={"terms_acceptance": accepted_practice_terms(), "command_id": command, "slot_ref": slot["slot_ref"]})
            fx.require(first.status_code == 201, (first.status_code, first.text[:200]))
            again = await http.post("/practice/invitations/" + token + "/bookings", headers=fx.bearer(p), json={"terms_acceptance": accepted_practice_terms(), "command_id": command, "slot_ref": slot["slot_ref"]})
            fx.require(again.status_code == 200 and again.json()["data"]["booking_ref"] == first.json()["data"]["booking_ref"])
            b = first.json()["data"]["booking_ref"]
            read = await http.get("/practice/commands/" + command, headers=fx.bearer(p))
            fx.require(read.status_code == 200 and read.json()["text_bundles"][0]["bundle_id"] == "practice.recipient.v1")
            await fx.shift_to_past(conn, b, slot["slot_ref"], past_hours=5)
            r1, body = await fx.confirm_http(http, p, b, note=fx.NOTE_BODY)
            r2 = await http.post("/practice/bookings/" + str(b) + "/responses", headers=fx.bearer(p), json=body)
            fx.require(r1.status_code == 200 and r2.status_code == 200, (r1.status_code, r1.text[:160], r2.status_code, r2.text[:160]))
            fx.require(r1.json()["data"]["receipt_ref"] == r2.json()["data"]["receipt_ref"], "replayed receipt differs")
            fx.require((await repo.one(conn, "select count(*) as n from app.dpp_response_events where booking_id=%s", (b,)))["n"] == 1)
            fx.require((await repo.one(conn, "select count(*) as n from app.dpp_recipient_admissions where booking_id=%s", (b,)))["n"] == 2)
            conflict = await http.post("/practice/bookings/" + str(b) + "/responses", headers=fx.bearer(p), json={**body, "note": "other"})
            fx.require(conflict.status_code == 409 and conflict.json()["detail"]["code"] == "practice_command_conflict", conflict.status_code)
            return "accept and response replay with identical refs; a changed body conflicts"
        await fx.case(results, "recipient.AC06_retry_same_command_replays_booking_and_response", retry,
                      action="POST bookings twice, GET command, POST responses twice, POST same command with other body", entity="a recipient on a 45-minute slot",
                      expected="201 then 200 same booking; same receipt; one event; 409 practice_command_conflict")

        async def cancellation():
            d = await fx.round45(conn)
            p = await m05.peer(conn, d)
            await fx.auth_users(conn, p)
            _, _, token, slot = await fx.offer45(conn, d, hours=6, http=True)
            b, _ = await fx.accept(conn, p, token, slot["slot_ref"], http=True)
            command = str(uuid4())
            cancelled = await http.post("/practice/bookings/" + str(b) + "/cancel", headers=fx.bearer(p), json={"command_id": command})
            fx.require(cancelled.status_code == 200 and cancelled.json()["data"]["state"] == "cancelled" and cancelled.json()["data"]["phone"] is None, cancelled.status_code)
            replay = await http.post("/practice/bookings/" + str(b) + "/cancel", headers=fx.bearer(p), json={"command_id": command})
            fx.require(replay.status_code == 200 and replay.json()["data"] == cancelled.json()["data"])
            fx.require((await repo.one(conn, "select count(*) as n from app.dpp_participant_time_claims where booking_id=%s and active", (b,)))["n"] == 0)
            response = await http.post("/practice/bookings/" + str(b) + "/responses", headers=fx.bearer(p),
                                       json={"command_id": str(uuid4()), "held_as_booked": True, "recommends_provider": True, "not_family_attestation": True, "note": None})
            fx.require(response.status_code == 409 and response.json()["detail"]["code"] == "practice_response_closed", (response.status_code, response.text[:120]))
            fx.require((await m05.counts(conn, d)) == {"legacy": 0, "diploma_peers": 0, "teacher": 0})
            return "cancelled with hidden phone, replay identical, claims released, no response possible"
        await fx.case(results, "recipient.AC06_cancellation_releases_claims_hides_phone_and_replays", cancellation,
                      action="POST /practice/bookings/{b}/cancel twice, then a response attempt", entity="a recipient's future booking",
                      expected="cancelled, phone null, same replay, zero active claims, response refused")

        async def contact_deadline():
            d = await fx.round45(conn)
            early_peer, mid_peer, late_peer = await m05.peer(conn, d), await m05.peer(conn, d), await m05.peer(conn, d)
            await fx.auth_users(conn, early_peer, mid_peer, late_peer)
            b_late = await fx.booking45(conn, d, late_peer, http=True, past_hours=169)
            b_mid = await fx.booking45(conn, d, mid_peer, http=True, past_hours=25)
            b_early = await fx.booking45(conn, d, early_peer, http=True, past_hours=23)
            early = await http.get("/practice/bookings/" + str(b_early), headers=fx.bearer(early_peer))
            fx.require(early.status_code == 200 and early.json()["data"]["phone"] is not None, "23 h after the session the phone is still shown")
            mid = await http.get("/practice/bookings/" + str(b_mid), headers=fx.bearer(mid_peer))
            fx.require(mid.status_code == 200 and mid.json()["data"]["phone"] is None, "25 h after the session the phone is hidden")
            mid_view = await http.get("/practice/bookings/" + str(b_mid) + "/response", headers=fx.bearer(mid_peer))
            fx.require(mid_view.status_code == 200 and any(a["kind"] == "respond" for a in mid_view.json()["data"]["actions"]), "the response window is still open at 25 h")
            mid_answer, _ = await fx.confirm_http(http, mid_peer, b_mid)
            fx.require(mid_answer.status_code == 200 and mid_answer.json()["data"]["state"] == "counted", (mid_answer.status_code, mid_answer.text[:160]))
            booking = await http.get("/practice/bookings/" + str(b_late), headers=fx.bearer(late_peer))
            fx.require(booking.status_code == 200 and booking.json()["data"]["phone"] is None, booking.status_code)
            view = await http.get("/practice/bookings/" + str(b_late) + "/response", headers=fx.bearer(late_peer))
            fx.require(view.status_code == 200 and not any(a["kind"] == "respond" for a in view.json()["data"]["actions"]))
            late, _ = await fx.confirm_http(http, late_peer, b_late)
            fx.require(late.status_code == 409 and late.json()["detail"]["code"] == "practice_response_closed", (late.status_code, late.text[:160]))
            fx.require(fx.PHONE not in mid.text + mid_view.text + mid_answer.text + booking.text + view.text + late.text)
            return "23 h: phone shown; 25 h: phone hidden, respond offered, answer counted; 169 h: phone hidden, no respond action, 409 practice_response_closed"
        await fx.case(results, "recipient.AC06_contact_deadline_hides_phone_and_closes_response_window", contact_deadline,
                      action="GET booking and response view and POST response for sessions 23 h, 25 h and 169 h in the past", entity="three recipients' past bookings of one learner",
                      expected="phone visible at 23 h and hidden from 25 h while a response is still accepted; at 169 h no respond action and 409 practice_response_closed")

        async def qualification_vs_training():
            d = await fx.round45(conn)
            await fx.auth_users(conn, d["teacher"])
            plain = await fx.member(conn)
            bt = await fx.booking45(conn, d, d["teacher"], http=True)
            bp = await fx.booking45(conn, d, plain, http=True)
            training, _ = await fx.confirm_http(http, plain, bp)
            fx.require(training.status_code == 200 and training.json()["data"]["state"] == "not_counted" and "träning" in training.json()["data"]["presentation"]["body"])
            pending = await m05.confirm(conn, m05.svc(conn), d["teacher"], bt, qualify=False)
            fx.require(pending["state"] == "received_not_counted" and pending["processing"] == "retry_pending")
            r = await http.get("/practice/response-receipts/" + str(pending["receipt_ref"]), headers=fx.bearer(d["teacher"]))
            fx.require(r.status_code == 200 and r.json()["data"]["state"] == "received_not_counted" and r.json()["data"]["processing"] == "retry_pending")
            await practice_response_worker.run_once()
            counted = await http.get("/practice/response-receipts/" + str(pending["receipt_ref"]), headers=fx.bearer(d["teacher"]))
            fx.require(counted.status_code == 200 and counted.json()["data"]["state"] == "counted", counted.text[:160])
            fx.STATE["neutral_receipt"] = counted.json()["data"]
            fx.STATE["training_receipt"] = training.json()["data"]
            fx.require(await m05.issuance(conn, d["round"]) is not None)
            return "training not_counted, R receipt pending, Q by the worker counted"
        await fx.case(results, "recipient.AC06_qualification_and_training_receipts_differ", qualification_vs_training,
                      action="training response via HTTP; teacher R via service, worker Q, receipts via GET", entity="a fresh 45-minute round",
                      expected="three distinct receipt states: not_counted (training), received_not_counted/retry_pending, counted")

        async def protective_correction():
            d = await fx.round45(conn)
            p = await m05.peer(conn, d)
            await fx.auth_users(conn, p)
            b = await fx.booking45(conn, d, p, http=True)
            r, _ = await fx.confirm_http(http, p, b)
            fx.require(r.json()["data"]["state"] == "counted" and (await m05.counts(conn, d))["diploma_peers"] == 1)
            await fx.age_booking(conn, b, days=8)
            view = await http.get("/practice/bookings/" + str(b) + "/response", headers=fx.bearer(p))
            head = view.json()["data"]["latest_response"]["response_ref"]
            negative = await http.post("/practice/responses/" + head + "/corrections", headers=fx.bearer(p),
                                       json={"command_id": str(uuid4()), "kind": "replace", "expected_response_ref": head, "expected_note_revision_ref": None,
                                             "held_as_booked": False, "recommends_provider": True, "not_family_attestation": True, "note": None})
            fx.require(negative.status_code == 200 and negative.json()["data"]["state"] == "correction_recorded", (negative.status_code, negative.text[:160]))
            fx.require((await m05.counts(conn, d))["diploma_peers"] == 0)
            head2 = (await http.get("/practice/bookings/" + str(b) + "/response", headers=fx.bearer(p))).json()["data"]["latest_response"]["response_ref"]
            positive = await http.post("/practice/responses/" + head2 + "/corrections", headers=fx.bearer(p),
                                       json={"command_id": str(uuid4()), "kind": "replace", "expected_response_ref": head2, "expected_note_revision_ref": None,
                                             "held_as_booked": True, "recommends_provider": True, "not_family_attestation": True, "note": None})
            fx.require(positive.status_code == 409 and positive.json()["detail"]["code"] == "practice_late_positive_correction", (positive.status_code, positive.text[:160]))
            withdrawn = await http.post("/practice/responses/" + head2 + "/corrections", headers=fx.bearer(p),
                                        json={"command_id": str(uuid4()), "kind": "withdraw", "expected_response_ref": head2})
            fx.require(withdrawn.status_code == 200 and withdrawn.json()["data"]["state"] == "correction_recorded")
            # After issuance: a withdrawal warns Aveli and revokes nothing (Q04).
            d2 = await fx.round45(conn)
            bt = await fx.booking45(conn, d2, d2["teacher"])
            await m05.confirm(conn, m05.svc(conn), d2["teacher"], bt)
            issued = await m05.issuance(conn, d2["round"])
            fx.require(issued is not None)
            latest = await repo.one(conn, "select id from app.dpp_response_events where round_id=%s and recipient_subject_id=%s order by event_order desc limit 1", (d2["round"], d2["teacher"]))
            await m05.withdraw(conn, m05.svc(conn), d2["teacher"], latest["id"])
            warning = await repo.one(conn, "select warning_code from app.dpp_practice_warnings where credential_id=%s", (issued["id"],))
            fx.require(warning is not None and warning["warning_code"] == "post_issue_withdrawal")
            fx.require((await m05.issuance(conn, d2["round"]))["status"] == "active" and await fx.issued_events(conn, issued["id"]) == ["issued"])
            return "late negative and withdrawal recorded, late positive 409, post-issue withdrawal warns only"
        await fx.case(results, "recipient.AC06_protective_correction_late_negative_ok_late_positive_refused_post_issue_warning", protective_correction,
                      action="POST /practice/responses/{ref}/corrections replace negative, replace positive, withdraw; withdrawal after issuance",
                      entity="two fresh 45-minute rounds", expected="protective corrections admitted late, positive refused late, warning without revocation")

        async def neutral_receipts():
            counted, training = fx.STATE["neutral_receipt"], fx.STATE["training_receipt"]
            for receipt in (counted, training):
                fx.require(not any(key in receipt for key in ("credential", "credential_number", "attempt_id", "recovery_ref", "qualified_count", "user_id")), sorted(receipt))
            fx.require(counted["state"] == "counted" and training["state"] == "not_counted")
            fx.no_private(str(counted) + str(training))
            return "counted and training receipts carry state and presentation only"
        await fx.case(results, "recipient.AC06_neutral_receipts_carry_no_credential_or_counts", neutral_receipts,
                      action="inspect the counted and training receipt projections", entity="receipts from the qualification case",
                      expected="no credential, attempt, recovery reference, count or private body in a receipt")

        async def mistaken_reader():
            d = await fx.round45(conn)
            p = await m05.peer(conn, d)
            stranger = await fx.member(conn)
            await fx.auth_users(conn, p, d["learner"], d["teacher"])
            b = await fx.booking45(conn, d, p, http=True)
            r, body = await fx.confirm_http(http, p, b, note=fx.NOTE_BODY)
            fx.require(r.status_code == 200, (r.status_code, r.text[:200]))
            receipt_ref = r.json()["data"]["receipt_ref"]
            texts = ""
            for who in (stranger, d["learner"], d["teacher"]):
                for path, code in (("/practice/bookings/" + str(b) + "/response", "practice_not_found"),
                                   ("/practice/response-receipts/" + str(receipt_ref), "practice_not_found"),
                                   ("/practice/commands/" + body["command_id"], "practice_command_not_found")):
                    wrong = await http.get(path, headers=fx.bearer(who))
                    fx.require(wrong.status_code == 404 and wrong.json()["detail"]["code"] == code, (str(who)[:8], path.split("/")[2], wrong.status_code, wrong.text[:100]))
                    texts += wrong.text
            own_booking = await http.get("/practice/bookings/" + str(b), headers=fx.bearer(d["learner"]))
            fx.require(own_booking.status_code == 200 and "phone" not in own_booking.json()["data"] and "response_receipt" not in own_booking.json()["data"])
            other_booking = await http.get("/practice/bookings/" + str(b), headers=fx.bearer(stranger))
            fx.require(other_booking.status_code == 404 and other_booking.json()["detail"]["code"] == "practice_not_found")
            fx.require(fx.NOTE_BODY not in texts + own_booking.text + other_booking.text)
            return "stranger, learner and teacher get 404 practice_not_found on response and receipt and 404 practice_command_not_found on the command; no private note anywhere"
        await fx.case(results, "recipient.AC08_mistaken_reader_gets_not_found_without_private_data", mistaken_reader,
                      action="GET response, receipt and command as a stranger, the learner and the teacher", entity="a recipient's answered booking",
                      expected="404 practice_not_found on response and receipt, 404 practice_command_not_found on the command, for all three non-recipients; the private note and phone never cross")

        async def learner_closure():
            d = await fx.round45(conn)
            s = m05.svc(conn)
            bt = await fx.booking45(conn, d, d["teacher"])
            value = await m05.confirm(conn, s, d["teacher"], bt, qualify=False)
            await fx.tombstone_subject(conn, d["learner"])
            async with conn.transaction():
                await s.process_receipt(value["receipt_ref"])
            fx.require((await m05.receipt(conn, s, d["teacher"], value["receipt_ref"]))["state"] == "not_counted")
            fx.require((await m05.continuation(conn, value["receipt_ref"]))["state"] == "completed")
            fx.require(await m05.issuance(conn, d["round"]) is None and await m05.credentials_of(conn, str(d["learner"]), d["family"]) == [])
            return "learner closed between R and Q: terminal not_counted, no diploma"
        await fx.case(results, "recipient.AC08_learner_closure_between_r_and_q_is_terminal_not_counted", learner_closure,
                      action="teacher R, learner account tombstoned, Q", entity="a fresh 45-minute round",
                      expected="not_counted, continuation completed, no credential")

        async def recipient_closure():
            d = await fx.round45(conn)
            s = m05.svc(conn)
            first = await m05.peer(conn, d)
            value = await m05.confirm(conn, s, first, await fx.booking45(conn, d, first))
            fx.require((await m05.counts(conn, d))["diploma_peers"] == 1)
            await fx.tombstone_subject(conn, first)
            fx.require((await m05.counts(conn, d))["diploma_peers"] == 1, "the counted support survives the recipient's closure")
            try:
                await m05.receipt(conn, s, first, value["receipt_ref"])
            except PracticeError as exc:
                fx.require(exc.code == "practice_access_denied", exc.code)   # a closed account reads nothing
            else:
                raise AssertionError("a closed recipient could still read its receipt")
            evidence = await repo.one(conn, "select 1 from app.dpp_qualified_practice_evidence where round_id=%s and recipient_subject_id=%s", (d["round"], first))
            fx.require(evidence is not None, "the qualified evidence row persists")
            for _ in range(2):
                peer = await m05.peer(conn, d)
                await m05.confirm(conn, s, peer, await fx.booking45(conn, d, peer))
            issued = await m05.issuance(conn, d["round"])
            fx.require(issued is not None and str(first) in {str(r["recipient_subject_id"]) for r in await m05.branch_rows(conn, issued["id"])})
            return "closed recipient's counted answer stays frozen support; issuance includes it"
        await fx.case(results, "recipient.AC08_recipient_closure_after_counted_keeps_frozen_support", recipient_closure,
                      action="count a peer, tombstone the peer, complete with two more peers", entity="a fresh 45-minute round",
                      expected="support 1 survives the closure and the frozen branches include the closed recipient")
    return results
