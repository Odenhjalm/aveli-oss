"""W02 durable recovery, fenced leases and technical escalation on real PG."""

from uuid import uuid4
from app.schemas.practice_reports import ConfirmationWrite
from app.repositories import practice_reports as repo
from app.services import practice_response_worker as worker
from tests.dpp_m02_m04.fixtures import (
    svc,
    require,
    check,
    tx,
    response_fixture,
    verified_acceptance,
)


async def run(conn, connect=None):
    results = []
    d = await verified_acceptance(conn, await response_fixture(conn, recipient="teacher"))
    service = svc(conn)
    payload = ConfirmationWrite(
        command_id=uuid4(),
        held_as_booked=True,
        recommends_provider=True,
        not_family_attestation=True,
        note=None,
    )
    response, _ = await tx(
        conn, lambda: service.response_write(str(d["teacher"]), d["booking"], payload)
    )
    receipt = response["receipt_ref"]
    original_received = response["received_at"]

    async def commit_failures():
        before = await response_fixture(conn, recipient="teacher")
        command = ConfirmationWrite(
            command_id=uuid4(),
            held_as_booked=True,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )
        try:
            async with conn.transaction():
                await service.response_write(
                    str(before["teacher"]), before["booking"], command
                )
                raise RuntimeError("synthetic_before_r_commit")
        except RuntimeError:
            pass
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_commands where actor_subject_id=%s and command_id=%s",
                (before["teacher"], command.command_id),
            )
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_response_events where booking_id=%s",
                (before["booking"],),
            )
        )

        async def issuer_failure(connection, booking, receipt_id):
            raise RuntimeError("synthetic_inside_issuer_seam")

        failed_service = svc(conn)
        failed_service.issuer = issuer_failure
        try:
            async with conn.transaction():
                await failed_service.process_receipt(receipt)
        except RuntimeError:
            pass
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_qualified_practice_evidence where booking_id=%s",
                (d["booking"],),
            )
        )
        require(
            (await service.response_receipt(str(d["teacher"]), receipt))["received_at"]
            == original_received
        )
        require(
            (
                await repo.one(
                    conn,
                    "select state from app.dpp_continuations where receipt_id=%s",
                    (receipt,),
                )
            )["state"]
            == "ready"
        )

    await check(
        results,
        "worker.r_commit_rollback_and_last_q_failure_keep_exact_durable_receipt",
        commit_failures,
    )

    async def durable_exhaustion():
        async def technical_failure(connection, job):
            raise RuntimeError("Synthetic private marker must never be logged")

        for attempt in range(5):
            await conn.execute(
                "update app.dpp_continuations set next_attempt_at=clock_timestamp()-interval '1 second' where receipt_id=%s",
                (receipt,),
            )
            await worker.run_once(process=technical_failure)
            job = await repo.one(
                conn,
                "select * from app.dpp_continuations where receipt_id=%s",
                (receipt,),
            )
            require(
                job["state"] == "retry"
                and job["attempt_count"] == attempt + 1
                and job["lease_token"] is None
            )
        events = await repo.many(
            conn,
            "select event_kind,recovery_ref from app.dpp_response_processing_events where receipt_id=%s",
            (receipt,),
        )
        require(
            any(x["event_kind"] == "technical_escalation" for x in events)
            and all(x["recovery_ref"] is None for x in events)
        )
        actual = await service.response_receipt(str(d["teacher"]), receipt)
        require(
            actual["processing"] == "retry_pending"
            and actual["received_at"] == original_received
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_qualified_practice_evidence where booking_id=%s",
                (d["booking"],),
            )
        )

    await check(
        results,
        "worker.technical_exhaustion_escalates_but_keeps_durable_job",
        durable_exhaustion,
    )

    async def reclaim_fence():
        await conn.execute(
            "update app.dpp_continuations set next_attempt_at=clock_timestamp()-interval '1 second' where receipt_id=%s",
            (receipt,),
        )
        first = await tx(conn, lambda: worker.claim(conn, receipt, lease_seconds=10))
        require(first is not None)
        duplicate = await tx(
            conn, lambda: worker.claim(conn, receipt, lease_seconds=10)
        )
        require(duplicate is None)
        await conn.execute(
            "update app.dpp_continuations set lease_until=clock_timestamp()-interval '1 second' where receipt_id=%s",
            (receipt,),
        )
        second = await tx(conn, lambda: worker.claim(conn, receipt, lease_seconds=10))
        require(second is not None and second["lease_token"] != first["lease_token"])
        await tx(
            conn,
            lambda: service.process_receipt(receipt, lease_token=first["lease_token"]),
        )
        require(
            (
                await repo.one(
                    conn,
                    "select lease_token from app.dpp_continuations where receipt_id=%s",
                    (receipt,),
                )
            )["lease_token"]
            == second["lease_token"]
        )
        await conn.execute(
            "update app.dpp_continuations set lease_until=clock_timestamp()-interval '1 second' where receipt_id=%s",
            (receipt,),
        )
        await worker.run_once()
        # DPP-M05: the real worker binds CRED's issuer, so the teacher's qualifying
        # confirmation now issues exactly once inside the same Q transaction.
        current = await service.response_receipt(str(d["teacher"]), receipt)
        require(
            current["state"] == "counted"
            and current["received_at"] == original_received
        )
        require(
            (
                await repo.one(
                    conn,
                    "select state from app.dpp_continuations where receipt_id=%s",
                    (receipt,),
                )
            )["state"]
            == "completed"
        )
        binding = await repo.one(
            conn,
            "select credential_id from app.dpp_issuance_bindings where round_id=%s",
            (d["round"],),
        )
        require(binding is not None)
        await worker.start_worker(verification_mode=True)
        await worker.start_worker(verification_mode=True)
        await worker.stop_worker()
        require(worker._task is None)

    await check(
        results,
        "worker.expired_lease_reclaim_fence_and_real_service_retry",
        reclaim_fence,
    )
    return results
