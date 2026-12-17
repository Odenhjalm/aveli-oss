"""Mounted M04 routes, real DB, actual posture and sanitized HTTP projections."""

import json
import logging
import sys
from uuid import uuid4
import httpx
from fastapi import HTTPException, Request
from tests.dpp_m02_m04.fixtures import require, check, response_fixture


async def run(conn, connect=None):
    from app import main
    from app.auth import require_app_entry
    from app.permissions import require_teacher
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    app = main.fastapi_app
    results = []
    events = []
    old = app.dependency_overrides.copy()
    ready = main.READY

    async def identity(request: Request):
        value = request.headers.get("x-synthetic-subject")
        if not value:
            raise HTTPException(401, "Not authenticated")
        return {"id": value}

    app.dependency_overrides[require_app_entry] = identity
    app.dependency_overrides[require_teacher] = identity
    main.READY = True
    logger = logging.getLogger("httpx")
    level = logger.level
    logger.setLevel(logging.WARNING)
    wrapped = CapabilityPolicyAsgiAdapter(
        app,
        runtime_posture="canonical_production_web",
        mount_mode="enforce",
        observability_sink=events.append,
    )
    try:
        d = await response_fixture(conn)
        headers = {"x-synthetic-subject": str(d["recipient_actor"])}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wrapped), base_url="http://synthetic.test"
        ) as client:

            async def response_roundtrip():
                command = str(uuid4())
                data = {
                    "command_id": command,
                    "held_as_booked": True,
                    "recommends_provider": True,
                    "not_family_attestation": True,
                    "note": "Synthetic private HTTP marker",
                }
                result = await client.post(
                    "/practice/bookings/" + str(d["booking"]) + "/responses",
                    json=data,
                    headers=headers,
                )
                require(result.status_code == 200)
                receipt = result.json()["data"]
                require(receipt["state"] == "not_counted")
                commandread = await client.get(
                    "/practice/commands/" + command, headers=headers
                )
                require(
                    commandread.status_code == 200
                    and commandread.json()["data"]["result"]
                    == {"kind": "response_receipt", "receipt": receipt}
                )
                require(
                    commandread.json()["text_bundles"][0]["bundle_id"]
                    == "practice.recipient.v1"
                )
                own = await client.get(
                    "/practice/bookings/" + str(d["booking"]) + "/response",
                    headers=headers,
                )
                require(
                    own.status_code == 200
                    and own.json()["data"]["latest_response"]["note"]
                    == "Synthetic private HTTP marker"
                )
                require(own.headers["cache-control"] == "no-store")
                teacher = await client.get(
                    "/practice/bookings/" + str(d["booking"]) + "/response",
                    headers={"x-synthetic-subject": str(d["teacher"])},
                )
                require(
                    teacher.status_code == 404
                    and "Synthetic private HTTP marker" not in teacher.text
                )
                require(
                    "Synthetic private HTTP marker"
                    not in json.dumps(events, default=str)
                )

            await check(
                results,
                "http.response_command_receipt_and_note_privacy",
                response_roundtrip,
            )

            async def closed_errors():
                invalid = await client.post(
                    "/practice/bookings/" + str(d["booking"]) + "/responses",
                    json={
                        "command_id": str(uuid4()),
                        "note": "Synthetic secret invalid",
                    },
                    headers=headers,
                )
                require(
                    invalid.status_code == 422
                    and "Synthetic secret invalid" not in invalid.text
                )
                bad = await client.get(
                    "/practice/report-access/cases/bad-target/reports/bad-target/revisions/bad-target",
                    headers=headers,
                )
                require(bad.status_code == 404 and "bad-target" not in bad.text)
                query = await client.get(
                    "/practice/bookings/"
                    + str(d["booking"])
                    + "/response?secret=hidden",
                    headers=headers,
                )
                require(query.status_code == 422 and "hidden" not in query.text)
                beta = CapabilityPolicyAsgiAdapter(
                    app,
                    runtime_posture="ios_external_beta_readonly",
                    mount_mode="enforce",
                    observability_sink=events.append,
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=beta),
                    base_url="http://synthetic.test",
                ) as mobile:
                    response = await mobile.post(
                        "/practice/bookings/" + str(d["booking"]) + "/responses",
                        json={},
                        headers=headers,
                    )
                    require(response.status_code == 403)
                require(
                    "bad-target" not in json.dumps(events, default=str)
                    and "hidden" not in json.dumps(events, default=str)
                )

            await check(
                results, "http.closed_errors_posture_and_path_redaction", closed_errors
            )

            state = getattr(sys.modules.get("report_cases"), "STATE", {})
            if "staff" in state:
                selected = state["staff"]
                owner = selected["d"]
                path = (
                    "/practice/report-access/cases/"
                    + str(selected["case"])
                    + "/reports/"
                    + str(selected["report"]["id"])
                    + "/revisions/"
                    + str(selected["revision"])
                )

                async def staff_commit_error():
                    response = await client.get(
                        path, headers={"x-synthetic-subject": str(owner["recipient"])}
                    )
                    require(
                        response.status_code == 200
                        and response.json()["data"]["schema"]
                        == "C3_STAFF_REFLECTION_READ_V1"
                    )
                    await conn.execute(
                        "create function app.m04_http_audit_failure() returns trigger language plpgsql as $$begin raise exception 'synthetic_http_failure';end$$"
                    )
                    await conn.execute(
                        "create constraint trigger m04_http_audit_failure after insert on app.dpp_report_read_receipts deferrable initially deferred for each row execute function app.m04_http_audit_failure()"
                    )
                    try:
                        failed = await client.get(
                            path,
                            headers={"x-synthetic-subject": str(owner["recipient"])},
                        )
                        require(
                            failed.status_code == 503
                            and failed.json()["detail"]["code"]
                            == "practice_report_read_unavailable"
                        )
                        require(
                            "fields" not in failed.text
                            and "synthetic_http_failure" not in failed.text
                        )
                    finally:
                        await conn.execute(
                            "drop trigger m04_http_audit_failure on app.dpp_report_read_receipts"
                        )
                        await conn.execute("drop function app.m04_http_audit_failure()")
                    query = await client.get(
                        path + "?extra=x",
                        headers={"x-synthetic-subject": str(owner["recipient"])},
                    )
                    require(query.status_code == 422)

                await check(
                    results,
                    "http.staff_exact_projection_commit_failure_503",
                    staff_commit_error,
                )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(old)
        main.READY = ready
        logger.setLevel(level)
    return results
