"""DPP-M09: both 3/1 paths completing concurrently on the 45-minute pin give exactly one
diploma and one issued event; two simultaneous last confirmations with retries give one number."""

import asyncio

from app.repositories import practice_reports as repo
from tests.dpp_m05 import fixtures as m05
from tests.dpp_m09 import fixtures as fx


async def run(conn, connect=None):
    results = []

    async def q_on_own_connection(receipt_ref):
        async with await connect() as c:
            async with c.transaction():
                await m05.svc(c).process_receipt(receipt_ref)

    async def third_peer_and_teacher_at_once():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        peers = [await m05.peer(conn, d) for _ in range(3)]
        bs = [await fx.booking45(conn, d, p) for p in peers]
        bt = await fx.booking45(conn, d, d["teacher"])
        for p, b in zip(peers[:2], bs[:2]):
            await m05.confirm(conn, s, p, b)
        third = await m05.confirm(conn, s, peers[2], bs[2], qualify=False)
        teacher = await m05.confirm(conn, s, d["teacher"], bt, qualify=False)
        await asyncio.gather(q_on_own_connection(third["receipt_ref"]), q_on_own_connection(teacher["receipt_ref"]))
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1)
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None and await fx.issued_events(conn, issued["id"]) == ["issued"])
        states = {"third": (await m05.receipt(conn, s, peers[2], third["receipt_ref"]))["state"],
                  "teacher": (await m05.receipt(conn, s, d["teacher"], teacher["receipt_ref"]))["state"]}
        fx.require(sorted(states.values()) == ["counted", "not_counted"], states)
        branches = {r["branch"] for r in await m05.branch_rows(conn, issued["id"])}
        fx.require(branches == ({"diploma_peers"} if states["third"] == "counted" else {"teacher"}), branches)
        loser = teacher if states["third"] == "counted" else third
        loser_receipt = await m05.receipt(conn, s, d["teacher"] if states["third"] == "counted" else peers[2], loser["receipt_ref"])
        fx.require(not any(key in loser_receipt for key in ("credential", "attempt_id", "recovery_ref", "qualified_count")), "the losing receipt is neutral")
        await asyncio.gather(q_on_own_connection(third["receipt_ref"]), q_on_own_connection(teacher["receipt_ref"]))
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1)
        fx.require(len(await m05.branch_rows(conn, issued["id"])) == (3 if states["third"] == "counted" else 1))
        fx.require(await fx.issued_events(conn, issued["id"]) == ["issued"])
        return "winner=" + ("peers" if states["third"] == "counted" else "teacher") + "; one credential, one issued event, neutral loser receipt"
    await fx.case(results, "concurrency.AC01_AC04_third_peer_and_teacher_at_once_exactly_one_diploma_one_issued_event", third_peer_and_teacher_at_once,
                  action="two concurrent Q transactions (third peer and teacher) on separate connections, then both retried",
                  entity="a fresh 45-minute round with two counted peers", expected="exactly one credential, one issued event, loser not_counted and neutral")

    async def two_last_confirmations_and_retries():
        d = await fx.round45(conn)
        s = m05.svc(conn)
        peers = [await m05.peer(conn, d) for _ in range(4)]
        bs = [await fx.booking45(conn, d, p) for p in peers]
        for p, b in zip(peers[:2], bs[:2]):
            await m05.confirm(conn, s, p, b)
        a = await m05.confirm(conn, s, peers[2], bs[2], qualify=False)
        b2 = await m05.confirm(conn, s, peers[3], bs[3], qualify=False)
        await asyncio.gather(*[q_on_own_connection(r) for r in (a["receipt_ref"], b2["receipt_ref"], a["receipt_ref"], b2["receipt_ref"])])
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1)
        issued = await m05.issuance(conn, d["round"])
        rows = await m05.branch_rows(conn, issued["id"])
        fx.require(len(rows) == 3 and {r["branch"] for r in rows} == {"diploma_peers"})
        numbers = await repo.many(conn, "select credential_number from app.credentials where user_id=%s", (d["learner"],))
        fx.require(len(numbers) == 1 and await fx.issued_events(conn, issued["id"]) == ["issued"])
        return "four concurrent Q attempts gave one number and three branches"
    await fx.case(results, "concurrency.AC01_two_last_confirmations_and_retries_one_number", two_last_confirmations_and_retries,
                  action="two simultaneous last confirmations, each retried, on separate connections",
                  entity="a fresh 45-minute round with two counted peers", expected="one credential number, three frozen branches, one issued event")
    return results
