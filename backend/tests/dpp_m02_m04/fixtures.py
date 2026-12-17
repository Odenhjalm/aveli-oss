"""Synthetic real-PG fixtures; never imports credentials from an environment file."""

import asyncio
import traceback
from pathlib import Path
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import psycopg
from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.repositories import practice_bookings as bookings
from app.services.practice_report_service import PracticeReportService
from app.services.practice_booking_service import PracticeError
from tests.dpp_b02 import core_tests
from tests.dpp_m01_m03 import booking_cases

KEY = booking_cases.KEY
BASE = booking_cases.BASE


def svc(conn):
    return PracticeReportService(conn, signing_key=KEY, frontend_url=BASE)


def require(value):
    if not value:
        raise AssertionError("M04 invariant failed")


async def refused(fn, code=None):
    try:
        await fn()
    except (PracticeError, psycopg.Error) as exc:
        if code:
            actual = (
                exc.code if isinstance(exc, PracticeError) else exc.diag.message_primary
            )
            require(actual == code)
        return
    raise AssertionError("Unexpected permission")


async def check(results, name, fn):
    try:
        await fn()
        results.append(
            {
                "id": "m04." + name,
                "status": "PASS",
                "detail": "Actual service and disposable PostgreSQL assertion",
            }
        )
    except Exception as exc:
        results.append(
            {
                "id": "m04." + name,
                "status": "FAIL",
                "detail": type(exc).__name__,
                "constraint": getattr(
                    getattr(exc, "diag", None), "constraint_name", None
                ),
                "frames": [
                    Path(f.filename).name + ":" + str(f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
        )


async def tx(conn, fn):
    async with conn.transaction():
        return await fn()


async def sync(conn, fn):
    def run():
        with psycopg.connect(conn.info.dsn, autocommit=True) as connection:
            return fn(connection)

    return await asyncio.to_thread(run)


async def report_fixture(conn, entry):
    policy = (
        "DPP-A12-RETENTION-2026-10-29-v1"
        if entry["definition_ref"].endswith(
            (
                "0859808be27d5fb497e505f3d8f8d08b4c5dca359a405345b52a6ea00627905d",
                "789e80a01e62f94e1d9e9058225004e57abe683357e4c402dcdc986533aeac27",
            )
        )
        else "synthetic-original-policy-" + str(uuid4())
    )
    d = await sync(
        conn,
        lambda c: core_tests.seed_core(
            c,
            family_id=entry["family_id"],
            template_ref=entry["definition_ref"],
            definition_json=entry["definition_json"],
            policy_ref=policy,
        ),
    )
    d["template_ref"] = entry["definition_ref"]
    await sync(conn, lambda c: core_tests._pass_binding(c, d))
    async with conn.transaction():
        await conn.execute(
            """insert into app.dpp_subtest_admissions(round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,registration_ref,source_start_command_id)
          select %s,'captured_start_set',id,id,started_at,'synthetic:m04',%s from app.assessment_attempts where id=%s""",
            (d["round"], d["start_command"], d["attempt"]),
        )
        for who in ("provider", "recipient", "teacher"):
            await conn.execute(
                "insert into app.memberships(user_id,status,source) values(%s,'active','free')",
                (d[who],),
            )
        definition = entry["definition_json"]
        fields = (
            [f for v in definition.get("variants", []) for f in v["fields"]]
            if "variants" in definition
            else definition["fields"]
        )
        for field in fields:
            allowed = field.get("policy") != "P10A_REQUIRED" and field.get(
                "access"
            ) in ("editable", "read_only")
            await conn.execute(
                """insert into app.dpp_report_field_policies(template_id,field_id,policy_ref,readable,writable,authority_ref)
              values(%s,%s,%s,%s,%s,'synthetic-approved-field-policy') on conflict do nothing""",
                (
                    d["template"],
                    field["field_id"],
                    policy,
                    allowed,
                    allowed and field.get("access") == "editable",
                ),
            )
    return d


async def response_fixture(
    conn, *, recipient="recipient", past_hours=1, before_accept=None
):
    d = await booking_cases.seed_pending(conn)
    recipient_id = d[recipient]
    if before_accept:
        await before_accept(d)
    # Create the booking through the actual M03 command and accept checkpoints.
    contact, link, token, slot = await booking_cases.setup_offer(conn, d)
    from app.schemas.practice_bookings import BookingAccept

    booking, _ = await booking_cases.write(
        conn,
        recipient_id,
        "booking_accept",
        BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
        token=token,
    )
    d["booking"] = booking["booking_ref"]
    d["recipient_actor"] = recipient_id
    async with conn.transaction():
        await conn.execute("set local session_replication_role=replica")
        at = datetime.now(timezone.utc) - timedelta(hours=past_hours)
        start = at - timedelta(minutes=30)
        await conn.execute(
            "update app.dpp_practice_bookings set starts_at=%s,ends_at=%s,accepted_at=%s where id=%s",
            (start, at, start - timedelta(hours=1), d["booking"]),
        )
        await conn.execute(
            """update app.dpp_practice_slots set starts_at=%s,ends_at=%s,local_start=%s at time zone 'Europe/Stockholm',
          utc_offset_minutes=extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60 where id=%s""",
            (start, at, start, start, start, slot["slot_ref"]),
        )
        await conn.execute(
            "update app.dpp_participant_time_claims set starts_at=%s,ends_at=%s where booking_id=%s",
            (start, at, d["booking"]),
        )
    async with conn.transaction():
        await conn.execute(
            """insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
          values(%s,'A13','synthetic-note-policy',%s,clock_timestamp(),%s)""",
            ("synthetic-m04-note-" + str(uuid4()), "d" * 64, d["admin"]),
        )
    return d


async def additional_booking(conn, d, recipient_id, *, past_hours=3, hours=8):
    from app.schemas.practice_bookings import SlotWrite, BookingAccept
    from app.services.swedish_time import to_swedish

    service = booking_cases.service(conn)
    link = await bookings.current_link(conn, d["provider"], d["family"], d["round"])
    start = (datetime.now(timezone.utc) + timedelta(hours=hours)).replace(
        second=0, microsecond=0
    )
    slot, _ = await booking_cases.write(
        conn,
        d["provider"],
        "slot_create",
        SlotWrite(
            command_id=uuid4(),
            starts_at=to_swedish(start).isoformat(),
            duration_minutes=30,
        ),
        family=d["family"],
        round_ref=d["round"],
    )
    b, _ = await booking_cases.write(
        conn,
        recipient_id,
        "booking_accept",
        BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
        token=service.token(link["id"]),
    )
    async with conn.transaction():
        await conn.execute("set local session_replication_role=replica")
        end = datetime.now(timezone.utc) - timedelta(hours=past_hours)
        start = end - timedelta(minutes=30)
        await conn.execute(
            "update app.dpp_practice_bookings set starts_at=%s,ends_at=%s,accepted_at=%s where id=%s",
            (start, end, start - timedelta(hours=1), b["booking_ref"]),
        )
        await conn.execute(
            """update app.dpp_practice_slots set starts_at=%s,ends_at=%s,local_start=%s at time zone 'Europe/Stockholm',
          utc_offset_minutes=extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60 where id=%s""",
            (start, end, start, start, start, slot["slot_ref"]),
        )
        await conn.execute(
            "update app.dpp_participant_time_claims set starts_at=%s,ends_at=%s where booking_id=%s",
            (start, end, b["booking_ref"]),
        )
    return b["booking_ref"]


async def revoke_peer(conn, credential_id, actor):
    async with conn.transaction():
        await conn.execute(
            "update app.credentials set status='revoked',revoked_at=clock_timestamp(),revocation_reason='synthetic-test',revocation_actor=%s where id=%s",
            (actor, credential_id),
        )
        await conn.execute(
            "insert into app.credential_events(credential_id,event,actor,reason) values(%s,'revoked',%s,'synthetic-test')",
            (credential_id, actor),
        )


async def verified_acceptance(conn, d, *, text_version=None):
    from app.services import credential_conduct_service as conduct

    revision = conduct.approved_revision(text_version or conduct.current_approved_version())
    async with conn.transaction():
        # Fixture-only correction of synthetic seed evidence (the table is append-only);
        # triggers are restored at commit and the service under test runs normally.
        await conn.execute("set local session_replication_role=replica")
        await conn.execute(
            """update app.assessment_conduct_acceptances set text_version=%s,bundle_id=%s,locale=%s,bundle_hash=%s,ratification_id=%s
               where attempt_id=%s""",
            (revision["text_version"], revision["bundle_id"], revision["locale"], revision["bundle_hash"],
             revision["ratification_id"], d["attempt"]),
        )
    return d
