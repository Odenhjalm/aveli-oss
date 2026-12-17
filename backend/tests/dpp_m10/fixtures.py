"""Local test subjects, real M04 writes/M05 issuance, and genuine Aveli-local bearer auth."""

from contextlib import asynccontextmanager
from pathlib import Path
import traceback
from uuid import uuid4

import httpx

from app import auth, main
from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter
from app.repositories import practice_reports as repo
from app.schemas.practice_reports import ReflectionWriteV2
from app.services.practice_reflection_registry import CURRENT_HI_REFS, load_adopted_definitions
from tests.dpp_m01_m03 import booking_cases
from tests.dpp_m02_m04.fixtures import verified_acceptance
from tests.dpp_m05 import fixtures as m05


BASE = "/operator/practice/quality"
REPORT_BODY = "synthetic-private-m10-reflection"
NOTE_BODY = "synthetic-private-m10-recipient-note"
PRIVATE = (REPORT_BODY, NOTE_BODY, "+46701740607")
QUALITY_FIELDS = {
    "quality_ref", "credential_ref", "booking_refs", "actor_refs", "session_times",
    "own_teacher_recipient", "mutual_confirmation", "relationship_presentations",
    "correction_refs", "warning_state", "presentation", "actions",
}


async def case(results, name, fn):
    try:
        await fn()
    except Exception as exc:
        results.append({
            "id": "m10." + name, "status": "FAIL", "detail": type(exc).__name__,
            "frames": [Path(f.filename).name + ":" + str(f.lineno)
                       for f in traceback.extract_tb(exc.__traceback__)],
        })
    else:
        results.append({"id": "m10." + name, "status": "PASS",
                        "detail": "Mounted HTTP or bound PostgreSQL assertion passed on synthetic records."})


@asynccontextmanager
async def client():
    # No dependency override. Each bearer passes the normal auth, membership,
    # AdminEntryUser, account and service authorization chain.
    original = main.READY
    main.READY = True
    try:
        app = CapabilityPolicyAsgiAdapter(main.fastapi_app, runtime_posture="canonical_production_web",
                                          mount_mode="enforce", observability_sink=lambda event: None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://synthetic.test") as http:
            yield http
    finally:
        main.READY = original


async def auth_users(conn, *actors):
    for actor in actors:
        await conn.execute("""insert into auth.users(id,email,encrypted_password,created_at,updated_at)
            values(%s,%s,'synthetic-local-only',now(),now()) on conflict(id) do nothing""",
            (actor, f"{actor}@example.test"))


def headers(actor):
    return {"Authorization": "Bearer " + auth.create_access_token(str(actor))} if actor else {}


async def get(http, actor, url, status=200, **kwargs):
    response = await http.get(url, headers=headers(actor), **kwargs)
    assert response.status_code == status, (response.status_code, status)
    assert all(value not in response.text for value in PRIVATE)
    if status == 200 or url.startswith(BASE):
        assert response.headers.get("cache-control") == "no-store"
        assert response.headers.get("referrer-policy") == "no-referrer"
    return response.json()


def quality_data(body):
    assert set(body) == {"data", "text_bundles"}
    assert [bundle["bundle_id"] for bundle in body["text_bundles"]] == ["practice.operator.v1"]
    dto = body["data"]
    assert set(dto) == QUALITY_FIELDS and dto["actions"] == []
    assert dto["quality_ref"] == dto["credential_ref"]
    assert all(set(item) == {"starts_at", "ends_at", "schedule_display"} for item in dto["session_times"])
    return dto


async def grant(conn, actor, holder):
    grant_ref = uuid4()
    event = await repo.one(conn, """insert into app.dpp_quality_grant_events
        (grant_ref,recipient_subject_id,actor_subject_id,event_kind,scope,signed_decision_ref,
         signer_authority_ref,decided_at)
        values(%s,%s,%s,'grant','practice_quality_read',%s,'person:owner',statement_timestamp())
        returning id""", (grant_ref, holder, actor, "synthetic-m10-grant-" + str(grant_ref)))
    return grant_ref, event["id"]


async def revoke(conn, actor, holder, granted):
    ref, previous = granted
    return await repo.one(conn, """insert into app.dpp_quality_grant_events
        (grant_ref,recipient_subject_id,actor_subject_id,event_kind,scope,signed_decision_ref,
         signer_authority_ref,previous_event_id,decided_at)
        values(%s,%s,%s,'revoke','practice_quality_read',%s,'person:owner',%s,statement_timestamp())
        returning id""", (ref, holder, actor, "synthetic-m10-revoke-" + str(ref), previous))


async def frozen(conn, d):
    issued = await m05.issuance(conn, d["round"])
    assert issued and issued["status"] == "active"
    events = await repo.many(conn, "select * from app.credential_events where credential_id=%s order by id",
                             (issued["id"],))
    assert [e["event"] for e in events] == ["issued"] and events[0]["id"] == issued["issued_event_id"]
    return (issued, events, await m05.branch_rows(conn, issued["id"]))


async def report_round(conn):
    entry = next(item for item in load_adopted_definitions() if item["definition_ref"] in CURRENT_HI_REFS)
    d = await booking_cases.seed_pending(conn, reflection_entry=entry)
    d["learner"] = d["provider"]
    d["entry"] = entry
    d["policy_ref"] = "DPP-A12-RETENTION-2026-10-29-v1"
    await verified_acceptance(conn, d)
    async with conn.transaction():
        await conn.execute("insert into app.memberships(user_id,status,source) values(%s,'active','free')",
                           (d["admin"],))
        for variant in entry["definition_json"]["variants"]:
            for field in variant["fields"]:
                await conn.execute("""insert into app.dpp_report_field_policies
                    (template_id,field_id,policy_ref,readable,writable,authority_ref)
                    values(%s,%s,%s,true,true,'synthetic-approved-field-policy') on conflict do nothing""",
                    (d["template"], field["field_id"], d["policy_ref"]))
    return d


async def save_reflection(conn, d, booking):
    entry = d["entry"]
    variant = entry["definition_json"]["variants"][0]
    fields = [f["field_id"] for f in variant["fields"]]
    payload = ReflectionWriteV2(command_id=uuid4(), expected_revision=None, template_ref=entry["definition_ref"],
                                variant_id=variant["variant_id"], answers={field: REPORT_BODY for field in fields})
    view, replay = await m05.tx(conn, lambda: m05.svc(conn).reflection_write(str(d["provider"]), booking, payload))
    assert not replay and all(f["value"] == REPORT_BODY for f in view["fields"])
    row = await repo.report(conn, booking)
    return row["id"], view["revision_ref"], fields[0]


async def teacher_issue(conn):
    d = await m05.learner_round(conn)
    booking = await m05.booking(conn, d, d["teacher"])
    await m05.confirm(conn, m05.svc(conn), d["teacher"], booking)
    result = await frozen(conn, d)
    assert {row["branch"] for row in result[2]} == {"teacher"}
    return d, booking, result
