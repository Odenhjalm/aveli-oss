"""Real PostgreSQL M11 proofs; owned local synthetic database only."""

import asyncio
from uuid import uuid4
from datetime import datetime, timezone, timedelta

from app.schemas.practice_reports import ReflectionWriteV2, ConfirmationWrite
from app.services.practice_reflection_registry import load_adopted_definitions, CURRENT_HI_REFS
from app.services import practice_report_retention as service
from app.repositories import practice_report_retention as repo
from tests.dpp_m02_m04.fixtures import report_fixture, response_fixture, svc, tx, require, refused, check

STATE = {}


async def make_report(conn,entry):
    d = await report_fixture(conn,entry)
    empty=ReflectionWriteV2(command_id=uuid4(),expected_revision=None,template_ref=entry["definition_ref"],variant_id=None,answers={})
    view,_=await tx(conn,lambda:svc(conn).reflection_write(str(d["provider"]),d["booking"],empty))
    variant=entry["definition_json"]["variants"][0]
    payload=ReflectionWriteV2(command_id=uuid4(),expected_revision=view["revision_ref"],template_ref=entry["definition_ref"],
      variant_id=variant["variant_id"],answers={f["field_id"]:"SYNTHETIC_PRIVATE_BODY" for f in variant["fields"]})
    current,_=await tx(conn,lambda:svc(conn).reflection_write(str(d["provider"]),d["booking"],payload))
    report=await repo.one(conn,"select * from app.dpp_practice_reports where booking_id=%s",(d["booking"],))
    return dict(d=d,entry=entry,report=report,empty=view["revision_ref"],revision=current["revision_ref"],fields=[f["field_id"] for f in variant["fields"]],payload=payload)


async def erase(conn,s,revision=None,field=None):
    return await conn.execute("select app.dpp_erase_report(%s,%s,%s,%s,'synthetic-erasure',%s)",
      (s["d"]["provider"],s["report"]["id"],revision,field,uuid4()))


