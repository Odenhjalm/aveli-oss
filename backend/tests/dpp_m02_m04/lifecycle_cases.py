"""Current-cutoff and read/revoke race proofs; run after report HTTP cases."""

import asyncio
import sys
from uuid import uuid4
from app.repositories import practice_reports as repo, practice_bookings
from tests.dpp_m02_m04.fixtures import svc, require, refused, check, tx


async def run(conn, connect=None):
    results = []
    state = getattr(sys.modules.get("report_cases"), "STATE", {})
    require("staff" in state)
    value = state["staff"]
    d = value["d"]
    r = value["report"]
    rev = value["revision"]
    case = value["case"]
    grant = value["grant"]

    async def exact_scope_and_windows():
        other = next(
            x
            for key, x in state.items()
            if key != "staff" and x["report"]["id"] != r["id"]
        )
        await refused(
            lambda: svc(conn).staff_read_after_commit(
                str(d["admin"]), case, other["report"]["id"], other["revision"]
            ),
            "practice_not_found",
        )
        old = await repo.one(
            conn,
            "select id from app.dpp_report_revisions where report_id=%s order by ordinal limit 1",
            (r["id"],),
        )
        await refused(
            lambda: svc(conn).staff_read_after_commit(
                str(d["admin"]), case, r["id"], old["id"]
            ),
            "practice_not_found",
        )
        isolated = uuid4()
        async with conn.transaction():
            await conn.execute(
                """insert into app.dpp_report_read_cases(id,binding_id,purpose,policy_ref,decision_ref,registrar_subject_id,command_id)
              values(%s,%s,'report_review',%s,'synthetic-window-case',%s,%s)""",
                (isolated, value["binding"], d["policy_ref"], d["teacher"], uuid4()),
            )
            await conn.execute(
                "insert into app.dpp_report_case_targets(case_id,report_id,revision_id,field_id) values(%s,%s,%s,%s)",
                (isolated, r["id"], rev, value["field"]),
            )
            for starts, ends, registered in [(1, 2, 0), (-2, -1, -3)]:
                gid = uuid4()
                await conn.execute(
                    """insert into app.dpp_report_read_grants
                  (id,case_id,binding_id,reviewer_subject_id,starts_at,ends_at,registered_at,decision_ref,registrar_subject_id,command_id)
                  values(%s,%s,%s,%s,statement_timestamp()+make_interval(hours=>%s),statement_timestamp()+make_interval(hours=>%s),
                    statement_timestamp()+make_interval(hours=>%s),'synthetic-window',%s,%s)""",
                    (
                        gid,
                        isolated,
                        value["binding"],
                        d["recipient"],
                        starts,
                        ends,
                        registered,
                        d["teacher"],
                        uuid4(),
                    ),
                )
                await conn.execute(
                    "insert into app.dpp_report_grant_targets(grant_id,case_id,report_id,revision_id,field_id) values(%s,%s,%s,%s,%s)",
                    (gid, isolated, r["id"], rev, value["field"]),
                )
        await refused(
            lambda: svc(conn).staff_read_after_commit(
                str(d["recipient"]), isolated, r["id"], rev
            ),
            "practice_not_found",
        )
        require(
            (
                await svc(conn).staff_read_after_commit(
                    str(d["admin"]), isolated, r["id"], rev
                )
            )["fields"]
        )
        await conn.execute(
            "select app.dpp_close_report_case(%s,%s,%s)",
            (d["admin"], isolated, "synthetic-owner-close"),
        )
        await refused(
            lambda: svc(conn).staff_read_after_commit(
                str(d["admin"]), isolated, r["id"], rev
            ),
            "practice_not_found",
        )
        # Deliberately corrupt only a disposable fixture to exercise the defensive
        # contradictory-identity branch; normal registration rejects this row.
        conflict = uuid4()
        async with conn.transaction():
            await conn.execute("set local session_replication_role=replica")
            await conn.execute(
                """insert into app.dpp_report_responsible_bindings
              (id,subject_id,owner_identity,authority_ref,decision_sha256,identity_verification_ref,registrar_subject_id,registration_authority_ref,command_id)
              values(%s,%s,'person:owner','synthetic-conflict',%s,'synthetic-conflict',%s,'synthetic-conflict',%s)""",
                (conflict, d["teacher"], "3" * 64, d["admin"], uuid4()),
            )
        try:
            await refused(
                lambda: svc(conn).staff_read_after_commit(
                    str(d["admin"]), case, r["id"], rev
                ),
                "practice_report_read_unavailable",
            )
        finally:
            async with conn.transaction():
                await conn.execute("set local session_replication_role=replica")
                await conn.execute(
                    "delete from app.dpp_report_responsible_bindings where id=%s",
                    (conflict,),
                )

    await check(
        results,
        "lifecycle.exact_targets_future_expired_grants_closed_case_conflicting_binding",
        exact_scope_and_windows,
    )

    async def revoke_race():
        worker = await connect()
        try:
            async with conn.transaction():
                await conn.execute(
                    "select app.dpp_revoke_report_grant(%s,%s,%s,%s)",
                    (d["admin"], grant, "synthetic-revocation", uuid4()),
                )
                pending = asyncio.create_task(
                    svc(worker).staff_read_after_commit(
                        str(d["recipient"]), case, r["id"], rev
                    )
                )
                await asyncio.sleep(0.05)
                require(not pending.done())
            await refused(lambda: pending, "practice_not_found")
            require(
                (
                    await svc(conn).staff_read_after_commit(
                        str(d["admin"]), case, r["id"], rev
                    )
                )["fields"]
            )
        finally:
            await worker.close()

    await check(results, "lifecycle.revoke_wins_inflight_read_no_body", revoke_race)

    async def simultaneous_revisions():
        from app.schemas.practice_reports import ReflectionWriteV2

        target = next(
            x
            for key, x in state.items()
            if key != "staff" and x["report"]["id"] != r["id"]
        )
        original = await repo.report(conn, target["d"]["booking"])
        variants = target["entry"]["definition_json"]["variants"]
        writers = [await connect(), await connect()]
        try:

            async def write(index):
                payload = ReflectionWriteV2(
                    command_id=uuid4(),
                    expected_revision=target["revision"],
                    template_ref=target["entry"]["definition_ref"],
                    variant_id=variants[index % len(variants)]["variant_id"],
                    answers={},
                )
                return await tx(
                    writers[index],
                    lambda: svc(writers[index]).reflection_write(
                        str(target["d"]["provider"]), target["d"]["booking"], payload
                    ),
                )

            outcomes = await asyncio.gather(write(0), write(1), return_exceptions=True)
            require(sum(isinstance(x, tuple) for x in outcomes) == 1)
            failure = next(x for x in outcomes if isinstance(x, Exception))
            require(
                getattr(
                    getattr(failure, "diag", None),
                    "message_primary",
                    getattr(failure, "code", None),
                )
                in ("dpp_report_revision_conflict", "practice_revision_conflict")
            )
            after = await repo.report(conn, target["d"]["booking"])
            require(
                (after["first_saved_at"], after["expires_at"])
                == (original["first_saved_at"], original["expires_at"])
            )
        finally:
            for writer in writers:
                await writer.close()

    await check(
        results,
        "lifecycle.simultaneous_variant_revisions_one_commit_one_conflict",
        simultaneous_revisions,
    )

    async def fieldclosure_and_whole_erasure():
        await conn.execute(
            "update app.dpp_report_field_policies set readable=false,writable=false where template_id=%s",
            (d["template"],),
        )
        own = await tx(
            conn, lambda: svc(conn).reflection_read(str(d["provider"]), d["booking"])
        )
        require(
            own["fields"] == []
            and own["variant_id"] is None
            and own["variant_label"] is None
            and own["fields_restricted"]
        )
        await refused(
            lambda: svc(conn).staff_read_after_commit(
                str(d["admin"]), case, r["id"], rev
            ),
            "practice_not_found",
        )
        await conn.execute(
            "select app.dpp_erase_report(%s,%s,null,null,%s,%s)",
            (d["provider"], r["id"], "synthetic-whole-erasure", uuid4()),
        )
        await refused(
            lambda: tx(
                conn,
                lambda: svc(conn).reflection_read(str(d["provider"]), d["booking"]),
            ),
            "practice_not_found",
        )
        before = (
            await repo.one(
                conn,
                "select count(*) as n from app.dpp_report_field_bodies where revision_id=%s",
                (rev,),
            )
        )["n"]
        require(before > 0)
        await conn.execute("select app.dpp_purge_report(%s,%s)", (r["id"], uuid4()))
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_report_field_bodies where revision_id=%s",
                    (rev,),
                )
            )["n"]
            == 0
        )

    await check(
        results,
        "lifecycle.all_fields_closed_hides_variant_and_whole_erasure_before_purge",
        fieldclosure_and_whole_erasure,
    )

    async def expiration():
        other = next(
            x
            for key, x in state.items()
            if key != "staff" and x["report"]["id"] != r["id"]
        )
        original = other["report"]
        actor = other["d"]["provider"]
        # Move the synthetic original retention anchor into the past; no application
        # writer can mutate it. Reads run under normal substrate triggers.
        async with conn.transaction():
            await conn.execute("set local session_replication_role=replica")
            await conn.execute(
                "update app.dpp_practice_reports set first_saved_at=clock_timestamp()-interval '2 years',expires_at=clock_timestamp()-interval '1 year' where id=%s",
                (original["id"],),
            )
        await refused(
            lambda: tx(
                conn,
                lambda: svc(conn).reflection_read(str(actor), other["d"]["booking"]),
            ),
            "practice_not_found",
        )
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_report_field_bodies where revision_id=%s",
                    (other["revision"],),
                )
            )["n"]
            > 0
        )
        # Account closure establishes its independent irreversible read cutoff.
        await tx(
            conn, lambda: practice_bookings.cancel(conn, other["d"]["booking"], actor)
        )
        await conn.execute(
            "update app.auth_subjects set deletion_state='deletion_requested',deletion_requested_at=clock_timestamp() where user_id=%s",
            (actor,),
        )
        require(
            bool(
                await repo.one(
                    conn,
                    "select 1 from app.dpp_report_account_cutoffs where subject_id=%s",
                    (actor,),
                )
            )
        )
        await refused(
            lambda: tx(
                conn,
                lambda: svc(conn).reflection_read(
                    str(other["d"]["teacher"]),
                    other["d"]["booking"],
                    teacher_family=other["d"]["family"],
                ),
            ),
            "practice_not_found",
        )

    await check(
        results,
        "lifecycle.expiry_and_account_closure_stop_reads_before_workers",
        expiration,
    )
    return results
