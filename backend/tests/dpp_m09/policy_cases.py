"""DPP-M09 qualification policy at the 45-minute pin: 3/1 paths, distinct recipients,
training, wrong family, admin alone, the four mixed-ground combinations, later status
loss, and the preserved older pin. Real M03/M04/M05 services on the owned database."""

from uuid import uuid4

from app.repositories import practice_reports as repo
from app.services import diploma_requirements as requirements_service
from app.services import practice_response_worker
from app.services.practice_booking_service import PracticeError
from tests.dpp_m02_m04.fixtures import revoke_peer
from tests.dpp_m05 import fixtures as m05
from tests.dpp_m09 import fixtures as fx


async def set_role(conn, user, role):
    async with conn.transaction():
        await conn.execute("update app.auth_subjects set role=%s where user_id=%s", (role, user))


async def qualification_rows(conn, booking_ref):
    return await repo.many(conn, """select q.branch from app.dpp_recipient_qualifications q
        join app.dpp_recipient_admissions a on a.id=q.admission_id where a.booking_id=%s order by a.check_order,q.branch""", (booking_ref,))


async def run(conn, connect=None):
    results = []

    async def pin_refuses_other_lengths():
        d = await fx.round45(conn)
        await fx.offer45(conn, d, hours=6)
        for minutes in (30, 60):
            try:
                await fx.slot45(conn, d, hours=9, minutes=minutes)
            except PracticeError as exc:
                fx.require(exc.code == "practice_time_invalid", exc.code)
            else:
                raise AssertionError("a %d-minute slot was admitted under a 45-minute pin" % minutes)
        slot = await fx.slot45(conn, d, hours=9, minutes=45)
        fx.require(slot["slot_ref"])
        return "30 and 60 refused with practice_time_invalid; 45 admitted"
    await fx.case(results, "policy.AC01_45_minute_pin_refuses_30_minute_slot", pin_refuses_other_lengths,
                  action="slot_create 30, 60 and 45 minutes under a 45-minute pin", entity="a fresh 45-minute round",
                  expected="only the pinned length is admitted")

    async def teacher_alternative_via_worker():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        bt = await fx.booking45(conn, d, d["teacher"])
        value = await m05.confirm(conn, s, d["teacher"], bt, qualify=False)   # R only: the durable worker performs Q
        fx.require(value["state"] == "received_not_counted" and value["processing"] == "retry_pending", value.get("state"))
        fx.require(await m05.issuance(conn, d["round"]) is None)
        counts = await practice_response_worker.run_once()
        receipt = await m05.receipt(conn, s, d["teacher"], value["receipt_ref"])
        fx.require(receipt["state"] == "counted", receipt.get("state"))
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None and issued["status"] == "active")
        rows = await m05.branch_rows(conn, issued["id"])
        fx.require([(r["branch"], str(r["recipient_subject_id"])) for r in rows] == [("teacher", str(d["teacher"]))])
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1)
        await practice_response_worker.run_once()
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1 and await fx.issued_events(conn, issued["id"]) == ["issued"])
        return "worker counted the teacher's receipt and issued once; completed=" + str(counts)
    await fx.case(results, "policy.AC01_AC04_teacher_recipient_alternative_path_issues_once_via_worker", teacher_alternative_via_worker,
                  action="teacher R through response_write, Q through practice_response_worker.run_once", entity="a fresh 45-minute round",
                  expected="one teacher branch, exactly one credential, idempotent second sweep")

    async def distinct_recipients():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        first = await m05.peer(conn, d)
        b1 = await fx.booking45(conn, d, first)
        b2 = await fx.booking45(conn, d, first)
        await m05.confirm(conn, s, first, b1)
        await m05.confirm(conn, s, first, b2)
        fx.require((await m05.counts(conn, d))["diploma_peers"] == 1, "the same recipient counts once")
        fx.require(await m05.issuance(conn, d["round"]) is None)
        second, third = await m05.peer(conn, d), await m05.peer(conn, d)
        await m05.confirm(conn, s, second, await fx.booking45(conn, d, second))
        fx.require((await m05.counts(conn, d))["diploma_peers"] == 2 and await m05.issuance(conn, d["round"]) is None)
        await m05.confirm(conn, s, third, await fx.booking45(conn, d, third))
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None)
        rows = await m05.branch_rows(conn, issued["id"])
        fx.require(len(rows) == 3 and len({str(r["recipient_subject_id"]) for r in rows}) == 3)
        return "same peer twice counts once; three distinct peers issue"
    await fx.case(results, "policy.AC01_distinct_recipients_same_peer_twice_counts_once", distinct_recipients,
                  action="two confirmations by one peer, then two more peers", entity="a fresh 45-minute round",
                  expected="1, 2, then issuance with three distinct recipients")

    async def training_not_counted():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        plain = await fx.member(conn)
        b = await fx.booking45(conn, d, plain)
        value = await m05.confirm(conn, s, plain, b)
        fx.require(value["state"] == "not_counted" and "träning" in value["presentation"]["body"], value.get("state"))
        fx.require(not await repo.one(conn, "select 1 from app.dpp_continuations where receipt_id=%s", (value["receipt_ref"],)))
        peer = await m05.peer(conn, d)
        negative = await m05.confirm(conn, s, peer, await fx.booking45(conn, d, peer), held_as_booked=False)
        fx.require(negative["state"] == "not_counted")
        fx.require(await m05.counts(conn, d) == {"legacy": 0, "diploma_peers": 0, "teacher": 0} and await m05.issuance(conn, d["round"]) is None)
        return "plain member and a negative answer are training; no evidence, no job"
    await fx.case(results, "policy.AC04_training_answer_not_counted", training_not_counted,
                  action="confirmation by a member without any ground and a negative answer by a peer", entity="a fresh 45-minute round",
                  expected="not_counted with training text, no continuation, zero counts")

    async def wrong_family():
        d = await fx.round45(conn)
        other = await m05.learner_round(conn)
        holder = await fx.member(conn)
        await m05.peer_credential(conn, other, holder)
        value = await m05.confirm(conn, m05.svc(conn), holder, await fx.booking45(conn, d, holder))
        fx.require(value["state"] == "not_counted" and "träning" in value["presentation"]["body"])
        fx.require(await qualification_rows(conn, (await repo.one(conn, "select booking_id from app.dpp_response_receipts where id=%s", (value["receipt_ref"],)))["booking_id"]) == [])
        fx.require((await m05.counts(conn, d))["diploma_peers"] == 0)
        return "an active diploma in another family is training"
    await fx.case(results, "policy.AC04_wrong_family_credential_not_counted", wrong_family,
                  action="confirmation by a holder whose only active diploma is in another family", entity="a fresh 45-minute round",
                  expected="not_counted, no qualification rows, zero counts")

    async def admin_alone():
        d = await fx.round45(conn)
        admin = await fx.member(conn, role="admin")
        b = await fx.booking45(conn, d, admin)
        value = await m05.confirm(conn, m05.svc(conn), admin, b)
        fx.require(value["state"] == "not_counted" and "träning" in value["presentation"]["body"])
        checkpoints = [a["checkpoint"] for a in await repo.many(conn, "select checkpoint from app.dpp_recipient_admissions where booking_id=%s order by check_order", (b,))]
        fx.require(checkpoints == ["accept", "response"] and await qualification_rows(conn, b) == [])
        return "admin role is no teacher ground"
    await fx.case(results, "policy.AC04_admin_alone_not_counted", admin_alone,
                  action="confirmation by an admin without teacher role or family diploma", entity="a fresh 45-minute round",
                  expected="not_counted; both admissions recorded without any qualification")

    async def teacher_then_diploma():
        d = await fx.round45(conn)
        t = await fx.member(conn, role="teacher")
        b = await fx.booking45(conn, d, t)                 # accept captures teacher
        await set_role(conn, t, "learner")
        await m05.peer_credential(conn, d, t)              # response finds only diploma_peers
        value = await m05.confirm(conn, m05.svc(conn), t, b)
        fx.require(value["state"] == "not_counted" and "träning" in value["presentation"]["body"])
        fx.require(await m05.counts(conn, d) == {"legacy": 0, "diploma_peers": 0, "teacher": 0})
        return "teacher at accept, diploma at response: no common branch"
    await fx.case(results, "policy.AC05_teacher_at_accept_diploma_at_response_is_training", teacher_then_diploma,
                  action="accept as teacher, respond with only a family diploma", entity="a fresh 45-minute round", expected="training, zero contribution")

    async def diploma_then_teacher():
        d = await fx.round45(conn)
        p = await m05.subject(conn, d)
        cid, _ = await m05.peer_credential(conn, d, p)
        b = await fx.booking45(conn, d, p)                 # accept captures diploma_peers
        await revoke_peer(conn, cid, d["admin"])
        await set_role(conn, p, "teacher")                 # response finds only teacher
        value = await m05.confirm(conn, m05.svc(conn), p, b)
        fx.require(value["state"] == "not_counted" and "träning" in value["presentation"]["body"])
        fx.require(await m05.counts(conn, d) == {"legacy": 0, "diploma_peers": 0, "teacher": 0})
        return "diploma at accept, teacher at response: no common branch"
    await fx.case(results, "policy.AC05_diploma_at_accept_teacher_at_response_is_training", diploma_then_teacher,
                  action="accept with a family diploma, respond with only the teacher role", entity="a fresh 45-minute round", expected="training, zero contribution")

    async def both_then_teacher():
        d = await fx.round45(conn)
        t = await fx.member(conn, role="teacher")
        cid, _ = await m05.peer_credential(conn, d, t)      # both grounds at accept
        b = await fx.booking45(conn, d, t)
        await revoke_peer(conn, cid, d["admin"])            # teacher only at response
        value = await m05.confirm(conn, m05.svc(conn), t, b)
        fx.require((await m05.receipt(conn, m05.svc(conn), t, value["receipt_ref"]))["state"] == "counted")
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None)
        rows = await m05.branch_rows(conn, issued["id"])
        fx.require([(r["branch"], str(r["recipient_subject_id"])) for r in rows] == [("teacher", str(t))], rows)
        fx.require(await m05.counts(conn, d) == {"legacy": 0, "diploma_peers": 0, "teacher": 1})
        return "only the common teacher branch carried the answer"
    await fx.case(results, "policy.AC05_both_at_accept_teacher_only_at_response_counts_teacher_branch", both_then_teacher,
                  action="accept with both grounds, respond with the teacher role only", entity="a fresh 45-minute round",
                  expected="counted through the teacher branch alone; no diploma_peers branch")

    async def both_then_diploma():
        d = await fx.round45(conn)
        t = await fx.member(conn, role="teacher")
        await m05.peer_credential(conn, d, t)               # both grounds at accept
        b = await fx.booking45(conn, d, t)
        await set_role(conn, t, "learner")                  # diploma only at response
        value = await m05.confirm(conn, m05.svc(conn), t, b)
        fx.require((await m05.receipt(conn, m05.svc(conn), t, value["receipt_ref"]))["state"] == "counted")
        fx.require(await m05.counts(conn, d) == {"legacy": 0, "diploma_peers": 1, "teacher": 0})
        fx.require(await m05.issuance(conn, d["round"]) is None)
        return "only the common diploma_peers branch carried the answer: 1 of 3, no diploma"
    await fx.case(results, "policy.AC05_both_at_accept_diploma_only_at_response_counts_peer_branch", both_then_diploma,
                  action="accept with both grounds, respond with the family diploma only", entity="a fresh 45-minute round",
                  expected="one diploma_peers contribution, no teacher branch, no issuance")

    async def later_status_loss():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        first = await m05.subject(conn, d)
        cid, _ = await m05.peer_credential(conn, d, first)
        value = await m05.confirm(conn, s, first, await fx.booking45(conn, d, first))
        fx.require((await m05.counts(conn, d))["diploma_peers"] == 1)
        await revoke_peer(conn, cid, d["admin"])            # later loss of the peer's diploma
        fx.require((await m05.counts(conn, d))["diploma_peers"] == 1, "historical support survives the later loss")
        fx.require((await m05.receipt(conn, s, first, value["receipt_ref"]))["state"] == "counted")
        for _ in range(2):
            peer = await m05.peer(conn, d)
            await m05.confirm(conn, s, peer, await fx.booking45(conn, d, peer))
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None and str(first) in {str(r["recipient_subject_id"]) for r in await m05.branch_rows(conn, issued["id"])})
        # Teacher half: a counted teacher answer issues at once, so the later loss is after issuance; the
        # frozen teacher branch and the credential stand when the role and membership are gone.
        d2 = await fx.round45(conn)
        bt = await fx.booking45(conn, d2, d2["teacher"])
        await m05.confirm(conn, s, d2["teacher"], bt)
        issued2 = await m05.issuance(conn, d2["round"])
        fx.require(issued2 is not None)
        await set_role(conn, d2["teacher"], "learner")
        async with conn.transaction():
            await conn.execute("update app.memberships set status='inactive' where user_id=%s", (d2["teacher"],))
        frozen_counts = await requirements_service.repo.qualification_counts(conn, round_id=str(d2["round"]), pin_id=str(d2["pin"]), credential_id=str(issued2["id"]))
        fx.require(frozen_counts == {"legacy": 0, "diploma_peers": 0, "teacher": 1}, frozen_counts)
        fx.require([(r["branch"], str(r["recipient_subject_id"])) for r in await m05.branch_rows(conn, issued2["id"])] == [("teacher", str(d2["teacher"]))])
        fx.require((await m05.issuance(conn, d2["round"]))["status"] == "active" and await fx.issued_events(conn, issued2["id"]) == ["issued"])
        frozen = await requirements_service.learner_read(conn, subject_id=str(d2["learner"]), family_id=str(d2["family"]))
        fx.require(frozen["diploma_progress"]["state"] == "issued")
        return "revoked peer diploma after a counted answer kept the support and froze into the branches; a teacher's role and membership loss after issuance left the frozen teacher branch and credential"
    await fx.case(results, "policy.AC05_later_status_loss_after_valid_answer_keeps_support", later_status_loss,
                  action="revoke the first peer's diploma after a counted answer, then complete with two more peers; a teacher loses role and membership after issuing",
                  entity="two fresh 45-minute rounds",
                  expected="peer support stays 1 and the peer is among the three frozen branches; the teacher branch and credential stand after the loss")

    async def older_pin_preserved():
        d = await fx.round45(conn)
        newer = await fx.publish_version(conn, d["family"], d["teacher"], minutes=60, version_number=2, label="M09 senare version 60")
        current = await requirements_service.learner_read(conn, subject_id=str(d["learner"]), family_id=str(d["family"]))
        fx.require(current["read_state"] == "pinned" and current["diploma_progress"]["requirements_version_ref"] == str(d["requirement_version"]), current.get("read_state"))
        await fx.offer45(conn, d, hours=6)
        try:
            await fx.slot45(conn, d, hours=9, minutes=60)
        except PracticeError as exc:
            fx.require(exc.code == "practice_time_invalid")
        else:
            raise AssertionError("the newer 60-minute length was admitted for an older 45-minute pin")
        bt = await fx.booking45(conn, d, d["teacher"])
        await m05.confirm(conn, m05.svc(conn), d["teacher"], bt)
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None and str(issued["pass_binding_id"]) == str(d["pass_binding"]))
        chain = await requirements_service.repo.round_chain(conn, str(d["round"]))
        fx.require(str(chain["version"]["id"]) == str(d["requirement_version"]) and chain["version"]["required_duration_minutes"] == 45)
        fx.require(str(newer["id"]) != str(d["requirement_version"]))
        return "head moved to a 60-minute v2; the learner stayed on the 45-minute pin through issuance"
    await fx.case(results, "policy.AC06_older_pin_preserved_after_new_version_publication", older_pin_preserved,
                  action="publish a 60-minute version after the pin, read, book 45, issue through a teacher", entity="a fresh 45-minute round",
                  expected="the pinned 45-minute version governs slots, reads and the issuance binding")
    return results