async def run(conn,connect=None):
    require(conn.info.host=="127.0.0.1" and conn.info.port==55497)
    results=[]
    entries=[x for x in load_adopted_definitions() if x["definition_ref"] in CURRENT_HI_REFS]
    for entry in entries:
        s=await make_report(conn,entry)
        STATE[str(entry["family_id"])]=s
    s=next(iter(STATE.values())); r=s["report"]["id"]

    async def clocks():
        for original,expected in (("2024-02-29T12:30:00Z","2025-02-28T12:30:00+00:00"),("2025-01-31T12:30:00Z","2026-01-31T12:30:00+00:00")):
            row=await repo.one(conn,"select app.dpp_add_utc_months(%s,12) as x",(original,))
            require(row["x"].isoformat()==expected)
        before=await repo.report_policy(conn,r)
        replay,yes=await tx(conn,lambda:svc(conn).reflection_write(str(s["d"]["provider"]),s["d"]["booking"],s["payload"]))
        require(yes)
        after=await repo.report_policy(conn,r)
        require(before["first_saved_at"]==after["first_saved_at"] and before["expires_at"]==after["expires_at"])
        require(after["first_saved_at"]<=(await repo.one(conn,"select saved_at from app.dpp_report_revisions where id=%s",(s["empty"],)))["saved_at"])
        require((await tx(conn,lambda:service.purge_report(conn,r))).status=="not_due")
    await check(results,"m11.calendar_empty_anchor_replay_no_reset",clocks)

    async def partial():
        await erase(conn,s,s["revision"],s["fields"][0])
        result=await tx(conn,lambda:service.purge_report(conn,r))
        require(result.status=="purged")
        require(not await repo.one(conn,"select 1 from app.dpp_report_field_bodies where revision_id=%s and field_id=%s",(s["revision"],s["fields"][0])))
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_field_bodies where revision_id=%s and field_id=%s",(s["revision"],s["fields"][1]))))
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_revision_bodies where revision_id=%s",(s["revision"],))))
        count=(await repo.one(conn,"select count(*) as n from app.dpp_body_purge_events where target_ref=%s",(r,)))["n"]
        require((await tx(conn,lambda:service.purge_report(conn,r))).status=="already_purged")
        require((await repo.one(conn,"select count(*) as n from app.dpp_body_purge_events where target_ref=%s",(r,)))["n"]==count)
        await erase(conn,s,s["empty"])
        await tx(conn,lambda:service.purge_report(conn,r))
        require(not await repo.one(conn,"select 1 from app.dpp_report_revision_bodies where revision_id=%s",(s["empty"],)))
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_restore_suppressions where report_id=%s and revision_id=%s and field_id is null",(r,s["empty"]))))
    await check(results,"m11.partial_scope_empty_revision_and_idempotency",partial)

    async def concurrency():
        await erase(conn,s)
        connections=[await connect(),await connect()]
        try:
            results_=await asyncio.gather(*(tx(c,lambda c=c:service.purge_report(c,r)) for c in connections))
            require(sum(x.status=="purged" for x in results_)==1)
            require(sum(x.status=="already_purged" for x in results_)==1)
        finally:
            for c in connections: await c.close()
        require(not await repo.one(conn,"select 1 from app.dpp_report_revision_bodies b join app.dpp_report_revisions v on v.id=b.revision_id where v.report_id=%s",(r,)))
        require(bool(await repo.one(conn,"select 1 from app.dpp_commands where result_ref=%s",(s["revision"],))))
        require(bool(await repo.one(conn,"select 1 from app.credentials where id=%s",(s["d"]["credential"],))))
        await refused(lambda:tx(conn,lambda:svc(conn).reflection_write(str(s["d"]["provider"]),s["d"]["booking"],s["payload"])))
    await check(results,"m11.concurrent_whole_purge_preserves_commands_credentials",concurrency)

    async def marker_and_dependencies():
        async with conn.transaction():
            await conn.execute("update app.dpp_report_restore_suppressions set purged_at=statement_timestamp()-interval '91 days',expires_at=statement_timestamp()-interval '1 day' where report_id=%s",(r,))
        await tx(conn,lambda:service.purge_report(conn,r))
        markers=await repo.many(conn,"select incident_ref,next_review_at,pending_restore,backup_horizon_verified_at from app.dpp_report_restore_suppressions where report_id=%s",(r,))
        require(markers and all(x["incident_ref"] and x["next_review_at"] and x["pending_restore"] and x["backup_horizon_verified_at"] is None for x in markers))
        deps=await repo.many(conn,"select * from app.dpp_report_skeleton_dependencies where report_id=%s",(r,))
        require(any(x["dependency_kind"]=="booking" and "reset" in x["owner_ref"] for x in deps))
        require(any(x["dependency_kind"]=="idempotency" for x in deps))
        await conn.execute("update app.dpp_report_restore_suppressions set backup_horizon_verified_at=clock_timestamp() where report_id=%s",(r,))
        await tx(conn,lambda:service.purge_report(conn,r))
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_restore_suppressions where report_id=%s",(r,))))
        await conn.execute("update app.dpp_report_restore_suppressions set pending_restore=false where report_id=%s",(r,))
        await tx(conn,lambda:service.purge_report(conn,r))
        require(not await repo.one(conn,"select 1 from app.dpp_report_restore_suppressions where report_id=%s",(r,)))
        require(not await repo.one(conn,"select 1 from app.dpp_report_skeleton_dependencies where report_id=%s and dependency_kind='restore'",(r,)))
    await check(results,"m11.suppression_unknown_blocks_until_positive_proof_dependency_review",marker_and_dependencies)

    async def notes():
        d=await response_fixture(conn)
        payload=ConfirmationWrite(command_id=uuid4(),held_as_booked=True,recommends_provider=True,not_family_attestation=True,note="SYNTHETIC_PRIVATE_NOTE")
        await tx(conn,lambda:svc(conn).response_write(str(d["recipient_actor"]),d["booking"],payload))
        note=await repo.one(conn,"select n.id,n.response_event_id,n.policy_ref from app.dpp_response_note_revisions n join app.dpp_response_events e on e.id=n.response_event_id where e.booking_id=%s",(d["booking"],))
        require((await tx(conn,lambda:service.purge_note(conn,note["id"]))).status=="blocked_policy")
        require(bool(await repo.one(conn,"select 1 from app.dpp_response_note_bodies where revision_id=%s",(note["id"],))))
        # Authoritative accepted account cutoff, without inventing a duration.
        await conn.execute("select app.dpp_lock_subjects(array[%s]::uuid[])",(d["recipient_actor"],))
        await conn.execute("insert into app.dpp_report_account_cutoffs(subject_id,cutoff_at,source_state) values(%s,clock_timestamp(),'deletion_requested')",(d["recipient_actor"],))
        require((await tx(conn,lambda:service.purge_note(conn,note["id"]))).status=="purged")
        require((await tx(conn,lambda:service.purge_note(conn,note["id"]))).status=="already_purged")
        require(bool(await repo.one(conn,"select 1 from app.dpp_response_events where id=%s",(note["response_event_id"],))))
        require(not await repo.one(conn,"select 1 from app.dpp_response_note_bodies where revision_id=%s",(note["id"],)))
        STATE["note"]=note
    await check(results,"m11.a13_missing_clock_blocked_own_closure_preserves_a08",notes)
    return results
