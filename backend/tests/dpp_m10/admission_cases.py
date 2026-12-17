"""Disjoint A20 / case-granted A12 / recipient-only A13 and denial paths."""

from uuid import uuid4

from app.repositories import practice_reports as repo
from app.services.practice_reflection_registry import CURRENT_HI_REFS, load_adopted_definitions
from tests.dpp_m05 import fixtures as m05
from tests.dpp_m07_m11.retention_cases import make_report
from .fixtures import BASE, auth_users, case, client, frozen, get, grant, headers, quality_data, revoke, teacher_issue


async def staff_record(conn, holder):
    # The second adopted family isolates these staff-body admission facts from
    # the quality module's independently and actually issued diploma.
    entry = [x for x in load_adopted_definitions() if x["definition_ref"] in CURRENT_HI_REFS][1]
    record = await make_report(conn, entry)
    d = record["d"]
    binding, case_ref, grant_ref = uuid4(), uuid4(), uuid4()
    field = record["fields"][0]
    report, revision = record["report"]["id"], record["revision"]
    async with conn.transaction():
        await conn.execute("""insert into app.dpp_report_responsible_bindings
            (id,subject_id,owner_identity,authority_ref,decision_sha256,identity_verification_ref,
             registrar_subject_id,registration_authority_ref,command_id)
            values(%s,%s,'person:owner','synthetic-c3-person-binding',%s,'synthetic-identity',%s,
                   'synthetic-local-registration',%s)""", (binding, d["admin"], "1"*64, d["teacher"], uuid4()))
        await conn.execute("""insert into app.dpp_report_read_cases
            (id,binding_id,purpose,policy_ref,decision_ref,registrar_subject_id,command_id)
            values(%s,%s,'report_review',%s,'synthetic-case',%s,%s)""",
                           (case_ref, binding, d["policy_ref"], d["teacher"], uuid4()))
        await conn.execute("""insert into app.dpp_report_case_targets(case_id,report_id,revision_id,field_id)
                              values(%s,%s,%s,%s)""", (case_ref, report, revision, field))
        await conn.execute("""insert into app.dpp_report_read_grants
            (id,case_id,binding_id,reviewer_subject_id,starts_at,ends_at,decision_ref,
             registrar_subject_id,command_id,registered_at)
            values(%s,%s,%s,%s,statement_timestamp(),statement_timestamp()+interval '1 hour',
                   'synthetic-staff-grant',%s,%s,statement_timestamp())""",
                           (grant_ref, case_ref, binding, holder, d["teacher"], uuid4()))
        await conn.execute("""insert into app.dpp_report_grant_targets(grant_id,case_id,report_id,revision_id,field_id)
                              values(%s,%s,%s,%s,%s)""", (grant_ref, case_ref, report, revision, field))
        # Rehearse the existing M04 staff route on this owned DB. Restore the
        # exact original control after the case; no external service is touched.
    return d, record, f"/practice/report-access/cases/{case_ref}/reports/{report}/revisions/{revision}"


def denied_quality(response):
    assert set(response) == {"detail"}
    detail = response["detail"]
    assert set(detail) == {"code", "facts", "message"} and detail["facts"] == {}
    assert detail["code"] == "practice_access_denied" and isinstance(detail["message"], str) and detail["message"].strip()
    return response


