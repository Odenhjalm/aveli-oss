"""Issue mail-fixture diplomas through the actual pinned exam and M03/M04 chain."""

from uuid import uuid4

from app import db
from app.repositories import credentials, diploma_requirements as requirements
from app.services import assessment_attempt_service as attempts
from tests.dpp_m05 import fixtures as practice


async def prepare_teacher_practice(graph: dict, attempt_id: str, *, past_hours: int = 1) -> dict:
    """Commit the real teacher response R; leave its qualification Q ready."""
    async with db.pool.connection() as conn:
        result = await attempts.read_result(
            user_id=graph["learner"], attempt_id=attempt_id, conn=conn
        )
        assert result["passed"] is True and result["credential"] is None
        assert result["diploma_progress"]["state"] == "pending_practice"
        assert await credentials.get_credential_by_attempt(attempt_id=attempt_id, conn=conn) is None
        assert await requirements.one(
            conn,
            "select id from app.notifications where user_id=%s and type='credential_issued'",
            (graph["learner"],),
        ) is None
        round_row = await requirements.round_for_attempt(
            conn, subject_id=graph["learner"], family_id=graph["family"], attempt_id=attempt_id
        )
        assert round_row is not None
        chain = await requirements.round_chain(conn, str(round_row["id"]))
        assert str(chain["pin"]["passed_attempt_id"]) == attempt_id
        assert str(chain["pass_binding"]["attempt_id"]) == attempt_id
        assert str(chain["version"]["family_id"]) == graph["family"]
        assert chain["version"]["policy_kind"] == "three_diploma_peers_or_one_teacher"
        assert chain["version"]["required_duration_minutes"] == 30
        assert chain["credential"] is None
        # Reads must not turn the following real service transactions into savepoints.
        await conn.commit()

        data = {
            "provider": graph["learner"], "learner": graph["learner"],
            "teacher": graph["teacher"], "family": graph["family"],
            "attempt": attempt_id, "round": round_row["id"], "pin": chain["pin"]["id"],
        }
        data["admin"] = await practice.subject(conn, data, role="admin")
        async with conn.transaction():
            for subject_id in (graph["learner"], graph["teacher"]):
                await conn.execute(
                    "insert into app.memberships(user_id,status,source) values(%s,'active','free') "
                    "on conflict(user_id) do nothing", (subject_id,),
                )
            await conn.execute(
                "insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,"
                "approved_at,actor_subject_id) values(%s,'contact','synthetic:credential-email',%s,"
                "clock_timestamp(),%s)",
                ("synthetic:credential-email:" + str(uuid4()), "c" * 64, data["admin"]),
            )

        booking_ref = await practice.booking(conn, data, graph["teacher"], first_booking_past_hours=past_hours)
        await conn.commit()
        service = practice.svc(conn)  # The real issue_on_last_qualification is bound by default.
        response = await practice.confirm(
            conn, service, graph["teacher"], booking_ref, qualify=False
        )
        assert response.get("receipt_ref")
        assert await practice.issuance(conn, data["round"]) is None
        await conn.commit()
    return {"receipt_ref": response["receipt_ref"], "round_ref": str(data["round"])}


async def complete_teacher_practice(graph: dict, attempt_id: str, *, past_hours: int = 1) -> dict:
    """Complete the existing synthetic one-teacher requirement, without repinning."""
    prepared = await prepare_teacher_practice(graph, attempt_id, past_hours=past_hours)
    async with db.pool.connection() as conn:
        service = practice.svc(conn)
        await practice.tx(conn, lambda: service.process_receipt(prepared["receipt_ref"]))

        assert (await practice.receipt(conn, service, graph["teacher"], prepared["receipt_ref"]))["state"] == "counted"
        issued = await practice.issuance(conn, prepared["round_ref"])
        assert issued is not None
        assert str(issued["assessment_attempt_id"]) == attempt_id
        chain = await requirements.round_chain(conn, prepared["round_ref"])
        assert str(issued["pass_binding_id"]) == str(chain["pass_binding"]["id"])
        assert [(row["branch"], str(row["recipient_subject_id"])) for row in await practice.branch_rows(conn, issued["id"])] == [
            ("teacher", graph["teacher"])
        ]
        await conn.commit()
    return prepared | {"credential_id": str(issued["id"])}
