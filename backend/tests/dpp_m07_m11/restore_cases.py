"""Stale isolated backup + separately-current journal, never real users."""

import sys
from app.services import practice_report_retention as service
from app.repositories import practice_report_retention as repo
from tests.dpp_m02_m04.fixtures import require,check,tx,refused


async def run(conn,connect=None):
    require(conn.info.host=="127.0.0.1" and conn.info.port==55497)
    results=[]
    state=sys.modules["retention_cases"].STATE
    s=list(x for k,x in state.items() if k!="note")[1]
    r=s["report"]["id"]

    async def current_journal_before_access():
        from retention_cases import erase
        await erase(conn,s,s["revision"],s["fields"][0])
        journal=await service.export_restore_journal(conn)
        await tx(conn,lambda:service.purge_report(conn,r))
        # The restored snapshot predates the accepted order and contains its raw
        # answer. Fixture-only replica mode simulates backup loading with no app
        # access or jobs. Current journal remains a separate in-memory source.
        async with conn.transaction():
            await conn.execute("set local session_replication_role=replica")
            await conn.execute("delete from app.dpp_report_erasure_orders where report_id=%s",(r,))
            await conn.execute("insert into app.dpp_report_field_bodies(revision_id,field_id,field_ordinal,value) values(%s,%s,1,'SYNTHETIC_OLD_BACKUP_BODY')",(s["revision"],s["fields"][0]))
        for flags in ((False,False,False),(True,True,False),(True,False,True)):
            try:
                await service.reapply_restore_journal(conn,journal,isolated=flags[0],application_access_enabled=flags[1],downstream_jobs_enabled=flags[2])
            except ValueError as exc:
                require(str(exc)=="restore_isolation_required")
            else: raise AssertionError("Restore gate failed")
        result=await tx(conn,lambda:service.reapply_restore_journal(conn,journal,isolated=True,application_access_enabled=False,downstream_jobs_enabled=False))
        require(result.status=="restore_reapplied_access_still_closed" and result.erased>=1)
        require(not await repo.one(conn,"select 1 from app.dpp_report_field_bodies where revision_id=%s and field_id=%s",(s["revision"],s["fields"][0])))
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_field_bodies where revision_id=%s and field_id=%s",(s["revision"],s["fields"][1]))))
        repeated=await tx(conn,lambda:service.reapply_restore_journal(conn,journal,isolated=True,application_access_enabled=False,downstream_jobs_enabled=False))
        require(repeated.erased==0)
        await refused(lambda:conn.execute("insert into app.dpp_report_field_bodies(revision_id,field_id,field_ordinal,value) values(%s,%s,1,'FORBIDDEN_REINTRODUCTION')",(s["revision"],s["fields"][0])))
        require("SYNTHETIC" not in repr(journal))
    await check(results,"m11.restore_replays_current_journal_over_stale_backup_before_access",current_journal_before_access)
    return results
