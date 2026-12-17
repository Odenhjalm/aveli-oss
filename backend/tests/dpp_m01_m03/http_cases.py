"""Mounted ASGI + canonical capability registry proofs against disposable PG.

Only identity authentication is replaced by an explicit synthetic header. The
actual route parsing, transactions, membership, ownership, projection and policy
adapter run unchanged. No external authentication or provider service is called.
"""

from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms

import importlib.util
import json
import logging
import sys
import traceback
from pathlib import Path
from uuid import uuid4
import httpx
from fastapi import HTTPException, Request


def require(value, message="HTTP invariant failed"):
    if not value:
        raise AssertionError(message)


async def run(conn, connect=None):
    from app.auth import require_app_entry
    from app import main as app_main

    fastapi_app = app_main.fastapi_app
    from app.capability_policy_asgi import CapabilityPolicyAsgiAdapter

    if "booking_cases" in sys.modules:
        fixture = sys.modules["booking_cases"]
    else:
        spec = importlib.util.spec_from_file_location(
            "booking_cases", Path(__file__).with_name("booking_cases.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        sys.modules["booking_cases"] = fixture
        spec.loader.exec_module(fixture)
    results = []
    events = []
    statuses = []

    async def observed(response):
        statuses.append(response.status_code)

    async def case(name, fn):
        try:
            await fn()
            results.append(
                {
                    "id": "m03.http." + name,
                    "status": "PASS",
                    "detail": "Mounted ASGI, real database and canonical registry assertion passed",
                }
            )
        except Exception as exc:
            frames = traceback.extract_tb(exc.__traceback__)
            failed_line = (
                frames[-2].lineno if frames[-1].name == "require" else frames[-1].lineno
            )
            results.append(
                {
                    "id": "m03.http." + name,
                    "status": "FAIL",
                    "detail": type(exc).__name__ + ": line " + str(failed_line),
                    "http_statuses": list(statuses),
                }
            )

    async def synthetic_entry(request: Request):
        value = request.headers.get("x-synthetic-subject")
        if not value:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return {"id": value}

    original = fastapi_app.dependency_overrides.get(require_app_entry)
    original_ready = app_main.READY
    # The separate live-runtime proof owns real startup/health/ready checks.
    # This mounted-router test isolates requests, not the startup background jobs.
    app_main.READY = True
    fastapi_app.dependency_overrides[require_app_entry] = synthetic_entry
    client_logger = logging.getLogger("httpx")
    old_level = client_logger.level
    client_logger.setLevel(logging.WARNING)
    app = CapabilityPolicyAsgiAdapter(
        fastapi_app,
        runtime_posture="canonical_production_web",
        mount_mode="enforce",
        observability_sink=events.append,
    )
    try:
        d = await fixture.seed_pending(conn)
        # Use the actual configured runtime key for links issued by these routes.
        from app.services.practice_booking_service import PracticeService
        from app.schemas.practice_bookings import ContactWrite, LinkWrite, SlotWrite
        from app.services.swedish_time import to_swedish
        from datetime import datetime, timezone, timedelta

        svc = PracticeService(conn)
        async with conn.transaction():
            contact, _ = await svc.mutate(
                str(d["provider"]),
                "contact_write",
                ContactWrite(
                    command_id=uuid4(),
                    expected_revision=None,
                    provider_given_name="HTTP Testnamn",
                    phone_number="+46701740607",
                ),
            )
            link, _ = await svc.mutate(
                str(d["provider"]),
                "link_issue",
                LinkWrite(command_id=uuid4(), expected_link_ref=None, mode="issue_new"),
                family=str(d["family"]),
                round_ref=str(d["round"]),
            )
            slot, _ = await svc.mutate(
                str(d["provider"]),
                "slot_create",
                SlotWrite(
                    command_id=uuid4(),
                    starts_at=to_swedish(
                        (datetime.now(timezone.utc) + timedelta(hours=40)).replace(
                            second=0, microsecond=0
                        )
                    ).isoformat(),
                    duration_minutes=30,
                ),
                family=str(d["family"]),
                round_ref=str(d["round"]),
            )
        token = link["link"]["invitation_url"].rsplit("/", 1)[1]

        def headers(who):
            return {"x-synthetic-subject": str(d[who])}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://synthetic.test",
            event_hooks={"response": [observed]},
        ) as client:

            async def auth_and_bootstrap():
                response = await client.get("/practice/presentation-texts")
                require(response.status_code == 200)
                public = response.json()
                require(len(public["texts"]) == 25)
                require(
                    all(k.startswith("practice.bootstrap.") for k in public["texts"])
                )
                response = await client.get("/practice/invitations/" + token)
                require(response.status_code == 401)
                require(token not in response.text)

            await case("public_exact_allowlist_and_private_auth", auth_and_bootstrap)

            async def request_boundaries():
                probes = [
                    (
                        "GET",
                        "/practice/families/not-a-uuid/rounds/not-a-ref",
                        None,
                        404,
                        "practice_not_found",
                    ),
                    (
                        "GET",
                        "/practice/profile/contact?cursor=forbidden",
                        None,
                        422,
                        "practice_request_invalid",
                    ),
                    (
                        "GET",
                        "/practice/bookings?cursor=",
                        None,
                        422,
                        "practice_request_invalid",
                    ),
                    (
                        "GET",
                        "/practice/invitations/invalid-token",
                        None,
                        410,
                        "practice_link_unavailable",
                    ),
                    (
                        "PUT",
                        "/practice/profile/contact",
                        {
                            "command_id": str(uuid4()),
                            "expected_revision": None,
                            "provider_given_name": "PRIVATE-MARKER",
                            "phone_number": "PRIVATE-MARKER",
                            "extra": "PRIVATE-MARKER",
                        },
                        422,
                        "practice_request_invalid",
                    ),
                    (
                        "POST",
                        f"/practice/families/{d['family']}/rounds/{d['round']}/slots",
                        {
                            "command_id": str(uuid4()),
                            "starts_at": "PRIVATE-MARKER",
                            "duration_minutes": True,
                        },
                        422,
                        "practice_time_invalid",
                    ),
                ]
                for method, path, body, status, code in probes:
                    response = (
                        await client.request(
                            method, path, json=body, headers=headers("provider")
                        )
                        if body is not None
                        else await client.request(
                            method, path, headers=headers("provider")
                        )
                    )
                    require(response.status_code == status)
                    value = response.json()
                    require(value["detail"]["code"] == code)
                    require(value["detail"]["facts"] == {})
                    require("PRIVATE-MARKER" not in response.text)
                    require(response.headers.get("cache-control") == "no-store")
                response = await client.put(
                    "/practice/profile/contact",
                    content=b'{"private":"' + b"x" * 18000 + b'"}',
                    headers=headers("provider"),
                )
                require(response.status_code == 422)
                require(response.json()["detail"]["code"] == "practice_request_invalid")
                response = await client.put(
                    "/practice/profile/contact",
                    content=b"{broken",
                    headers=headers("provider"),
                )
                require(response.status_code == 422)
                require(response.json()["detail"]["code"] == "practice_request_invalid")

            await case(
                "sanitized_uuid_query_json_body_time_and_size_errors",
                request_boundaries,
            )

            booking = None

            async def actual_accept_privacy_and_replay():
                nonlocal booking
                response = await client.get(
                    "/practice/invitations/" + token, headers=headers("recipient")
                )
                require(response.status_code == 200)
                require(response.headers.get("cache-control") == "no-store")
                value = response.json()["data"]
                require("phone" not in value)
                require("qualification_progress" not in value)
                payload = {"command_id": str(uuid4()), "slot_ref": slot["slot_ref"], "terms_acceptance": accepted_practice_terms()}
                response = await client.post(
                    "/practice/invitations/" + token + "/bookings",
                    json=payload,
                    headers=headers("recipient"),
                )
                require(response.status_code == 201)
                booking = response.json()["data"]
                require(booking["phone"] is not None)
                require(booking["viewer"] == "recipient")
                require(response.headers.get("cache-control") == "no-store")
                replay = await client.post(
                    "/practice/invitations/" + token + "/bookings",
                    json=payload,
                    headers=headers("recipient"),
                )
                require(replay.status_code == 200)
                require(replay.json()["data"]["booking_ref"] == booking["booking_ref"])
                command = await client.get(
                    "/practice/commands/" + payload["command_id"],
                    headers=headers("recipient"),
                )
                require(command.status_code == 200)
                require(
                    command.json()["text_bundles"][0]["bundle_id"]
                    == "practice.recipient.v1"
                )
                response = await client.get(
                    "/practice/bookings/" + booking["booking_ref"],
                    headers=headers("provider"),
                )
                require(response.status_code == 200)
                require("phone" not in response.json()["data"])
                require("response_receipt" not in response.json()["data"])
                response = await client.get(
                    "/practice/bookings/" + booking["booking_ref"],
                    headers=headers("other"),
                )
                require(response.status_code == 404)
                require(response.json()["detail"]["code"] == "practice_not_found")
                response = await client.get(
                    "/practice/bookings", headers=headers("recipient")
                )
                require(response.status_code == 200)
                require(len(response.json()["data"]["items"]) == 1)

            await case(
                "committed_accept_original_replay_and_exact_party_projection",
                actual_accept_privacy_and_replay,
            )

            async def posture_and_observation():
                beta = CapabilityPolicyAsgiAdapter(
                    fastapi_app,
                    runtime_posture="ios_external_beta_readonly",
                    mount_mode="enforce",
                    observability_sink=events.append,
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=beta),
                    base_url="http://synthetic.test",
                    event_hooks={"response": [observed]},
                ) as mobile:
                    response = await mobile.get(
                        "/practice/profile/contact", headers=headers("provider")
                    )
                    require(response.status_code == 200)
                    response = await mobile.put(
                        "/practice/profile/contact",
                        json={},
                        headers=headers("provider"),
                    )
                    require(response.status_code == 403)
                await client.get(
                    "/practice/invitations/" + token + "/unexpected",
                    headers=headers("recipient"),
                )
                observations_json = json.dumps(events, default=str)
                require(
                    token not in observations_json,
                    "Invitation bearer appeared in safe policy observations",
                )
                require("PRIVATE-MARKER" not in observations_json)
                require(bool(events))

            await case(
                "beta_write_denied_and_match_unmatch_tokens_redacted",
                posture_and_observation,
            )
    except Exception as exc:
        results.append(
            {"id": "m03.http.fixture", "status": "FAIL", "detail": type(exc).__name__}
        )
    finally:
        app_main.READY = original_ready
        if original is None:
            fastapi_app.dependency_overrides.pop(require_app_entry, None)
        else:
            fastapi_app.dependency_overrides[require_app_entry] = original
        client_logger.setLevel(old_level)
    return results
