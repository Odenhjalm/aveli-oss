"""M06 Flutter fixtures from real C2/C3 services and disposable PostgreSQL.

Only synthetic subjects are exported. The captured route composers, rather than
handwritten DTOs, own every response and text bundle. This is local evidence;
it does not activate routes or claim production/provider verification.
"""

import json
import os
from pathlib import Path
from uuid import uuid4
from fastapi.encoders import jsonable_encoder

from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.routes import diploma_requirements as requirement_routes
from app.routes import practice_bookings as booking_routes
from app.routes import practice_reports as report_routes
from app.routes import assessments as assessment_routes
from app.schemas.practice_bookings import BookingAccept, CommandWrite
from app.schemas.practice_reports import ReflectionWriteV2
from app.services import diploma_requirement_materials as materials
from app.services import diploma_requirements as requirements
from app.services.practice_reflection_registry import (
    CURRENT_HI_REFS,
    load_adopted_definitions,
)
from app.services import text_catalog_service as texts
from app.services import assessment_attempt_service as attempts
from tests.dpp_m01_m03 import booking_cases as bookings
from tests.dpp_m02_m04.fixtures import report_fixture, svc, tx


def captured(response):
    return json.loads(response.body)


async def run(conn, connect=None):
    assert conn.info.host == "127.0.0.1"
    destination = Path(os.environ["DPP_M06_FIXTURE_DIR"])
    destination.mkdir(parents=True, exist_ok=True)
    result = {
        "provenance": {
            "kind": "owned_real_postgresql_service_route_composition",
            "synthetic_subjects_only": True,
            "activation": False,
        },
        "bootstrap": texts.practice_bootstrap_bundle(),
    }
    d = await bookings.seed_pending(conn)
    service = bookings.service(conn)
    actor, family, round_ref = map(str, (d["provider"], d["family"], d["round"]))

    async def booking_read(method, *args):
        return captured(booking_routes.envelope(await tx(conn, lambda: method(*args))))

    result["pending"] = {
        "family": family,
        "round": round_ref,
        "workspace": await booking_read(service.workspace, actor, family, round_ref),
        "contact_empty": await booking_read(service.contact_read, actor),
        "link_empty": await booking_read(service.link_read, actor, family, round_ref),
        "slots_empty": await booking_read(service.slot_list, actor, family, round_ref),
        "bookings_empty": await booking_read(service.booking_list, actor),
    }
    pending = result["pending"]
    passed = await tx(conn, lambda: attempts.read_result(
        user_id=actor, attempt_id=str(d["attempt"]), conn=conn,
    ))
    lifecycle = await tx(conn, lambda: attempts.read_lifecycle(
        user_id=actor, attempt_id=str(d["attempt"]), conn=conn,
    ))
    pending["result"] = captured(await assessment_routes._result_with_bundles(
        passed, {"scope": "family", "course_family_id": family}, user_id=actor,
    ))
    pending["lifecycle"] = captured(await assessment_routes._lifecycle_with_bundles(lifecycle, user_id=actor))
    current_requirements = await tx(conn, lambda: requirements.learner_read(
        conn, subject_id=actor, family_id=family,
    ))
    exact_requirements = await tx(conn, lambda: requirements.learner_read(
        conn, subject_id=actor, family_id=family, round_ref=round_ref,
        requirements_version_ref=str(d["requirement_version"]),
    ))
    pending["requirements_current"] = captured(requirement_routes.respond(current_requirements, requirements.LEARNER))
    pending["requirements_exact"] = captured(requirement_routes.respond(exact_requirements, requirements.LEARNER))
    assert pending["result"]["passed"] and pending["result"]["credential"] is None
    assert pending["workspace"]["data"]["state"] == "pending_practice"
    assert pending["workspace"]["data"]["qualification_progress"]["diploma_peers"]["required_count"] == 3
    assert pending["workspace"]["data"]["qualification_progress"]["teacher"]["required_count"] == 1
    contact, link, token, slot = await bookings.setup_offer(conn, d)
    pending.update(
        contact_saved=captured(booking_routes.envelope(contact)),
        link_created=captured(booking_routes.envelope(link, status=201)),
        slot_created=captured(booking_routes.envelope(slot, status=201)),
        slots=await booking_read(service.slot_list, actor, family, round_ref),
    )
    accepted, replayed = await bookings.write(
        conn, d["recipient"], "booking_accept",
        BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]), token=token,
    )
    assert not replayed
    booking = accepted["booking_ref"]
    pending.update(
        booking=await booking_read(service.booking_read, actor, booking),
        bookings=await booking_read(service.booking_list, actor),
    )
    cancellation = CommandWrite(command_id=uuid4())
    cancelled, replayed = await bookings.write(
        conn, actor, "booking_cancel", cancellation, ref=booking,
    )
    replay, replayed_again = await bookings.write(
        conn, actor, "booking_cancel", cancellation, ref=booking,
    )
    assert not replayed and replayed_again and cancelled == replay
    pending.update(
        cancellation_request=cancellation.model_dump(mode="json"),
        cancelled=captured(booking_routes.envelope(cancelled)),
        cancellation_replay=captured(booking_routes.envelope(replay)),
        cancellation_command=await booking_read(service.command_read, actor, cancellation.command_id),
    )

    families = []
    for entry in load_adopted_definitions():
        if entry["definition_ref"] not in CURRENT_HI_REFS:
            continue
        fixture = await report_fixture(conn, entry)
        reports = svc(conn)
        provider = str(fixture["provider"])
        booking = fixture["booking"]
        family = str(fixture["family"])
        round_ref = str(fixture["round"])
        version_ref = str(fixture["requirement_version"])
        material = await tx(conn, lambda: materials.material_read(
            conn, actor_id=provider, family_id=family,
            material_ref=entry["definition_ref"], round_ref=round_ref,
            version_ref=version_ref,
        ))
        requirement = await tx(conn, lambda: requirements.learner_read(
            conn, subject_id=provider, family_id=family, round_ref=round_ref,
            requirements_version_ref=version_ref,
        ))
        initial = await tx(conn, lambda: reports.reflection_read(provider, booking))
        item = {
            "family": family, "round": round_ref, "booking": str(booking),
            "requirements_version_ref": version_ref,
            "requirements": captured(requirement_routes.respond(requirement, requirements.LEARNER)),
            "material": captured(requirement_routes.respond(material, materials.BUNDLE)),
            "initial": captured(report_routes.envelope(initial)),
            "variants": [],
        }
        member = bookings.service(conn)
        for name, operation in {
            "workspace": lambda: member.workspace(provider, family, round_ref),
            "contact": lambda: member.contact_read(provider),
            "link": lambda: member.link_read(provider, family, round_ref),
            "slots": lambda: member.slot_list(provider, family, round_ref),
            "booking_view": lambda: member.booking_read(provider, booking),
            "bookings": lambda: member.booking_list(provider),
        }.items():
            item[name] = captured(booking_routes.envelope(await tx(conn, operation)))
        previous = None
        for variant in [None, *entry["definition_json"]["variants"]]:
            answers = {} if variant is None else {
                field["field_id"]: "Syntetisk egen reflektion " + field["field_id"]
                for field in variant["fields"]
            }
            request = ReflectionWriteV2(
                command_id=uuid4(), expected_revision=previous,
                template_ref=entry["definition_ref"],
                variant_id=variant["variant_id"] if variant else None,
                answers=answers,
            )
            saved, repeated = await tx(conn, lambda: reports.reflection_write(provider, booking, request))
            replay, repeated_again = await tx(conn, lambda: reports.reflection_write(provider, booking, request))
            reread = await tx(conn, lambda: reports.reflection_read(provider, booking))
            command = await tx(conn, lambda: reports.command_read(provider, request.command_id))
            assert not repeated and repeated_again and saved == replay
            assert reread["revision_ref"] == saved["revision_ref"]
            assert reread["fields"] == saved["fields"]
            assert "storage" in saved["presentation"]
            assert [field["field_id"] for field in saved["fields"]] == list(answers)
            variant_capture = {
                "request": request.model_dump(mode="json"),
                "saved": captured(report_routes.envelope(saved)),
                "replay": captured(report_routes.envelope(replay)),
                "reread": captured(report_routes.envelope(reread)),
                "command": captured(booking_routes.envelope(command)),
            }
            if variant is None:
                item["empty_saved"] = variant_capture
            else:
                item["variants"].append(variant_capture)
            previous = saved["revision_ref"]
        families.append(item)
    assert len(families) == 2 and sum(len(f["variants"]) for f in families) == 7
    result["families"] = families
    (destination / "student.json").write_text(
        json.dumps(jsonable_encoder(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return [{
        "id": "m06.student.real_service_fixtures_seven_variants",
        "status": "PASS",
        "detail": "Real C2/C3 projections, cancellation replay, seven optional variants, save/read/replay receipts",
    }]
