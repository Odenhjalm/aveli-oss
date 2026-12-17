"""Run in a fresh disposable database: exact prior HI pins remain prior HI pins."""

from uuid import uuid4
from app.services.practice_reflection_registry import (
    load_adopted_definitions,
    CURRENT_HI_REFS,
)
from app.schemas.practice_reports import ReflectionWriteV2
from app.repositories import practice_reports as repo
from tests.dpp_m02_m04.fixtures import svc, report_fixture, tx, check, require, refused


async def run(conn, connect=None):
    results = []
    for entry in load_adopted_definitions():
        if (
            entry["definition_json"].get("schema")
            != "C3_FAMILY_REFLECTION_DEFINITION_V2"
            or entry["definition_ref"] in CURRENT_HI_REFS
        ):
            continue
        d = await report_fixture(conn, entry)
        service = svc(conn)

        async def exact_old():
            prior = None
            for variant in entry["definition_json"]["variants"]:
                permitted = {
                    f["field_id"]: f
                    for f in variant["fields"]
                    if f.get("policy") != "P10A_REQUIRED"
                    and f.get("access") == "editable"
                }
                p = ReflectionWriteV2(
                    command_id=uuid4(),
                    expected_revision=prior,
                    template_ref=entry["definition_ref"],
                    variant_id=variant["variant_id"],
                    answers={key: "Synthetic old body" for key in permitted},
                )
                value, _ = await tx(
                    conn,
                    lambda: service.reflection_write(
                        str(d["provider"]), d["booking"], p
                    ),
                )
                require(
                    value["template_ref"] == entry["definition_ref"]
                    and "storage" not in value["presentation"]
                )
                require({f["field_id"] for f in value["fields"]} == set(permitted))
                if not permitted:
                    require(
                        value["variant_id"] is None
                        and value["variant_label"] is None
                        and value["fields_restricted"]
                    )
                prior = value["revision_ref"]
                prohibited = next(
                    (
                        f
                        for f in variant["fields"]
                        if f.get("policy") == "P10A_REQUIRED"
                    ),
                    None,
                )
                if prohibited:
                    invalid = ReflectionWriteV2(
                        command_id=uuid4(),
                        expected_revision=prior,
                        template_ref=entry["definition_ref"],
                        variant_id=variant["variant_id"],
                        answers={prohibited["field_id"]: "must not be stored"},
                    )
                    await refused(
                        lambda: tx(
                            conn,
                            lambda: service.reflection_write(
                                str(d["provider"]), d["booking"], invalid
                            ),
                        ),
                        "practice_field_closed",
                    )
            report = await repo.report(conn, d["booking"])
            await refused(
                lambda: service.staff_read_after_commit(
                    str(d["admin"]), uuid4(), report["id"], prior
                ),
                "practice_not_found",
            )

        await check(
            results, "report.unchanged_historical_hi_" + entry["family_id"], exact_old
        )
    return results
