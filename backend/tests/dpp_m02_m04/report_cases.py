"""M04 A12/A26 body tests on adopted definitions and real PostgreSQL."""

from uuid import uuid4
from app.schemas.practice_reports import ReflectionWriteV1, ReflectionWriteV2
from app.services.practice_reflection_registry import (
    load_adopted_definitions,
    CURRENT_HI_REFS,
)
from app.repositories import practice_reports as repo
from tests.dpp_m02_m04.fixtures import svc, require, refused, check, tx, report_fixture

STATE = {}


async def run(conn, connect=None):
    require(conn.info.host == "127.0.0.1" and conn.info.port == 55496)
    results = []
    for entry in load_adopted_definitions():
        if (
            entry["definition_ref"] not in CURRENT_HI_REFS
            and entry["definition_json"].get("schema")
            != "C3_FAMILY_REFLECTION_DEFINITION_V1"
        ):
            continue
        d = await report_fixture(conn, entry)
        service = svc(conn)
        definition = entry["definition_json"]
        previous = None
        if "variants" in definition:

            async def variants():
                nonlocal previous
                empty = ReflectionWriteV2(
                    command_id=uuid4(),
                    expected_revision=None,
                    template_ref=entry["definition_ref"],
                    variant_id=None,
                    answers={},
                )
                view, _ = await tx(
                    conn,
                    lambda: service.reflection_write(
                        str(d["provider"]), d["booking"], empty
                    ),
                )
                require(view["variant_id"] is None and view["fields"] == [])
                previous = view["revision_ref"]
                for variant in definition["variants"]:
                    answers = {
                        f["field_id"]: "Synthetic private " + f["field_id"]
                        for f in variant["fields"]
                    }
                    payload = ReflectionWriteV2(
                        command_id=uuid4(),
                        expected_revision=previous,
                        template_ref=entry["definition_ref"],
                        variant_id=variant["variant_id"],
                        answers=answers,
                    )
                    view, _ = await tx(
                        conn,
                        lambda: service.reflection_write(
                            str(d["provider"]), d["booking"], payload
                        ),
                    )
                    require(
                        view["variant_id"] == variant["variant_id"]
                        and view["variant_label"] == variant["label"]
                    )
                    require(
                        [
                            (
                                f["field_id"],
                                f["label"],
                                f["help"],
                                f["required"],
                                f["value"],
                            )
                            for f in view["fields"]
                        ]
                        == [
                            (
                                f["field_id"],
                                f["label"],
                                f["help"],
                                False,
                                answers[f["field_id"]],
                            )
                            for f in variant["fields"]
                        ]
                    )
                    require("storage" in view["presentation"])
                    replay, replayed = await tx(
                        conn,
                        lambda: service.reflection_write(
                            str(d["provider"]), d["booking"], payload
                        ),
                    )
                    require(replayed and replay == view)
                    previous = view["revision_ref"]
                report = await repo.report(conn, d["booking"])
                STATE[str(d["family"])] = {
                    "d": d,
                    "entry": entry,
                    "report": report,
                    "revision": previous,
                    "variant": definition["variants"][-1],
                }

            await check(results, "report.exact_variants_" + str(d["family"]), variants)
            if not previous:
                continue

            async def policy_and_cas():
                selected = definition["variants"][-1]
                first = selected["fields"][0]["field_id"]
                for bad_value in (True, 12, [], {"private": "invalid"}):
                    typed = ReflectionWriteV2(
                        command_id=uuid4(),
                        expected_revision=previous,
                        template_ref=entry["definition_ref"],
                        variant_id=selected["variant_id"],
                        answers={first: bad_value},
                    )
                    await refused(
                        lambda: tx(
                            conn,
                            lambda: service.reflection_write(
                                str(d["provider"]), d["booking"], typed
                            ),
                        ),
                        "practice_request_invalid",
                    )
                stale = ReflectionWriteV2(
                    command_id=uuid4(),
                    expected_revision=None,
                    template_ref=entry["definition_ref"],
                    variant_id=selected["variant_id"],
                    answers={},
                )
                await refused(
                    lambda: tx(
                        conn,
                        lambda: service.reflection_write(
                            str(d["provider"]), d["booking"], stale
                        ),
                    )
                )
                await refused(
                    lambda: tx(
                        conn,
                        lambda: service.reflection_read(
                            str(d["recipient"]), d["booking"]
                        ),
                    ),
                    "practice_not_found",
                )
                await refused(
                    lambda: tx(
                        conn,
                        lambda: service.reflection_read(str(d["admin"]), d["booking"]),
                    ),
                    "practice_not_found",
                )
                teacher = await tx(
                    conn,
                    lambda: service.reflection_read(
                        str(d["teacher"]), d["booking"], teacher_family=d["family"]
                    ),
                )
                require(teacher["actions"] == [] and "note" not in str(teacher.keys()))
                report = await repo.report(conn, d["booking"])
                require(
                    (
                        await repo.one(
                            conn,
                            "select expires_at=app.dpp_add_utc_months(first_saved_at,12) as valid from app.dpp_practice_reports where id=%s",
                            (report["id"],),
                        )
                    )["valid"]
                )
                # Partial erasure applies immediately while the physical body remains.
                await conn.execute(
                    "select app.dpp_erase_report(%s,%s,%s,%s,%s,%s)",
                    (
                        d["provider"],
                        report["id"],
                        previous,
                        first,
                        "synthetic-erasure",
                        uuid4(),
                    ),
                )
                view = await tx(
                    conn,
                    lambda: service.reflection_read(str(d["provider"]), d["booking"]),
                )
                require(
                    first not in {f["field_id"] for f in view["fields"]}
                    and view["fields_restricted"]
                )
                require(
                    (
                        await repo.one(
                            conn,
                            "select count(*) as n from app.dpp_report_field_bodies where revision_id=%s and field_id=%s",
                            (previous, first),
                        )
                    )["n"]
                    == 1
                )
                # No unknown key, cross-variant answer or omitted variant fallback.
                invalid = ReflectionWriteV2(
                    command_id=uuid4(),
                    expected_revision=previous,
                    template_ref=entry["definition_ref"],
                    variant_id=None,
                    answers={first: "x"},
                )
                await refused(
                    lambda: tx(
                        conn,
                        lambda: service.reflection_write(
                            str(d["provider"]), d["booking"], invalid
                        ),
                    ),
                    "practice_request_invalid",
                )

            await check(
                results,
                "report.closed_cas_readers_partial_erasure_" + str(d["family"]),
                policy_and_cas,
            )
        else:

            async def original_v1():
                fields = definition["fields"]
                answers = {
                    f["field_id"]: "Synthetic optional reflection"
                    for f in fields
                    if f["access"] == "editable" and f.get("policy") != "P10A_REQUIRED"
                }
                payload = ReflectionWriteV1(
                    command_id=uuid4(),
                    expected_revision=None,
                    template_ref=entry["definition_ref"],
                    answers=answers,
                )
                view, _ = await tx(
                    conn,
                    lambda: service.reflection_write(
                        str(d["provider"]), d["booking"], payload
                    ),
                )
                require(
                    "schema" not in view
                    and "storage" not in view["presentation"]
                    and view["template_ref"] == entry["definition_ref"]
                )
                require(
                    view["fields_restricted"]
                    and all(
                        f["field_id"]
                        not in {
                            x["field_id"]
                            for x in fields
                            if x.get("policy") == "P10A_REQUIRED"
                        }
                        for f in view["fields"]
                    )
                )
                copy, replay = await tx(
                    conn,
                    lambda: service.reflection_write(
                        str(d["provider"]), d["booking"], payload
                    ),
                )
                require(replay and copy == view)
                closed = next(f for f in fields if f.get("policy") == "P10A_REQUIRED")
                invalid = payload.model_copy(
                    update={
                        "command_id": uuid4(),
                        "expected_revision": view["revision_ref"],
                        "answers": {
                            "unknown": True,
                            closed["field_id"]: {"must": "never be saved"},
                        },
                    }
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

            await check(results, "report.original_v1_" + str(d["family"]), original_v1)

    if not STATE:
        return results
    selected = next(iter(STATE.values()))
    d, entry, r, revision = (
        selected["d"],
        selected["entry"],
        selected["report"],
        selected["revision"],
    )
    allfields = [f["field_id"] for f in selected["variant"]["fields"]]
    fields = allfields[1:]
    service = svc(conn)
    case_id, binding, grant = uuid4(), uuid4(), uuid4()

    async def staff_scope():
        async with conn.transaction():
            await conn.execute(
                """insert into app.dpp_report_responsible_bindings(id,subject_id,owner_identity,authority_ref,decision_sha256,identity_verification_ref,registrar_subject_id,registration_authority_ref,command_id)
              values(%s,%s,'person:owner','synthetic-authority',%s,'synthetic-identity',%s,'synthetic-registration',%s)""",
                (binding, d["admin"], "1" * 64, d["teacher"], uuid4()),
            )
            await conn.execute(
                """insert into app.dpp_report_read_cases(id,binding_id,purpose,policy_ref,decision_ref,registrar_subject_id,command_id)
              values(%s,%s,'report_review',%s,'synthetic-case',%s,%s)""",
                (case_id, binding, d["policy_ref"], d["teacher"], uuid4()),
            )
            for field in fields:
                await conn.execute(
                    "insert into app.dpp_report_case_targets(case_id,report_id,revision_id,field_id) values(%s,%s,%s,%s)",
                    (case_id, r["id"], revision, field),
                )
            await conn.execute(
                """insert into app.dpp_report_read_grants(id,case_id,binding_id,reviewer_subject_id,starts_at,ends_at,decision_ref,registrar_subject_id,command_id,registered_at)
              values(%s,%s,%s,%s,statement_timestamp(),statement_timestamp()+interval '1 hour','synthetic-grant',%s,%s,statement_timestamp())""",
                (grant, case_id, binding, d["recipient"], d["teacher"], uuid4()),
            )
            await conn.execute(
                "insert into app.dpp_report_grant_targets(grant_id,case_id,report_id,revision_id,field_id) values(%s,%s,%s,%s,%s)",
                (grant, case_id, r["id"], revision, fields[0]),
            )
        await refused(
            lambda: service.staff_read_after_commit(
                str(d["admin"]), case_id, r["id"], revision
            ),
            "practice_report_read_unavailable",
        )
        await conn.execute(
            "update app.dpp_report_access_control set enforced_at=clock_timestamp(),release_ref='synthetic-local',policy_ref=%s,authority_sha256=%s where id=1",
            (d["policy_ref"], "2" * 64),
        )
        dto = await service.staff_read_after_commit(
            str(d["recipient"]), case_id, r["id"], revision
        )
        expected = {
            "schema",
            "case_ref",
            "report_ref",
            "revision_ref",
            "template_ref",
            "saved_at",
            "variant_id",
            "variant_label",
            "fields",
            "fields_restricted",
            "presentation",
            "actions",
        }
        require(
            set(dto) == expected
            and dto["fields_restricted"] is False
            and len(dto["fields"]) == 1
        )
        require(
            set(dto["fields"][0]) == {"field_id", "label", "help", "value"}
            and set(dto["presentation"])
            == {"title", "body", "optional", "privacy", "readers", "storage"}
        )
        require(dto["actions"] == [])
        await refused(
            lambda: tx(
                conn,
                lambda: service.staff_read_after_commit(
                    str(d["admin"]), case_id, r["id"], revision
                ),
            ),
            "practice_report_read_unavailable",
        )
        await refused(
            lambda: service.staff_read_after_commit(
                str(d["teacher"]), case_id, r["id"], revision
            ),
            "practice_not_found",
        )
        await refused(
            lambda: service.staff_read_after_commit(
                str(d["recipient"]), uuid4(), r["id"], revision
            ),
            "practice_not_found",
        )
        STATE["staff"] = {
            **selected,
            "case": case_id,
            "grant": grant,
            "binding": binding,
            "field": fields[0],
        }

    await check(results, "staff.closed_exact_grant_and_real_commit", staff_scope)

    async def audit_failure():
        valid = await service.staff_read_after_commit(
            str(d["admin"]), case_id, r["id"], revision
        )
        require(bool(valid["fields"]))
        before = (
            await repo.one(
                conn, "select count(*) as n from app.dpp_report_read_receipts"
            )
        )["n"]
        await conn.execute(
            "create function app.m04_synthetic_audit_failure() returns trigger language plpgsql as $$begin raise exception 'synthetic_audit_failure';end$$"
        )
        await conn.execute(
            "create constraint trigger m04_synthetic_audit_failure after insert on app.dpp_report_read_receipts deferrable initially deferred for each row execute function app.m04_synthetic_audit_failure()"
        )
        delivered = None
        try:
            try:
                delivered = await service.staff_read_after_commit(
                    str(d["admin"]), case_id, r["id"], revision
                )
            except Exception:
                pass
            require(
                delivered is None
                and (
                    await repo.one(
                        conn, "select count(*) as n from app.dpp_report_read_receipts"
                    )
                )["n"]
                == before
            )
        finally:
            await conn.execute(
                "drop trigger m04_synthetic_audit_failure on app.dpp_report_read_receipts"
            )
            await conn.execute("drop function app.m04_synthetic_audit_failure()")

    await check(results, "staff.deferred_commit_failure_no_body", audit_failure)
    return results
