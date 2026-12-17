"""C3 material services against real DB/Media workers and isolated local PDF bytes."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import tempfile
import traceback

from pypdf import PdfWriter

from app.repositories import diploma_requirements as repo, media_assets
from app.schemas.diploma_requirements import (
    PdfUploadCreate,
    PdfRevisionRegister,
    DraftPut,
    Publish,
)
from app.services import (
    diploma_requirement_materials as material,
    diploma_requirements as requirements,
)
from app.services import media_upload_spool, media_transcode_worker as worker
from tests.dpp_m01_m03.booking_cases import seed_pending


def require(value):
    if not value:
        raise AssertionError("Material invariant failed")


async def run(conn, connect=None):
    results = []

    async def case(name, fn):
        try:
            await fn()
            results.append(
                {
                    "id": "m01.material." + name,
                    "status": "PASS",
                    "detail": "Real material/Media service and isolated PDF bytes verified",
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": "m01.material." + name,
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
        except material.MaterialError as exc:
            require(exc.code == code)
            return
        raise AssertionError("Material operation unexpectedly accepted")

    d = await seed_pending(conn)
    family, actor = str(d["family"]), str(d["teacher"])
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    target = BytesIO()
    writer.write(target)
    content = target.getvalue()
    state = {}
    old_root, old_mode, old_spool = (
        worker.settings.media_root,
        worker.settings.mcp_mode,
        media_upload_spool._SPOOL_ROOT,
    )
    old_pool = media_assets.pool
    old_event = (
        media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely
    )

    class Lease:
        async def __aenter__(self):
            return conn

        async def __aexit__(self, *args):
            return False

    async def no_event(**kwargs):
        pass

    with tempfile.TemporaryDirectory(prefix="aveli-m01-material-") as directory:
        try:
            worker.settings.media_root = directory
            worker.settings.mcp_mode = "local"
            media_upload_spool._SPOOL_ROOT = Path(directory) / "spool"
            media_assets.pool = SimpleNamespace(connection=Lease)
            media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely = no_event

            async def upload_flow():
                payload = PdfUploadCreate(
                    command_id=uuid4(),
                    media_type="document",
                    filename="synthetic.pdf",
                    mime_type="application/pdf",
                    size_bytes=len(content),
                )
                async with conn.transaction():
                    created, status = await material.initialize_upload(
                        conn, family_id=family, actor_id=actor, payload=payload
                    )
                    require(
                        status == 201 and created["asset_state"] == "pending_upload"
                    )
                    media_id = created["media_asset_id"]
                    replay, status = await material.initialize_upload(
                        conn, family_id=family, actor_id=actor, payload=payload
                    )
                    require(
                        status == 200
                        and replay["media_asset_id"] == media_id
                        and replay["command"]["replayed"]
                    )
                    conflict = payload.model_copy(update={"filename": "changed.pdf"})
                    await refused(
                        lambda: material.initialize_upload(
                            conn, family_id=family, actor_id=actor, payload=conflict
                        ),
                        "command_conflict",
                    )
                    await material.receive_bytes(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        media_asset_id=media_id,
                        content=content,
                    )
                    await material.receive_bytes(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        media_asset_id=media_id,
                        content=content,
                    )
                    complete = await material.complete_upload(
                        conn, family_id=family, actor_id=actor, media_asset_id=media_id
                    )
                    require(complete["asset_state"] == "uploaded")
                    register = PdfRevisionRegister(
                        command_id=uuid4(),
                        media_asset_id=media_id,
                        label="Synthetic original PDF",
                    )
                    await refused(
                        lambda: material.register_pdf(
                            conn, family_id=family, actor_id=actor, payload=register
                        ),
                        "material_not_ready",
                    )
                    state.update(media_id=media_id, register=register)

            await case("init_replay_bytes_completion_is_not_ready", upload_flow)
            if not state:
                return results

            async def actual_worker_and_registration():
                async with conn.transaction():
                    await media_assets._call_canonical_worker_transition(
                        state["media_id"], target_state="processing", conn=conn
                    )
                asset = await media_assets.get_media_asset(state["media_id"], conn=conn)

                async def consume():
                    pass

                await worker._transcode_asset(asset, consume)
                async with conn.transaction():
                    status = await material.upload_status(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        media_asset_id=state["media_id"],
                    )
                    require(
                        status["asset_state"] == "ready" and status["transport"] is None
                    )
                    complete = await material.complete_upload(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        media_asset_id=state["media_id"],
                    )
                    require(
                        complete["asset_state"] == "uploaded"
                        and complete["replayed"] is True
                    )
                    registered, http = await material.register_pdf(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        payload=state["register"],
                    )
                    require(
                        http == 201
                        and registered["pdf_template"]["ref"] == state["media_id"]
                    )
                    replay, http = await material.register_pdf(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        payload=state["register"],
                    )
                    require(http == 200 and replay["command"]["replayed"] is True)
                    changed = state["register"].model_copy(
                        update={"command_id": uuid4(), "label": "Changed frozen label"}
                    )
                    await refused(
                        lambda: material.register_pdf(
                            conn, family_id=family, actor_id=actor, payload=changed
                        ),
                        "revision_conflict",
                    )
                    read = await material.material_read(
                        conn,
                        actor_id=actor,
                        family_id=family,
                        material_ref=state["media_id"],
                        studio=True,
                    )
                    require(read["media"]["resolved_url"].startswith("/studio/"))
                    require(
                        await material.material_bytes(
                            conn,
                            actor_id=actor,
                            family_id=family,
                            material_ref=state["media_id"],
                            studio=True,
                        )
                        == content
                    )
                    await refused(
                        lambda: material.material_bytes(
                            conn,
                            actor_id=str(d["other"]),
                            family_id=family,
                            material_ref=state["media_id"],
                            studio=True,
                        ),
                        "material_not_found",
                    )

            await case(
                "actual_worker_ready_immutable_registration_and_authorized_bytes",
                actual_worker_and_registration,
            )

            async def original_pin_cannot_gain_new_material():
                async with conn.transaction():
                    payload = DraftPut.model_validate(
                        {
                            "command_id": str(uuid4()),
                            "expected_draft_revision": None,
                            "requirements": [
                                {"requirement_type": "subtests"},
                                {"requirement_type": "final_exam"},
                                {
                                    "requirement_type": "practice",
                                    "qualification_policy": {
                                        "kind": "qualified_recipients_or_teacher_v1"
                                    },
                                    "required_duration_minutes": 30,
                                    "method_text": "Synthetic PDF method",
                                    "pdf_template_refs": [state["media_id"]],
                                    "reflection_template_ref": "synthetic:"
                                    + str(d["template"]),
                                },
                            ],
                        }
                    )
                    draft, _ = await requirements.save_draft(
                        conn, family_id=family, actor_id=actor, payload=payload
                    )
                    published, _ = await requirements.publish(
                        conn,
                        family_id=family,
                        actor_id=actor,
                        payload=Publish(
                            command_id=uuid4(),
                            expected_draft_revision=draft["command"]["draft_revision"],
                        ),
                    )
                    state["version"] = published["command"]["requirements_version_ref"]
                    await refused(
                        lambda: material.material_read(
                            conn,
                            actor_id=str(d["provider"]),
                            family_id=family,
                            material_ref=state["media_id"],
                            round_ref=str(d["round"]),
                            version_ref=str(d["requirement_version"]),
                        ),
                        "material_not_found",
                    )
                    await refused(
                        lambda: material.material_read(
                            conn,
                            actor_id=str(d["provider"]),
                            family_id=family,
                            material_ref=state["media_id"],
                            preview=True,
                            version_ref=state["version"],
                        ),
                        "material_access_denied",
                    )

            await case(
                "publication_does_not_expand_old_pin_or_preview_access",
                original_pin_cannot_gain_new_material,
            )

            async def exact_new_pin_reads_original_bytes():
                # A synthetic second learner with an authentic source chain binds
                # the just-published version. No source pin is edited by this fixture.
                aid, cmd, rid, pid, binding = (
                    uuid4(),
                    uuid4(),
                    uuid4(),
                    uuid4(),
                    uuid4(),
                )
                async with conn.transaction():
                    await repo.execute(
                        conn,
                        """insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at)
                        select %s,%s,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at from app.assessment_attempts where id=%s""",
                        (aid, d["other"], d["attempt"]),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.assessment_conduct_acceptances(attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind)
                        select %s,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind from app.assessment_conduct_acceptances where attempt_id=%s""",
                        (aid, d["attempt"]),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.assessment_diploma_attempt_states(attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref)
                        values(%s,%s,%s,false,'new','synthetic:material')""",
                        (aid, d["other"], family),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.assessment_attempt_commands(user_id,command_id,action,request_hash,attempt_id,resolution,original_http_status)
                        values(%s,%s,'start',%s,%s,'started',201)""",
                        (d["other"], cmd, "a" * 64, aid),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.dpp_qualification_rounds(id,subject_id,family_id,ordinal,opening_kind,first_attempt_id,asmt_start_command_id)
                        values(%s,%s,%s,1,'new_start',%s,%s)""",
                        (rid, d["other"], family, aid, cmd),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.dpp_subtest_admissions(round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,registration_ref,source_start_command_id)
                        select %s,'captured_start_set',id,id,started_at,'synthetic:material',%s from app.assessment_attempts where id=%s""",
                        (rid, cmd, aid),
                    )
                    await repo.execute(
                        conn,
                        "insert into app.dpp_requirement_pins(id,round_id,subject_id,family_id,version_id,passed_attempt_id) values(%s,%s,%s,%s,%s,%s)",
                        (pid, rid, d["other"], family, state["version"], aid),
                    )
                    await repo.execute(
                        conn,
                        """insert into app.dpp_pass_bindings(id,pin_id,attempt_id,conduct_attempt_id,assessment_version_id,passed_at,enrollment_source_provenance,definition_family_id,definition_active_at_pass,title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,operator_approved_at)
                        select %s,%s,%s,%s,assessment_version_id,passed_at,enrollment_source_provenance,definition_family_id,definition_active_at_pass,title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,operator_approved_at from app.dpp_pass_bindings where id=%s""",
                        (binding, pid, aid, aid, d["pass_binding"]),
                    )
                    read = await material.material_read(
                        conn,
                        actor_id=str(d["other"]),
                        family_id=family,
                        material_ref=state["media_id"],
                        round_ref=str(rid),
                        version_ref=state["version"],
                    )
                    require(
                        "requirements_version_ref=" in read["media"]["resolved_url"]
                    )
                    require(
                        await material.material_bytes(
                            conn,
                            actor_id=str(d["other"]),
                            family_id=family,
                            material_ref=state["media_id"],
                            round_ref=str(rid),
                            version_ref=state["version"],
                        )
                        == content
                    )
                    await refused(
                        lambda: material.material_bytes(
                            conn,
                            actor_id=str(d["provider"]),
                            family_id=family,
                            material_ref=state["media_id"],
                            round_ref=str(rid),
                            version_ref=state["version"],
                        ),
                        "material_not_found",
                    )

            if state.get("version"):
                await case(
                    "exact_owned_pin_authorizes_original_pdf_without_purchase",
                    exact_new_pin_reads_original_bytes,
                )
        finally:
            (
                worker.settings.media_root,
                worker.settings.mcp_mode,
                media_upload_spool._SPOOL_ROOT,
            ) = old_root, old_mode, old_spool
            media_assets.pool = old_pool
            media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely = old_event
    return results