async def run(conn, connect=None):
    assert conn.info.host == "127.0.0.1" and conn.info.dbname.startswith("aveli_sl20_m10_")
    results = []
    d, booking, original = await teacher_issue(conn)
    ref = str(original[0]["id"])
    path = BASE + "/" + ref
    quality_reader, staff_only = d["admin"], await m05.subject(conn, d, role="admin")
    closed_admin = await m05.subject(conn, d, role="admin")
    await auth_users(conn, quality_reader, staff_only, closed_admin, d["teacher"], d["provider"])
    async with client() as http:
        async def denying_reads():
            refusals = []
            for uri in (BASE, path, BASE + "/" + str(uuid4())):
                await get(http, None, uri, 401)
                for actor in (quality_reader, staff_only):
                    refusals.append(denied_quality(await get(http, actor, uri, 403)))
            assert all(value == refusals[0] for value in refusals)
            await grant(conn, quality_reader, d["provider"])
            await get(http, d["provider"], path, 403)
            await get(http, d["teacher"], path, 403)
        await case(results, "AC02.anonymous_admin_alone_learner_and_teacher_receive_no_quality_data", denying_reads)

        granted = await grant(conn, quality_reader, quality_reader)
        async def teacher_history():
            before = await get(http, quality_reader, path)
            dto = quality_data(before)
            assert dto["own_teacher_recipient"] is True and dto["mutual_confirmation"] is False
            assert dto["relationship_presentations"] and dto["booking_refs"] == [str(booking)]
            await conn.execute("update app.auth_subjects set role='learner' where user_id=%s", (d["teacher"],))
            assert await get(http, quality_reader, path) == before and await frozen(conn, d) == original
        await case(results, "AC03.historical_own_teacher_marker_survives_role_loss", teacher_history)

        async def invalid_inputs():
            for uri, kwargs in [(BASE, {"params": {"cursor": "not-a-cursor"}}),
                                (BASE, {"params": {"extra": "x"}}), (path, {"params": {"extra": "x"}})]:
                result = await get(http, quality_reader, uri, 422, **kwargs)
                assert result["detail"]["code"] == "practice_request_invalid"
            await get(http, quality_reader, BASE + "/" + str(uuid4()), 404)
            for uri in (BASE, path):
                assert (await http.post(uri, headers=headers(quality_reader))).status_code == 405
        await case(results, "AC02.closed_inputs_unknown_detail_and_read_only_routes", invalid_inputs)

        async def separate_journals():
            staff_d, record, staff_url = await staff_record(conn, staff_only)
            control = await repo.one(conn, "select * from app.dpp_report_access_control where id=1")
            try:
                await conn.execute("""update app.dpp_report_access_control set enforced_at=clock_timestamp(),
                    release_ref='synthetic-local',policy_ref=%s,authority_sha256=%s where id=1""",
                    (staff_d["policy_ref"], "2"*64))
                exact = await http.get(staff_url, headers=headers(staff_only))
                assert exact.status_code == 200 and len(exact.json()["data"]["fields"]) == 1
                assert exact.json()["data"]["fields"][0]["value"] == "SYNTHETIC_PRIVATE_BODY"
                await get(http, staff_only, path, 403)
                deny = await get(http, quality_reader, staff_url, 404)
                assert "SYNTHETIC_PRIVATE_BODY" not in str(deny)
                await get(http, quality_reader, "/practice/bookings/" + str(staff_d["booking"]) + "/reflection", 404)
                # A13 remains participant-only. A genuine recipient confirms
                # the private note exists; neither administrative grant sees it.
                notes_d = await m05.learner_round(conn)
                holder = notes_d["teacher"]
                await auth_users(conn, holder)
                notes_booking = await m05.booking(conn, notes_d, holder)
                await m05.confirm(conn, m05.svc(conn), holder, notes_booking, note="SYNTHETIC_M10_A13_PRIVATE")
                url = "/practice/bookings/" + str(notes_booking) + "/response"
                own = await http.get(url, headers=headers(holder))
                assert own.status_code == 200 and "SYNTHETIC_M10_A13_PRIVATE" in own.text
                for reader in (quality_reader, staff_only):
                    denied = await http.get(url, headers=headers(reader))
                    assert denied.status_code == 404 and "SYNTHETIC_M10_A13_PRIVATE" not in denied.text
                dto = await get(http, quality_reader, path)
                assert "SYNTHETIC_PRIVATE_BODY" not in str(dto) and "SYNTHETIC_M10_A13_PRIVATE" not in str(dto)
            finally:
                await conn.execute("""update app.dpp_report_access_control set enforced_at=%s,release_ref=%s,
                    policy_ref=%s,authority_sha256=%s where id=1""",
                    (control["enforced_at"], control["release_ref"], control["policy_ref"], control["authority_sha256"]))
        await case(results, "AC04.staff_grant_and_quality_grant_do_not_open_each_others_data_or_private_note",
                   separate_journals)

        async def revoked_and_closed():
            await get(http, quality_reader, path)
            second_grant = await grant(conn, quality_reader, quality_reader)
            await revoke(conn, quality_reader, quality_reader, granted)
            await get(http, quality_reader, path)
            await revoke(conn, quality_reader, quality_reader, second_grant)
            refusals = [denied_quality(await get(http, quality_reader, uri, 403))
                        for uri in (BASE, path, BASE + "/" + str(uuid4()))]
            assert all(value == refusals[0] for value in refusals)
            await grant(conn, quality_reader, closed_admin)
            await get(http, closed_admin, path)
            await conn.execute("""update app.auth_subjects set deletion_state='deletion_requested',
                deletion_requested_at=clock_timestamp() where user_id=%s""", (closed_admin,))
            await get(http, closed_admin, path, 401)
            assert await frozen(conn, d) == original
        await case(results, "AC03.next_read_honours_explicit_revoke_and_account_closure", revoked_and_closed)
    return results
