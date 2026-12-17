"""M01 integration cases executed only by the disposable PostgreSQL harness."""

import asyncio
import traceback
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

from app.repositories import diploma_requirements as repo
from app.schemas.diploma_requirements import DraftPut, Publish
from app.services import diploma_requirements as service
from app.services import practice_reflection_registry as registry
from tests.dpp_m01_m03.booking_cases import seed_pending


def require(condition, message="M01 invariant failed"):
    if not condition:
        raise AssertionError(message)


async def run(conn, connect=None):
    results = []

    async def case(name, fn):
        try:
            async with conn.transaction():
                await fn()
            results.append(
                {
                    "id": "m01." + name,
                    "status": "PASS",
                    "detail": "Disposable PostgreSQL invariant verified",
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "m01." + name,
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

    async def refused(operation, code):
        try:
            await operation()
        except service.DiplomaRequirementsError as exc:
            require(exc.code == code, "Wrong sanitized refusal")
            return
        raise AssertionError("Operation unexpectedly accepted")

    try:
        d = await seed_pending(conn)
        ids = {key: str(value) for key, value in d.items()}
    except Exception as exc:
        return [{"id": "m01.fixture", "status": "FAIL", "detail": type(exc).__name__}]
    family, teacher, student = ids["family"], ids["teacher"], ids["provider"]

    async def pinned_without_purchase():
        result = await service.learner_read(conn, subject_id=student, family_id=family)
        require(result["read_state"] == "pinned")
        require(result["requirements_version_ref"] == ids["requirement_version"])
        require(
            [r["requirement_type"] for r in result["items"]]
            == ["subtests", "final_exam", "practice"]
        )
        require(
            result["items"][0]["fulfilled"] is True
            and result["items"][1]["fulfilled"] is True
        )
        require(result["items"][2]["fulfilled"] is False)
        require(result["credential"] is None and result["optional_pro"] is None)
        require(result["diploma_progress"]["state"] == "pending_practice")
        require(
            not await repo.one(
                conn,
                "select id from app.credentials where user_id=%s and course_family_id=%s",
                (student, family),
            )
        )

    await case(
        "own_pin_without_current_purchase_and_no_issuance", pinned_without_purchase
    )

    async def foreign_pin():
        await refused(
            lambda: service.learner_read(
                conn,
                subject_id=ids["other"],
                family_id=family,
                round_ref=ids["round"],
                requirements_version_ref=ids["requirement_version"],
            ),
            "course_family_not_found",
        )
        await refused(
            lambda: service.learner_read(
                conn,
                subject_id=student,
                family_id=family,
                round_ref=ids["round"],
                requirements_version_ref="unknown-ref",
            ),
            "course_family_not_found",
        )
        await refused(
            lambda: service.learner_read(
                conn, subject_id=ids["recipient"], family_id=family
            ),
            "assessment_access_denied",
        )

    await case("foreign_refs_and_preview_access", foreign_pin)

    async def committed_pass_without_round():
        aid = uuid4()
        await repo.execute(
            conn,
            """insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at)
            select %s,%s,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at
            from app.assessment_attempts where id=%s""",
            (aid, d["recipient"], d["attempt"]),
        )
        before = await repo.one(
            conn,
            "select count(*) as n from app.dpp_qualification_rounds where subject_id=%s",
            (d["recipient"],),
        )
        try:
            await service.learner_read(
                conn, subject_id=ids["recipient"], family_id=family
            )
        except service.DiplomaRequirementsError as exc:
            detail = exc.detail()
            require(exc.code == "qualification_evidence_unavailable")
            require(
                detail["read_state"] == "recovery"
                and detail["recovery"]["state"] == "required"
            )
            require(detail["recovery"]["action"]["target"]["attempt_id"] == str(aid))
        else:
            raise AssertionError("Unbound committed pass was shown as preview")
        after = await repo.one(
            conn,
            "select count(*) as n from app.dpp_qualification_rounds where subject_id=%s",
            (d["recipient"],),
        )
        require(before["n"] == after["n"] == 0)

    await case(
        "committed_pass_without_round_is_recovery_and_get_writes_nothing",
        committed_pass_without_round,
    )

    async def wrong_teacher():
        await refused(
            lambda: service.studio_read(conn, family_id=family, actor_id=ids["other"]),
            "course_family_not_found",
        )

    await case("family_owner_only", wrong_teacher)

    saved = {}

    def body(command=None, expected=None, method="Synthetic revised method"):
        return DraftPut.model_validate(
            {
                "command_id": str(command or uuid4()),
                "expected_draft_revision": expected,
                "requirements": [
                    {"requirement_type": "subtests"},
                    {"requirement_type": "final_exam"},
                    {
                        "requirement_type": "practice",
                        "qualification_policy": {
                            "kind": "qualified_recipients_or_teacher_v1"
                        },
                        "required_duration_minutes": 45,
                        "method_text": method,
                        "pdf_template_refs": [],
                        "reflection_template_ref": "synthetic:" + ids["template"],
                    },
                ],
            }
        )

    async def save_and_replay():
        payload = body()
        first, status = await service.save_draft(
            conn, family_id=family, actor_id=teacher, payload=payload
        )
        require(status == 200 and first["command"]["replayed"] is False)
        revision = first["command"]["draft_revision"]
        replay, _ = await service.save_draft(
            conn, family_id=family, actor_id=teacher, payload=payload
        )
        require(
            replay["command"]["replayed"] is True
            and replay["command"]["draft_revision"] == revision
        )
        await refused(
            lambda: service.save_draft(
                conn,
                family_id=family,
                actor_id=teacher,
                payload=body(
                    command=payload.command_id, method="Different immutable content"
                ),
            ),
            "command_conflict",
        )
        await refused(
            lambda: service.save_draft(
                conn, family_id=family, actor_id=teacher, payload=body()
            ),
            "requirements_draft_changed",
        )
        saved.update(revision=revision, payload=payload)

    await case("draft_cas_and_original_command_replay", save_and_replay)

    async def publish_and_pin():
        payload = Publish(command_id=uuid4(), expected_draft_revision=saved["revision"])
        first, status = await service.publish(
            conn, family_id=family, actor_id=teacher, payload=payload
        )
        require(status == 201 and first["draft"] is None)
        published = first["command"]["requirements_version_ref"]
        replay, status = await service.publish(
            conn, family_id=family, actor_id=teacher, payload=payload
        )
        require(status == 200 and replay["command"]["replayed"] is True)
        require(replay["command"]["requirements_version_ref"] == published)
        old = await service.learner_read(conn, subject_id=student, family_id=family)
        require(old["requirements_version_ref"] == ids["requirement_version"])
        require(old["practice_definition"]["required_duration_minutes"] == 30)
        await refused(
            lambda: service.learner_read(
                conn,
                subject_id=student,
                family_id=family,
                round_ref=ids["round"],
                requirements_version_ref=published,
            ),
            "requirements_version_mismatch",
        )
        original, _ = await service.save_draft(
            conn, family_id=family, actor_id=teacher, payload=saved["payload"]
        )
        require(original["command"]["draft_revision"] == saved["revision"])

    if saved:
        await case("publication_replay_never_repins_learner", publish_and_pin)

    async def concurrent_draft_cas():
        require(connect is not None)
        start = asyncio.Event()

        async def writer(payload):
            async with await connect() as second:
                await second.execute("set statement_timeout='5s'")
                await start.wait()
                try:
                    async with second.transaction():
                        result, _ = await service.save_draft(
                            second, family_id=family, actor_id=teacher, payload=payload
                        )
                    return ("saved", result["command"]["draft_revision"])
                except service.DiplomaRequirementsError as exc:
                    return (exc.code, None)

        tasks = [
            asyncio.create_task(writer(body(method=label)))
            for label in ("Concurrent A", "Concurrent B")
        ]
        start.set()
        outcomes = await asyncio.gather(*tasks)
        require(
            sorted(row[0] for row in outcomes)
            == ["requirements_draft_changed", "saved"]
        )
        row = await repo.draft(conn, family)
        require(
            str(row["id"]) == next(ref for code, ref in outcomes if code == "saved")
        )

    await case(
        "two_connections_same_revision_exactly_one_draft_wins", concurrent_draft_cas
    )

    async def policy_admission():
        current = await repo.draft(conn, family)
        data = body(expected=str(current["id"])).model_dump(mode="json")
        data["requirements"][2]["qualification_policy"] = {
            "kind": "legacy_recipient_count_v1",
            "minimum_unique_recipients": 1,
        }
        await refused(
            lambda: service.save_draft(
                conn,
                family_id=family,
                actor_id=teacher,
                payload=DraftPut.model_validate(data),
            ),
            "requirements_qualification_policy_invalid",
        )

    await case("new_write_rejects_legacy_threshold", policy_admission)

    async def import_definitions():
        definitions = registry.load_adopted_definitions()
        now = datetime.now(timezone.utc)
        policies = {
            r["definition_ref"]: (
                "DPP-A12-RETENTION-2026-10-29-v1"
                if r["definition_ref"] in registry.CURRENT_HI_REFS
                else "synthetic:m01:template-policy"
            )
            for r in definitions
        }
        for policy in sorted(set(policies.values())):
            await repo.execute(
                conn,
                """insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
                values(%s,'A12','synthetic:test-fixture',%s,%s,%s) on conflict(policy_ref) do nothing""",
                (policy, "c" * 64, now, ids["admin"]),
            )
        for family_id in sorted({r["family_id"] for r in definitions}):
            await repo.execute(
                conn,
                "insert into app.course_families(id,name,teacher_id) values(%s,'Synthetic adopted family',%s) on conflict(id) do nothing",
                (family_id, teacher),
            )
        first = await registry.register_adopted_definitions(conn, policy_refs=policies)
        second = await registry.register_adopted_definitions(conn, policy_refs=policies)
        require(
            len(first) == 6 and {r["id"] for r in first} == {r["id"] for r in second}
        )
        require(len({r["definition_ref"] for r in first}) == 6)
        require(sum(registry.selectable(r) for r in first) == 4)

    await case("six_exact_approved_definitions_idempotent_import", import_definitions)

    async def subtest_versions():
        test, first, second, attempt = uuid4(), uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        await repo.execute(
            conn,
            "update app.courses set visibility='public',content_ready=true,required_enrollment_source='purchase' where id=%s",
            (d["course"],),
        )
        await repo.execute(
            conn,
            """insert into app.assessments(id,course_family_id,scope,course_id,title,served_question_count,author_user_id)
            values(%s,%s,'course',%s,'Synthetic Subtest',5,%s)""",
            (test, family, ids["course"], teacher),
        )
        for number, version in ((1, first), (2, second)):
            await repo.execute(
                conn,
                """insert into app.assessment_versions(id,assessment_id,version,published_at,published_by,question_bank_hash,lesson_ids,operator_approved_by,operator_approved_at)
                values(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    version,
                    test,
                    number,
                    now,
                    teacher,
                    "a" * 64,
                    [d["lesson"]],
                    d["admin"],
                    now,
                ),
            )
        await repo.execute(
            conn,
            """insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,submitted_at,correct_count,passed)
            values(%s,%s,%s,%s,5,%s,5,true)""",
            (attempt, student, first, [uuid4() for _ in range(5)], now),
        )
        required = await repo.required_subtests(conn, student, family)
        require(len(required) == 1 and required[0]["passed_attempt_id"] == attempt)
        require(required[0]["passed_version_id"] == first)
        await repo.execute(
            conn,
            "update app.courses set visibility='private' where id=%s",
            (d["course"],),
        )
        require(await repo.required_subtests(conn, student, family) == [])
        await repo.execute(
            conn,
            "update app.courses set visibility='public',required_enrollment_source='intro' where id=%s",
            (d["course"],),
        )
        require(await repo.required_subtests(conn, student, family) == [])
        await repo.execute(
            conn,
            "update app.courses set required_enrollment_source='purchase' where id=%s",
            (d["course"],),
        )
        unpublished = uuid4()
        await repo.execute(
            conn,
            """insert into app.assessments(id,course_family_id,scope,course_id,lesson_id,title,served_question_count,author_user_id)
            values(%s,%s,'lesson',%s,%s,'Synthetic Unpublished',5,%s)""",
            (unpublished, family, d["course"], d["lesson"], teacher),
        )
        require(len(await repo.required_subtests(conn, student, family)) == 1)
        await repo.execute(
            conn,
            "insert into app.assessment_version_retirements(version_id,retired_lesson_id) values(%s,%s)",
            (second, d["lesson"]),
        )
        require(await repo.required_subtests(conn, student, family) == [])
        await repo.execute(
            conn, "update app.assessments set status='retired' where id=%s", (test,)
        )
        require(await repo.required_subtests(conn, student, family) == [])

    await case(
        "old_pass_public_purchase_placement_and_missing_retired_filters",
        subtest_versions,
    )
    return results
