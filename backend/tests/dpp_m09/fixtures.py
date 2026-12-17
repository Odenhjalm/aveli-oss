"""DPP-M09 fixtures: a 45-minute pinned round, real-bearer HTTP against the mounted app,
45-minute offers and bookings through the real M03 commands, and a case recorder that
writes action, entity, time, expected and actual for every case.

Only synthetic subjects exist here. Nothing reads an environment file; the runner owns
the process environment. Private bodies never leave a case except as absence checks.
"""

import hashlib
import json
import logging
import traceback
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from psycopg.types.json import Jsonb

from app import auth, main
from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter
from app.repositories import practice_bookings as bookings_repo
from app.repositories import practice_reports as repo
from app.schemas.practice_bookings import BookingAccept, ContactWrite, LinkWrite, SlotWrite
from app.services.practice_booking_service import PracticeError, PracticeService
from app.services.swedish_time import to_swedish
from tests.dpp_m01_m03 import booking_cases
from tests.dpp_m05 import fixtures as m05

MINUTES = 45
REFLECTION_BODY = "synthetic-private-m09-reflection-body"
NOTE_BODY = "synthetic-private-m09-recipient-note"
PHONE = "+46701740607"
PRIVATE = (REFLECTION_BODY, NOTE_BODY, PHONE)
STATE = {}


def now():
    return datetime.now(timezone.utc).isoformat()


def require(value, message="M09 invariant failed"):
    if not value:
        raise AssertionError(message if isinstance(message, str) else repr(message)[:300])


def _safe(exc):
    # Database and provider exceptions may carry row data; keep class and bounded text
    # only for the act's own assertions and sanitized practice errors.
    if isinstance(exc, (AssertionError, PracticeError, KeyError, ValueError, TypeError)):
        return type(exc).__name__ + ": " + str(exc)[:240]
    return type(exc).__name__


