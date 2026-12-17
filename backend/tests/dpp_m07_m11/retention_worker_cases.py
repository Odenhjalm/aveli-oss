"""Real automatic worker discovery, retry and stop-mode checks."""

import asyncio
import sys
from app.services import practice_report_purge_worker as worker
from app.repositories import practice_report_retention as repo
from tests.dpp_m02_m04.fixtures import require,check


async def run(conn,connect=None):
    require(conn.info.host=="127.0.0.1" and conn.info.port==55497)
    results=[]
    state=sys.modules["retention_cases"].STATE
    s=list(x for k,x in state.items() if k!="note")[1]
    r=s["report"]["id"]

    async def retry_and_discovery():
        from retention_cases import erase
        await erase(conn,s)
        # A real transaction rollback models a crash after mutation but before
        # commit. The authoritative order remains and retry discovers it.
        try:
            async with conn.transaction():
                await worker.purge_report(conn,r)
                raise RuntimeError("synthetic_crash")
        except RuntimeError: pass
        require(bool(await repo.one(conn,"select 1 from app.dpp_report_revision_bodies b join app.dpp_report_revisions v on v.id=b.revision_id where v.report_id=%s",(r,))))
        counts=await worker.run_once(batch_size=1)
        require(counts.get("purged",0)>=1)
        require(not await repo.one(conn,"select 1 from app.dpp_report_revision_bodies b join app.dpp_report_revisions v on v.id=b.revision_id where v.report_id=%s",(r,)))
        n=(await repo.one(conn,"select count(*) as n from app.dpp_body_purge_events where target_ref=%s",(r,)))["n"]
        await worker.run_once(batch_size=1)
        require((await repo.one(conn,"select count(*) as n from app.dpp_body_purge_events where target_ref=%s",(r,)))["n"]==n)
        require(worker.SWEEP_SECONDS<=3600)
    await check(results,"m11.worker_restart_rolls_back_and_durable_sweep_retries",retry_and_discovery)

    async def lifecycle():
        await worker.start_worker(verification_mode=True)
        task=worker._task
        await worker.start_worker(verification_mode=True)
        require(worker._task is task)
        worker.wakeup()
        await asyncio.sleep(0)
        await worker.stop_worker()
        require(task.done() and worker._task is None)
    await check(results,"m11.worker_verification_mode_and_clean_stop",lifecycle)
    return results
