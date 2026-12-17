
import asyncio
import traceback
from pathlib import Path
from uuid import uuid4
import psycopg
from app.repositories import diploma_requirements as repo
from app.services import diploma_requirements as service
from tests.dpp_b02 import core_tests as fixture


def require(value):
    if not value:
        raise AssertionError("Stored qualification invariant failed")


async def run(conn, connect=None):
    results = []
    require(conn.info.host == "127.0.0.1" and conn.info.port == 55494)

    async def sync(fn):
        def apply():
            with psycopg.connect(conn.info.dsn, autocommit=True) as c:
                return fn(c)

        return await asyncio.to_thread(apply)

    async def case(name, fn):
        try:
            await fn()
            results.append(
                dict(
                    id="m01.qualification." + name,
                    status="PASS",
                    detail="Actual relational evidence and progress verified",
                )
            )
        except Exception as exc:
            results.append(
                dict(
                    id="m01.qualification." + name,
                    status="FAIL",
                    detail=type(exc).__name__,
                    constraint=getattr(
                        getattr(exc, "diag", None), "constraint_name", None
                    ),
                    frames=[
                        Path(f.filename).name + ":" + str(f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)
                    ],
                )
            )

    async def counts(d, credential=None):
        return await repo.qualification_counts(
            conn,
            round_id=str(d["round"]),
            pin_id=str(d["pin"]),
            credential_id=str(credential) if credential else None,
        )

    async def progress(d, credential=None):
        version = await repo.one(
            conn,
            "select * from app.dpp_requirement_versions where id=%s",
            (d["requirement_version"],),
        )
        return service.practice_progress(version, await counts(d, credential))

    def correction(c, d, r, *, negative=False):
        eid = uuid4()
        c.execute(
            """insert into app.dpp_response_events(id,booking_id,recipient_subject_id,round_id,admission_id,accept_admission_id,event_kind,prior_event_id,session_received,session_satisfied,not_family_member,attestation_text_version,received_at)
          select %s,booking_id,recipient_subject_id,round_id,admission_id,accept_admission_id,%s,id,%s,%s,%s,attestation_text_version,received_at+interval '1 minute' from app.dpp_response_events where id=%s""",
            (
                eid,
                "withdraw" if negative else "replace",
                None if negative else True,
                None if negative else True,
                None if negative else True,
                r["event"],
            ),
        )
        return eid

    state = {}

    async def peers():
        d = await sync(
            lambda c: fixture.seed_core(
                c, policy_kind="three_diploma_peers_or_one_teacher"
            )
        )
        evidence = []
        peerrefs = []
        state.update(d=d, evidence=evidence, peerrefs=peerrefs)
        for index, subject in enumerate([d["recipient"], d["teacher"], d["admin"]]):

            def add(c):
                peer = fixture._peer_credential(c, d, subject)
                booking = (
                    d["booking"]
                    if index == 0
                    else fixture._next_booking(c, d, subject, index)
                )
                return peer, fixture._qualify(
                    c,
                    d,
                    fixture._response_fixture(c, d, booking, "diploma_peers", peer),
                )

            peer, r = await sync(add)
            peerrefs.append(peer)
            evidence.append(r)
            found = await counts(d)
            view = await progress(d)
            require(found["diploma_peers"] == index + 1 and found["teacher"] == 0)
            require(view["fulfilled"] == (index == 2))
        duplicate = await sync(
            lambda c: fixture._qualify(
                c,
                d,
                fixture._response_fixture(
                    c,
                    d,
                    fixture._next_booking(c, d, d["recipient"], 4),
                    "diploma_peers",
                    peerrefs[0],
                ),
            )
        )
        state["duplicate"] = duplicate
        require((await counts(d))["diploma_peers"] == 3)

    await case("two_peers_fail_three_distinct_peers_pass_duplicate_counts_once", peers)
    if not state:
        return results

    async def latest_and_barrier():
        d = state["d"]
        e = state["evidence"]
        await sync(lambda c: correction(c, d, e[0], negative=True))
        require((await counts(d))["diploma_peers"] == 2)
        require((await progress(d))["fulfilled"] is False)
        revived = await sync(
            lambda c: fixture._qualify(
                c,
                d,
                fixture._response_fixture(
                    c,
                    d,
                    fixture._next_booking(c, d, d["recipient"], 5),
                    "diploma_peers",
                    state["peerrefs"][0],
                ),
            )
        )
        require((await counts(d))["diploma_peers"] == 3)
        # A positive replacement with no Q evidence supersedes its old Q head.
        # Independent positive evidence on another booking remains authoritative.
        await sync(lambda c: correction(c, d, e[1]))
        require((await counts(d))["diploma_peers"] == 2)
        require((await progress(d))["fulfilled"] is False)
        state["revived"] = revived

    await case("latest_revision_and_shared_negative_barrier", latest_and_barrier)

    async def teacher_and_frozen():
        d = state["d"]
        teacher = await sync(
            lambda c: fixture._qualify(
                c,
                d,
                fixture._response_fixture(
                    c, d, fixture._next_booking(c, d, d["teacher"], 6), "teacher"
                ),
            )
        )
        require((await counts(d))["teacher"] == 1)
        require((await progress(d))["fulfilled"] is True)
        await sync(
            lambda c: fixture._freeze_issuance(
                c, d, fixture._pass_binding(c, d), [teacher]
            )
        )
        frozen = await counts(d, d["credential"])
        require(frozen == {"legacy": 0, "diploma_peers": 0, "teacher": 1})
        await sync(lambda c: correction(c, d, teacher, negative=True))
        require((await counts(d))["teacher"] == 0)
        require(await counts(d, d["credential"]) == frozen)

    await case(
        "one_teacher_suffices_and_issued_branch_stays_frozen", teacher_and_frozen
    )

    async def legacy():
        d = await sync(lambda c: fixture.seed_core(c, minimum_unique_recipients=2))
        await sync(
            lambda c: fixture._qualify(
                c, d, fixture._response_fixture(c, d, d["booking"])
            )
        )
        require((await progress(d))["fulfilled"] is False)
        await sync(
            lambda c: fixture._qualify(
                c,
                d,
                fixture._response_fixture(
                    c, d, fixture._next_booking(c, d, d["teacher"], 1)
                ),
            )
        )
        actual = await counts(d)
        view = await progress(d)
        require(actual == {"legacy": 2, "diploma_peers": 0, "teacher": 0})
        require(view["fulfilled"] is True and view["required_count"] == 2)

    await case("historical_legacy_policy_uses_its_own_N", legacy)
    return results
