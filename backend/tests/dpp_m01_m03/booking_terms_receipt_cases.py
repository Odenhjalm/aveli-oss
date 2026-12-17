"""Exercise DPP contract receipts on the real booking transaction and account locks."""

import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException

from app.repositories import practice_bookings as repo
from app.schemas.practice_bookings import BookingAccept
from app.services import practice_booking_service, practice_booking_terms as terms
from app.services.practice_booking_service import PracticeError
from tests.dpp_m01_m03.booking_cases import seed_pending, setup_offer, write


def acceptance(slot):
    return BookingAccept(
        command_id=uuid4(),
        slot_ref=slot["slot_ref"],
        terms_acceptance={
            "accepted": True,
            "version_id": terms.VERSION_ID,
            "sha256": terms.SHA256,
        },
    )


async def offer(conn):
    subjects = await seed_pending(conn)
    _, _, token, slot = await setup_offer(conn, subjects)
    return subjects, token, acceptance(slot)


async def immutable_and_private(conn, _connect):
    subjects, token, payload = await offer(conn)
    actor = subjects["recipient"]
    booking, _ = await write(conn, actor, "booking_accept", payload, token=token)
    ref = booking["booking_ref"]
    receipt = await repo.booking_terms_receipt(conn, ref, actor)
    assert receipt["command_id"] == payload.command_id
    assert receipt["outcome_code"] == f"accepted_mv1_0_{terms.SHA256}"
    assert await repo.booking_terms_receipt(conn, ref, subjects["provider"]) is None
    assert await repo.booking_terms_receipt(conn, ref, subjects["other"]) is None

    for statement in (
        "update app.dpp_commands set outcome_code='recorded' where actor_subject_id=%s and command_id=%s",
        "delete from app.dpp_commands where actor_subject_id=%s and command_id=%s",
    ):
        with pytest.raises(RaiseException, match="dpp_immutable_evidence"):
            async with conn.transaction():
                await conn.execute(statement, (actor, payload.command_id))
    assert await repo.booking_terms_receipt(conn, ref, actor) == receipt
    access = await repo.one(
        conn,
        """select has_table_privilege('anon','app.dpp_commands','SELECT') as anonymous,
                  has_table_privilege('authenticated','app.dpp_commands','SELECT') as member""",
    )
    assert not any(access.values())


async def rollback_after_journal_write(conn, _connect):
    subjects, token, payload = await offer(conn)
    record_command = repo.record_command

    async def fail_after_write(*args, **kwargs):
        await record_command(*args, **kwargs)
        raise RuntimeError("simulated failure before commit")

    with patch.object(repo, "record_command", fail_after_write):
        with pytest.raises(RuntimeError, match="simulated failure before commit"):
            await write(
                conn, subjects["recipient"], "booking_accept", payload, token=token
            )
    assert await repo.command(conn, subjects["recipient"], payload.command_id) is None
    remaining = await repo.one(
        conn,
        "select id from app.dpp_practice_bookings where slot_id=%s",
        (payload.slot_ref,),
    )
    assert remaining is None
    booking, replayed = await write(
        conn, subjects["recipient"], "booking_accept", payload, token=token
    )
    assert not replayed
    assert await repo.booking_terms_receipt(
        conn, booking["booking_ref"], subjects["recipient"]
    )


async def simultaneous_retry(conn, connect):
    subjects, token, payload = await offer(conn)
    actor = subjects["recipient"]

    async def submit():
        async with await connect() as writer:
            return await write(writer, actor, "booking_accept", payload, token=token)

    one, two = await asyncio.wait_for(asyncio.gather(submit(), submit()), timeout=20)
    assert {one[1], two[1]} == {True, False}
    assert one[0]["booking_ref"] == two[0]["booking_ref"]
    assert one[0]["terms_receipt"] == two[0]["terms_receipt"]
    rows = await repo.one(
        conn,
        "select count(*) as n from app.dpp_commands where actor_subject_id=%s and result_ref=%s and operation='booking_accept'",
        (actor, one[0]["booking_ref"]),
    )
    assert rows["n"] == 1


async def competing_recipients(conn, connect):
    subjects, token, payload = await offer(conn)
    second = payload.model_copy(update={"command_id": uuid4()})
    actors = (subjects["recipient"], subjects["other"])

    async def submit(actor, command):
        async with await connect() as writer:
            try:
                result, _ = await write(
                    writer, actor, "booking_accept", command, token=token
                )
                return result["booking_ref"]
            except PracticeError as exc:
                assert exc.code == "practice_slot_unavailable"
                return None

    outcomes = await asyncio.wait_for(
        asyncio.gather(submit(actors[0], payload), submit(actors[1], second)),
        timeout=20,
    )
    assert outcomes.count(None) == 1
    loser = outcomes.index(None)
    winner = 1 - loser
    ref = outcomes[winner]
    assert await repo.booking_terms_receipt(conn, ref, actors[winner])
    assert await repo.booking_terms_receipt(conn, ref, actors[loser]) is None
    loser_command = await repo.command(
        conn, actors[loser], (payload, second)[loser].command_id
    )
    assert loser_command is None


async def pre_publication_record_remains_readable(conn, _connect):
    subjects, token, original = await offer(conn)
    actor = subjects["recipient"]
    historical = original.model_copy(update={"terms_acceptance": None})
    with patch.object(practice_booking_service, "booking_accept_outcome", return_value="recorded"):
        booking, replay = await write(conn, actor, "booking_accept", historical, token=token)
        assert not replay and "terms_receipt" not in booking
    returned, replay = await write(conn, actor, "booking_accept", historical, token=token)
    assert replay and returned["booking_ref"] == booking["booking_ref"]
    assert "terms_receipt" not in returned
    assert await repo.booking_terms_receipt(conn, booking["booking_ref"], actor) is None


async def run(conn, connect=None):
    assert connect is not None
    results = []
    approval = {
        terms.VERSION_ID: {"sha256": terms.SHA256, "ratification": "synthetic-test"}
    }
    with patch.dict(terms.COUNSEL_APPROVALS, approval):
        for case in (
            immutable_and_private,
            rollback_after_journal_write,
            simultaneous_retry,
            competing_recipients,
            pre_publication_record_remains_readable,
        ):
            await case(conn, connect)
            results.append({"id": f"dpp.terms.{case.__name__}", "status": "PASS"})
    return results
