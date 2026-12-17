import json
from pathlib import Path
import os
from uuid import uuid4
import httpx
from fastapi import HTTPException, Request
from app.routes import pro as routes
from app.services import pro_text_catalog, connect_account_service as cs, connect_provider_adapter as adapter
from tests.dpp_p03 import fixtures as f
from tests.dpp_p04 import fixtures as p04

WEB = {"context": "diploma_view", "surface": "web"}


async def two_diplomas(conn):
    """A learner with a valid diploma in two educations, the first one first."""
    d = await f.seed(conn)
    await f.issue(conn, d)
    b = await f.second_family(conn, d, teacher=d["teacher"], with_attempt_by=d["learner"], passed=True)
    await f.issue(conn, d, family=b["family"])
    return d, b, {"x-synthetic-subject": str(d["learner"])}


async def question_until_answered(conn, client):
    d, b, h = await two_diplomas(conn)

    async def asked(family):
        response = await client.get("/pro/me", params={**WEB, "course_family_id": str(family)}, headers=h)
        f.require(response.status_code == 200, response.status_code)
        return response.json()["data"]["question"]

    async def sent(path, **body):
        return await client.post(path, json={"command_id": str(uuid4()), "source": "diploma_view", **body}, headers=h)

    first = await asked(d["family"])
    f.require(first["acknowledgement_required"] and first["presentation_ref"] is None
              and first["anchor"] == {"kind": "diploma", "attempt_id": str(d["attempt"])}, first)
    shown = await sent("/pro/presentations", anchor=first["anchor"])
    f.require(shown.status_code == 201, shown.status_code)
    # The account's one question, shown and unanswered, stands under each of its diplomas.
    for family in (d["family"], b["family"]):
        again = await asked(family)
        f.require(again == shown.json()["data"]["question"] and again["acknowledgement_required"] is False, again)
    answered = await sent("/pro/answers", answer="yes", presentation_ref=again["presentation_ref"])
    f.require(answered.status_code == 200 and answered.json()["data"]["status"] == "chosen", answered.status_code)
    for family in (d["family"], b["family"]):
        f.require(await asked(family) is None)
    return {"id": "m06.http.question_until_answered", "status": "PASS",
            "detail": "asked, shown, asked again under both own diplomas, answered once, never asked again"}


async def selected_diploma_family(conn, client):
    d, b, h = await two_diplomas(conn)
    await f.active_pro(conn, d)
    own = {"command_id": str(uuid4()), "context": "diploma_view", "context_ref": str(d["family"])}
    requested = await client.post("/connect-account/teacher-requests", json=own, headers=h)
    f.require(requested.status_code == 201 and requested.json()["data"]["status"] == "creating", requested.status_code)
    await p04.run_consumer()
    path = Path(os.environ["DPP_M06_FIXTURE_DIR"]) / "pro.json"
    exported = json.loads(path.read_text())
    for name, reference in (("a", d["family"]), ("b", b["family"])):
        response = await client.get("/pro/me", params={**WEB, "course_family_id": str(reference)}, headers=h)
        f.require(response.status_code == 200, response.status_code)
        f.require(response.headers["cache-control"] == "no-store")
        data = response.json()["data"]
        targets = [a["target"] for a in data["account"]["actions"] if a["target"]]
        f.require(targets and all(t == {"context": "diploma_view", "context_ref": str(reference)} for t in targets), targets)
        f.require(data["actions"] and all(a["target"] == {"source": "diploma_view"} for a in data["actions"]), data["actions"])
        exported["cases"]["http_diploma_" + name] = response.json()
    path.write_text(json.dumps(exported, ensure_ascii=False, indent=2) + "\n")
    here = {**WEB, "course_family_id": str(d["family"])}
    result = {"context": "final_exam_result", "attempt_id": str(d["attempt"])}
    for query, expected in (
        (WEB, 422),
        ({**here, "attempt_id": str(d["attempt"])}, 422),
        ({**here, "context": "profile_view"}, 422),
        ({"surface": "web", "course_family_id": str(d["family"])}, 422),
        ({**here, "course_family_id": str(uuid4())}, 404),
        ({**here, "course_family_id": "invalid"}, 404),
        # Another place, another surface or none named: the answer every client hides.
        ({**here, "context": "requirements_view"}, 410),
        ({**result, "surface": "web"}, 410),
        (result, 410),
        ({**here, "surface": "ios"}, 410),
        ({"context": "diploma_view", "course_family_id": str(d["family"])}, 410),
    ):
        response = await client.get("/pro/me", params=query, headers=h)
        f.require(response.status_code == expected, (query, response.status_code, expected))
        if expected == 410:
            f.require(response.json() == {"detail": routes.NOT_LIT_DETAIL}, response.text[:160])
    unauth = await client.get("/pro/me", params=here)
    f.require(unauth.status_code == 401)
    routes.MEMBER_GROUPS_LIT = False
    dark = await client.get("/pro/me", params=here, headers=h)
    f.require(dark.status_code == 410)
    return {"id": "m06.http.selected_diploma_family", "status": "PASS",
            "detail": "2 diploma reads on the web; 6 malformed/unknown refusals; 5 other places or surfaces 410; 401, dark 410; "
                      "the account requested under one diploma binds its targets to the selected one"}


async def run(conn, connect=None):
    from app import main
    from app.auth import require_app_entry
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    app = main.fastapi_app
    previous = app.dependency_overrides.get(require_app_entry)
    flags = main.READY, routes.MEMBER_GROUPS_LIT, cs.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING
    old_provider = adapter.PROVIDER

    async def identity(request: Request):
        value = request.headers.get("x-synthetic-subject")
        if not value:
            raise HTTPException(401, "Not authenticated")
        return {"id": value}
    app.dependency_overrides[require_app_entry] = identity
    main.READY, routes.MEMBER_GROUPS_LIT, cs.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING = True, True, True, frozenset()
    p04.install(p04.FakeProvider())
    try:
        wrapped = CapabilityPolicyAsgiAdapter(app, runtime_posture="canonical_production_web", mount_mode="enforce")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url="http://synthetic.test") as client:
            return [await question_until_answered(conn, client), await selected_diploma_family(conn, client)]
    finally:
        adapter.PROVIDER = old_provider
        main.READY, routes.MEMBER_GROUPS_LIT, cs.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING = flags
        if previous is None:
            app.dependency_overrides.pop(require_app_entry, None)
        else:
            app.dependency_overrides[require_app_entry] = previous