async def case(results, name, fn, *, action, entity, expected):
    started = now()
    try:
        actual = await fn()
    except Exception as exc:
        results.append({
            "id": "m09." + name, "status": "FAIL", "action": action, "entity": entity, "at": started,
            "expected": expected, "actual": _safe(exc), "detail": type(exc).__name__,
            "frames": [Path(f.filename).name + ":" + str(f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
        })
    else:
        results.append({
            "id": "m09." + name, "status": "PASS", "action": action, "entity": entity, "at": started,
            "expected": expected, "actual": actual if isinstance(actual, str) else "as expected",
            "detail": "Real mounted route or bound PostgreSQL assertion on synthetic records in the owned database",
        })


# --- subjects and entry -------------------------------------------------------------------------

async def auth_users(conn, *actors):
    for actor in actors:
        await conn.execute(
            """insert into auth.users(id,email,encrypted_password,created_at,updated_at)
               values(%s,%s,'synthetic-local-only',now(),now()) on conflict(id) do nothing""",
            (actor, f"{actor}@example.test"))


async def memberships(conn, *users):
    for user in users:
        await conn.execute(
            "insert into app.memberships(user_id,status,source) values(%s,'active','free') on conflict(user_id) do nothing",
            (user,))


async def member(conn, *, role="learner"):
    """A new active subject with a free membership and an auth.users row (real bearer entry)."""
    user = uuid4()
    async with conn.transaction():
        await conn.execute(
            "insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
            (user, f"{user}@example.test", role))
        await memberships(conn, user)
        await auth_users(conn, user)
    return user


def bearer(actor):
    return {"Authorization": "Bearer " + auth.create_access_token(str(actor))}


@asynccontextmanager
async def client():
    """The mounted application under the enforcing posture adapter; no dependency override."""
    original = main.READY
    main.READY = True
    logger = logging.getLogger("httpx")
    level = logger.level
    logger.setLevel(logging.WARNING)
    try:
        app = CapabilityPolicyAsgiAdapter(main.fastapi_app, runtime_posture="canonical_production_web",
                                          mount_mode="enforce", observability_sink=lambda event: None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.test") as http:
            yield http
    finally:
        main.READY = original
        logger.setLevel(level)


def no_private(text):
    require(all(value not in text for value in PRIVATE), "private value crossed a boundary")


# --- the 45-minute round ------------------------------------------------------------------------

async def pin_minutes(conn, d, minutes=MINUTES):
    """Fixture-only: the seeded pin carries the pinned minimum length (rows are immutable in runtime)."""
    async with conn.transaction():
        await conn.execute("set local session_replication_role=replica")
        await conn.execute("update app.dpp_requirement_drafts set required_duration_minutes=%s where id=%s", (minutes, d["draft"]))
        await conn.execute("update app.dpp_requirement_versions set required_duration_minutes=%s where id=%s",
                           (minutes, d["requirement_version"]))


async def round45(conn):
    """A learner with a passed, pinned family exam at the 45-minute minimum (M05 seed + pin)."""
    d = await m05.learner_round(conn)
    await pin_minutes(conn, d, MINUTES)
    async with conn.transaction():
        await memberships(conn, d["admin2"])
        await auth_users(conn, d["learner"], d["teacher"], d["admin"], d["admin2"], d["recipient"], d["other"])
    d["minutes"] = MINUTES
    return d


async def publish_version(conn, family, teacher, *, minutes, version_number, label="M09 synthetic"):
    """Fixture-level publication of a new requirement version with a writable one-field template.

    Mirrors the plan's _variant_round setup; it is setup data for the proof, not a product path.
    """
    template, draft, version = uuid4(), uuid4(), uuid4()
    policy = "synthetic:m09:a12:" + str(uuid4())
    definition = {
        "schema": "C3_FAMILY_REFLECTION_DEFINITION_V1", "family_id": str(family), "label": label,
        "fields": [{"field_id": "reflection", "source_heading": "Reflektion", "label": "Egen reflektion", "help": "Syntetiskt fält för M09.",
                    "type": "text", "required": False, "max_length": 1000, "access": "editable"}],
    }
    digest = hashlib.sha256(json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    definition_ref = "synthetic:m09:" + str(template)
    async with conn.transaction():
        await conn.execute(
            """insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
               values(%s,'A12','synthetic:m09:test-policy',%s,clock_timestamp(),%s)""", (policy, "9" * 64, teacher))
        await conn.execute(
            """insert into app.dpp_reflection_templates(id,family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref)
               values(%s,%s,%s,%s,%s,%s,%s,'synthetic:m09')""",
            (template, family, definition_ref, digest, Jsonb(definition), policy, label))
        await conn.execute(
            """insert into app.dpp_report_field_policies(template_id,field_id,policy_ref,readable,writable,authority_ref)
               values(%s,'reflection',%s,true,true,'synthetic:m09:field-policy')""", (template, policy))
        await conn.execute(
            """insert into app.dpp_requirement_drafts(id,family_id,revision,policy_kind,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id)
               values(%s,%s,%s,'three_diploma_peers_or_one_teacher',%s,'M09 synthetic method',%s,%s)""",
            (draft, family, version_number, minutes, template, teacher))
        await conn.execute(
            """insert into app.dpp_requirement_versions(id,family_id,version,draft_id,policy_kind,policy_ref,required_duration_minutes,method_text,reflection_template_id,published_by_subject_id)
               values(%s,%s,%s,%s,'three_diploma_peers_or_one_teacher','synthetic:policy',%s,'M09 synthetic method',%s,%s)""",
            (version, family, version_number, draft, minutes, template, teacher))
        await conn.execute("update app.dpp_family_requirement_heads set version_id=%s where family_id=%s", (version, family))
    return {"id": version, "template": template, "definition_ref": definition_ref, "minutes": minutes, "policy_ref": policy}


# --- offers and bookings at 45 minutes ------------------------------------------------------------

def practice(conn, *, http=False):
    """Settings-keyed service for links the mounted routes must accept; the synthetic key otherwise."""
    return PracticeService(conn) if http else booking_cases.service(conn)


async def mutate(conn, actor, operation, payload, *, http=False, **context):
    async with conn.transaction():
        return await practice(conn, http=http).mutate(
            str(actor), operation, payload, **{k: (str(v) if v is not None else None) for k, v in context.items()})


async def slot45(conn, d, *, hours, minutes=MINUTES, http=False):
    start = (datetime.now(timezone.utc) + timedelta(hours=hours)).replace(second=0, microsecond=0)
    slot, _ = await mutate(conn, d["provider"], "slot_create",
                           SlotWrite(command_id=uuid4(), starts_at=to_swedish(start).isoformat(), duration_minutes=minutes),
                           http=http, family=d["family"], round_ref=d["round"])
    return slot


async def policies(conn, d):
    """Contact and A13 note policies the practice writers require (as the M03/M05 fixtures seed them)."""
    async with conn.transaction():
        await conn.execute(
            """insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
               values(%s,'contact','synthetic:m09:contact-policy',%s,clock_timestamp(),%s)""",
            ("synthetic-m09-contact-" + str(uuid4()), "c" * 64, d["admin"]))
        await conn.execute(
            """insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
               values(%s,'A13','synthetic-note-policy',%s,clock_timestamp(),%s)""",
            ("synthetic-m09-note-" + str(uuid4()), "d" * 64, d["admin"]))


async def offer45(conn, d, *, hours=6, http=False, phone=PHONE):
    await policies(conn, d)
    contact, _ = await mutate(conn, d["provider"], "contact_write",
                              ContactWrite(command_id=uuid4(), expected_revision=None, provider_given_name="Kedjetest", phone_number=phone),
                              http=http)
    link, _ = await mutate(conn, d["provider"], "link_issue",
                           LinkWrite(command_id=uuid4(), expected_link_ref=None, mode="issue_new"),
                           http=http, family=d["family"], round_ref=d["round"])
    token = link["link"]["invitation_url"].rsplit("/", 1)[1]
    d["_m09_token"] = token
    slot = await slot45(conn, d, hours=hours, http=http)
    return contact, link, token, slot


async def accept(conn, recipient, token, slot_ref, *, http=False, command_id=None):
    booking, replayed = await mutate(conn, recipient, "booking_accept",
                                     BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=command_id or uuid4(), slot_ref=UUID(str(slot_ref))),
                                     http=http, token=token)
    return booking["booking_ref"], replayed


async def shift_to_past(conn, booking_ref, slot_ref, *, past_hours, minutes=MINUTES):
    async with conn.transaction():
        await conn.execute("set local session_replication_role=replica")
        end = datetime.now(timezone.utc) - timedelta(hours=past_hours)
        start = end - timedelta(minutes=minutes)
        await conn.execute("update app.dpp_practice_bookings set starts_at=%s,ends_at=%s,accepted_at=%s where id=%s",
                           (start, end, start - timedelta(hours=1), booking_ref))
        await conn.execute(
            """update app.dpp_practice_slots set starts_at=%s,ends_at=%s,local_start=%s at time zone 'Europe/Stockholm',
               utc_offset_minutes=extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60 where id=%s""",
            (start, end, start, start, start, slot_ref))
        await conn.execute("update app.dpp_participant_time_claims set starts_at=%s,ends_at=%s where booking_id=%s",
                           (start, end, booking_ref))


async def booking45(conn, d, recipient, *, past_hours=None, http=False):
    """An accepted, already past 45-minute booking for ``recipient``; the first call opens contact and link."""
    n = d["_m09_n"] = d.get("_m09_n", 0) + 1
    hours = 4 + 2 * n
    link = await bookings_repo.current_link(conn, d["provider"], d["family"], d["round"])
    if link is None:
        _, _, token, slot = await offer45(conn, d, hours=hours, http=http)
    else:
        token = d.get("_m09_token") or practice(conn, http=http).token(link["id"])
        slot = await slot45(conn, d, hours=hours, http=http)
    ref, _ = await accept(conn, recipient, token, slot["slot_ref"], http=http)
    await shift_to_past(conn, ref, slot["slot_ref"], past_hours=(3 + 2 * n) if past_hours is None else past_hours)
    return ref


async def confirm_http(http, recipient, booking_ref, *, note=None, command_id=None, **changes):
    body = {"command_id": str(command_id or uuid4()), "held_as_booked": True, "recommends_provider": True,
            "not_family_attestation": True, "note": note}
    body.update(changes)
    response = await http.post("/practice/bookings/" + str(booking_ref) + "/responses", headers=bearer(recipient), json=body)
    return response, body


async def tombstone_subject(conn, user_id):
    """Mark the fixture account closed without invoking cancellation or deletion."""
    async with conn.transaction():
        await conn.execute(
            "update app.auth_subjects set deletion_state='tombstoned',deletion_requested_at=clock_timestamp(),tombstoned_at=clock_timestamp() where user_id=%s",
            (user_id,))


async def age_booking(conn, booking_ref, *, days):
    async with conn.transaction():
        await conn.execute("set local session_replication_role=replica")
        await conn.execute(
            "update app.dpp_practice_bookings set starts_at=starts_at-%s*interval '1 day',ends_at=ends_at-%s*interval '1 day',accepted_at=accepted_at-%s*interval '1 day' where id=%s",
            (days, days, days, booking_ref))


async def issued_events(conn, credential_id):
    return [e["event"] for e in await repo.many(conn, "select event from app.credential_events where credential_id=%s order by created_at,id", (credential_id,))]
