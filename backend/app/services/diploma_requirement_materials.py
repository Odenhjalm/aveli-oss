
from __future__ import annotations

import hashlib
from typing import Any
from urllib.parse import quote

from ..repositories import diploma_requirements as repo
from ..repositories import media_assets
from ..schemas.diploma_requirements import PdfRevisionRegister, PdfUploadCreate
from ..utils import media_paths
from . import diploma_requirements as requirements
from . import practice_material_media as media_port
from . import text_catalog_service as catalog
from .practice_reflection_registry import project_template

BUNDLE = "practice.material.v1"


def text(key: str) -> str:
    return str(catalog.get_bundle(BUNDLE, "sv-SE")["texts"][f"practice.material.{key}"])


class MaterialError(RuntimeError):
    def __init__(self, code: str, status_code: int = 409):
        self.code, self.status_code = code, status_code
        super().__init__(code)

    def detail(self) -> dict:
        key = {
            "material_not_found": "not_found",
            "material_access_denied": "access",
            "material_request_invalid": "invalid",
            "material_upload_too_large": "too_large",
            "upload_expired": "expired",
            "command_conflict": "command_conflict",
            "revision_conflict": "revision_conflict",
            "material_not_ready": "not_ready",
            "upload_state_conflict": "upload_state",
            "material_unavailable": "unavailable",
            "preview_changed": "preview_changed",
        }[self.code]
        return {"code": self.code, "facts": {}, "message": text(f"refused.{key}")}


async def owner(conn: Any, *, family_id: str, actor_id: str) -> None:
    try:
        await requirements.require_family_owner(conn, family_id, actor_id)
    except requirements.DiplomaRequirementsError as exc:
        raise MaterialError("material_not_found", 404) from exc


def action(kind: str, method: str, href: str, label: str) -> dict:
    return {
        "kind": kind,
        "target": {"method": method, "href": href},
        "presentation": {"label": text(label)},
    }


async def catalog_read(conn: Any, *, family_id: str, actor_id: str) -> dict:
    await owner(conn, family_id=family_id, actor_id=actor_id)
    return {
        "course_family_id": family_id,
        "material_reference_catalog": await requirements.material_reference_catalog(
            conn, family_id
        ),
        "presentation": {"title": text("catalog.title"), "body": text("catalog.body")},
        "field_presentation": {
            "filename": {"label": text("filename.label")},
            "label": {"label": text("label.label")},
        },
    }


async def _upload(
    conn: Any, *, family_id: str, actor_id: str, media_asset_id: str
) -> tuple[dict, dict]:
    await owner(conn, family_id=family_id, actor_id=actor_id)
    if repo.uuid_ref(media_asset_id) is None:
        raise MaterialError("material_not_found", 404)
    command = await repo.one(
        conn,
        """select * from app.dpp_material_commands where family_id=%s
        and actor_subject_id=%s and media_asset_id=%s and operation='init'""",
        (family_id, actor_id, media_asset_id),
    )
    if not command:
        raise MaterialError("material_not_found", 404)
    asset = await media_assets.get_media_asset(media_asset_id, conn=conn)
    session = await repo.one(
        conn,
        "select *,clock_timestamp()>=expires_at as expired from app.media_upload_sessions where id=%s and media_asset_id=%s and owner_user_id=%s",
        (command["upload_session_ref"], media_asset_id, actor_id),
    )
    if not asset or not session or asset["purpose"] != "practice_material":
        raise MaterialError("material_unavailable", 503)
    return asset, session


def upload_projection(family_id: str, asset: dict, session: dict) -> dict:
    media_id = str(asset["id"])
    base = (
        f"/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_id}"
    )
    state = str(asset["state"])
    if state not in {"pending_upload", "uploaded", "processing", "ready", "failed"}:
        raise MaterialError("material_unavailable", 503)
    transport = None
    actions = [action("read_upload_status", "GET", base, "status.action")]
    if (
        state == "pending_upload"
        and not session["expired"]
        and session["state"] == "open"
    ):
        transport = {
            "protocol": "aveli_backend_put",
            "upload_endpoint": base + "/bytes",
            "upload_method": "PUT",
            "upload_headers": {"Content-Type": "application/pdf"},
            "expires_at": session["expires_at"],
            "completion_endpoint": base + "/complete",
        }
        actions = [
            action("upload_bytes", "PUT", base + "/bytes", "upload.action"),
            action("complete_upload", "POST", base + "/complete", "complete.action"),
            *actions,
        ]
    if state == "ready":
        actions.append(
            action(
                "register_ready_pdf",
                "POST",
                f"/studio/course-families/{family_id}/practice-materials/pdf-revisions",
                "save.action",
            )
        )
    if state == "failed":
        actions = [
            action(
                "open_material_catalog",
                "GET",
                f"/studio/course-families/{family_id}/practice-materials",
                "catalog.action",
            )
        ]
    return {
        "course_family_id": family_id,
        "media_asset_id": media_id,
        "asset_state": state,
        "upload_session_id": str(session["id"]),
        "transport": transport,
        "actions": actions,
        "presentation": {
            "title": text("catalog.title"),
            "body": text(
                "upload.pending" if state == "pending_upload" else f"upload.{state}"
            ),
        },
    }


async def upload_status(
    conn: Any, *, family_id: str, actor_id: str, media_asset_id: str
) -> dict:
    asset, session = await _upload(
        conn, family_id=family_id, actor_id=actor_id, media_asset_id=media_asset_id
    )
    return upload_projection(family_id, asset, session)


async def initialize_upload(
    conn: Any, *, family_id: str, actor_id: str, payload: PdfUploadCreate
) -> tuple[dict, int]:
    await owner(conn, family_id=family_id, actor_id=actor_id)
    await repo.lock(conn, [actor_id], [family_id])
    if payload.size_bytes > media_port.PRACTICE_PDF_MAX_BYTES:
        raise MaterialError("material_upload_too_large", 413)
    existing = await repo.command(conn, actor_id, str(payload.command_id))
    if existing:
        if (
            existing["domain"] != "material"
            or existing["operation"] != "init"
            or str(existing["family_id"]) != family_id
        ):
            raise MaterialError("command_conflict")
        asset, session = await _upload(
            conn,
            family_id=family_id,
            actor_id=actor_id,
            media_asset_id=str(existing["result_ref"]),
        )
        normalized_filename = media_paths.normalize_media_filename(
            payload.filename, fallback=None
        )
        if (
            asset["original_filename"] != normalized_filename
            or session["total_bytes"] != payload.size_bytes
            or session["content_type"] != payload.mime_type
        ):
            raise MaterialError("command_conflict")
        if session["expired"] and asset["state"] == "pending_upload":
            raise MaterialError("upload_expired")
        result = upload_projection(family_id, asset, session)
        result["command"] = {
            "id": str(payload.command_id),
            "action": "initialize_pdf_upload",
            "replayed": True,
        }
        return result, 200
    # Media owns size admission, source path, upload session and every state change.
    try:
        asset, session = await media_port.create_practice_material_upload(
            conn=conn,
            owner_user_id=actor_id,
            filename=payload.filename,
            total_bytes=payload.size_bytes,
        )
    except ValueError as exc:
        raise MaterialError("material_request_invalid", 422) from exc
    await repo.record_command(
        conn,
        actor_id=actor_id,
        command_id=str(payload.command_id),
        domain="material",
        operation="init",
        family_id=family_id,
        revision_ref=str(session["id"]),
        outcome="initialized",
        result_ref=str(asset["id"]),
    )
    await repo.execute(
        conn,
        """insert into app.dpp_material_commands(actor_subject_id,command_id,family_id,media_asset_id,upload_session_ref,operation)
        values(%s,%s,%s,%s,%s,'init')""",
        (actor_id, payload.command_id, family_id, asset["id"], session["id"]),
    )
    result = upload_projection(family_id, asset, {**session, "expired": False})
    result["command"] = {
        "id": str(payload.command_id),
        "action": "initialize_pdf_upload",
        "replayed": False,
    }
    return result, 201


async def receive_bytes(
    conn: Any, *, family_id: str, actor_id: str, media_asset_id: str, content: bytes
) -> dict:
    await repo.lock(conn, [actor_id], [family_id])
    asset, session = await _upload(
        conn, family_id=family_id, actor_id=actor_id, media_asset_id=media_asset_id
    )
    if session["expired"]:
        raise MaterialError("upload_expired")
    if len(content) != session["total_bytes"]:
        raise MaterialError("material_request_invalid", 422)
    try:
        await media_port.receive_practice_material_bytes(
            conn=conn, media_asset=asset, session=session, content=content
        )
    except ValueError as exc:
        raise MaterialError("upload_state_conflict") from exc
    return {
        "media_asset_id": media_asset_id,
        "uploaded": True,
        "presentation": {
            "title": text("catalog.title"),
            "body": text("catalog.body"),
            "status": text("upload.received"),
        },
    }


async def complete_upload(
    conn: Any, *, family_id: str, actor_id: str, media_asset_id: str
) -> dict:
    await repo.lock(conn, [actor_id], [family_id])
    asset, session = await _upload(
        conn, family_id=family_id, actor_id=actor_id, media_asset_id=media_asset_id
    )
    if session["state"] == "finalized":
        replayed = True
    else:
        if session["expired"]:
            raise MaterialError("upload_expired")
        try:
            await media_port.complete_practice_material_upload(
                conn=conn, media_asset=asset, session=session
            )
        except ValueError as exc:
            raise MaterialError("upload_state_conflict") from exc
        replayed = False
    return {
        "media_asset_id": media_asset_id,
        "asset_state": "uploaded",
        "replayed": replayed,
        "presentation": {
            "title": text("catalog.title"),
            "body": text("catalog.body"),
            "status": text("upload.uploaded"),
        },
    }


async def register_pdf(
    conn: Any, *, family_id: str, actor_id: str, payload: PdfRevisionRegister
) -> tuple[dict, int]:
    await owner(conn, family_id=family_id, actor_id=actor_id)
    await repo.lock(conn, [actor_id], [family_id])
    if len(payload.label) > 200:
        raise MaterialError("material_request_invalid", 422)
    command = await repo.command(conn, actor_id, str(payload.command_id))
    if command and (
        command["domain"] != "material"
        or command["operation"] != "register"
        or str(command["family_id"]) != family_id
        or str(command["result_ref"]) != str(payload.media_asset_id)
    ):
        raise MaterialError("command_conflict")
    existing = await repo.one(
        conn,
        "select * from app.dpp_material_registrations where family_id=%s and media_asset_id=%s",
        (family_id, payload.media_asset_id),
    )
    if existing and existing["label"] != payload.label:
        raise MaterialError("command_conflict" if command else "revision_conflict")
    if command and not existing:
        raise MaterialError("material_unavailable", 503)
    if not existing:
        asset = await media_assets.get_media_asset(
            str(payload.media_asset_id), conn=conn
        )
        if not asset:
            raise MaterialError("material_not_found", 404)
        source = None
        if asset["purpose"] == "practice_material":
            source = await repo.one(
                conn,
                "select media_asset_id from app.dpp_material_commands where media_asset_id=%s and family_id=%s and actor_subject_id=%s and operation='init'",
                (payload.media_asset_id, family_id, actor_id),
            )
        elif asset["purpose"] == "lesson_media":
            source = await repo.one(
                conn,
                """select lm.id as lesson_media_id from app.lesson_media lm join app.lessons l on l.id=lm.lesson_id
                join app.courses c on c.id=l.course_id where lm.media_asset_id=%s and c.course_group_id=%s
                order by lm.id limit 1""",
                (payload.media_asset_id, family_id),
            )
        if not source:
            raise MaterialError("material_not_found", 404)
        if (
            asset["state"] != "ready"
            or asset["media_type"] != "document"
            or asset.get("playback_format") != "pdf"
        ):
            raise MaterialError("material_not_ready")
        # Read actual PDF bytes through Media and compare the actual content identity.
        try:
            digest = await media_port.verify_practice_material_pdf(
                conn=conn, media_asset=asset
            )
        except ValueError as exc:
            raise MaterialError("material_unavailable", 503) from exc
        await repo.execute(
            conn,
            """insert into app.dpp_material_registrations(family_id,media_asset_id,label,content_sha256,mime_type,source_kind,source_lesson_media_id,registered_by_subject_id)
            values(%s,%s,%s,%s,'application/pdf',%s,%s,%s)""",
            (
                family_id,
                payload.media_asset_id,
                payload.label,
                digest,
                asset["purpose"],
                source.get("lesson_media_id"),
                actor_id,
            ),
        )
    if not command:
        await repo.record_command(
            conn,
            actor_id=actor_id,
            command_id=str(payload.command_id),
            domain="material",
            operation="register",
            family_id=family_id,
            revision_ref=str(payload.media_asset_id),
            outcome="existing" if existing else "registered",
            result_ref=str(payload.media_asset_id),
        )
        await repo.execute(
            conn,
            "insert into app.dpp_material_commands(actor_subject_id,command_id,family_id,media_asset_id,operation) values(%s,%s,%s,%s,'register')",
            (actor_id, payload.command_id, family_id, payload.media_asset_id),
        )
    resolution = (
        command["outcome_code"] if command else "existing" if existing else "registered"
    )
    return {
        "course_family_id": family_id,
        "pdf_template": {
            "ref": str(payload.media_asset_id),
            "presentation": {"label": payload.label},
        },
        "command": {
            "id": str(payload.command_id),
            "action": "register_pdf_template",
            "resolution": resolution,
            "replayed": bool(command),
        },
        "presentation": {
            "title": text("catalog.title"),
            "body": text("catalog.body"),
            "status": text("registered"),
        },
    }, 200 if command or existing else 201


async def authorize_material(
    conn: Any,
    *,
    actor_id: str,
    family_id: str,
    material_ref: str,
    studio: bool = False,
    round_ref: str | None = None,
    version_ref: str | None = None,
    preview: bool = False,
) -> tuple[dict, str]:
    if studio:
        await owner(conn, family_id=family_id, actor_id=actor_id)
        version = None
        base = f"/studio/course-families/{family_id}/practice-materials/{quote(material_ref,safe='')}"
    elif preview:
        try:
            await requirements.require_family_access(conn, actor_id, family_id)
        except requirements.DiplomaRequirementsError as exc:
            raise MaterialError(
                "material_not_found"
                if exc.status_code == 404
                else "material_access_denied",
                exc.status_code,
            ) from exc
        version = await repo.published(conn, family_id)
        if not version or str(version["id"]) != version_ref:
            raise MaterialError("preview_changed")
        base = f"/course-families/{family_id}/diploma-requirements/practice-materials/{quote(material_ref,safe='')}"
    else:
        if not round_ref or not version_ref:
            raise MaterialError("material_not_found", 404)
        try:
            exact = await requirements.resolve_round(
                conn,
                subject_id=actor_id,
                family_id=family_id,
                round_ref=round_ref,
                requirements_version_ref=version_ref,
            )
        except requirements.DiplomaRequirementsError as exc:
            if exc.status_code == 404:
                raise MaterialError("material_not_found", 404) from exc
            raise
        version = exact["version"]
        base = f"/course-families/{family_id}/qualification-rounds/{quote(str(round_ref),safe='')}/practice-materials/{quote(material_ref,safe='')}"
    template = await repo.template(conn, family_id=family_id, ref=material_ref)
    pdf = (
        await repo.one(
            conn,
            "select * from app.dpp_material_registrations where family_id=%s and media_asset_id=%s",
            (family_id, repo.uuid_ref(material_ref)),
        )
        if repo.uuid_ref(material_ref)
        else None
    )
    if bool(template) == bool(pdf):
        raise MaterialError("material_not_found", 404)
    if version:
        if template and template["id"] != version["reflection_template_id"]:
            raise MaterialError("material_not_found", 404)
        if pdf and not await repo.one(
            conn,
            "select media_asset_id from app.dpp_requirement_materials where version_id=%s and family_id=%s and media_asset_id=%s",
            (version["id"], family_id, pdf["media_asset_id"]),
        ):
            raise MaterialError("material_not_found", 404)
    suffix = ""
    if version:
        suffix = (
            "?"
            + (
                "requirements_version_preview_ref="
                if preview
                else "requirements_version_ref="
            )
            + quote(str(version["id"]), safe="")
        )
    return {"template": template, "pdf": pdf}, base + "/content" + suffix


async def material_read(conn: Any, **kwargs: Any) -> dict:
    admitted, content_url = await authorize_material(conn, **kwargs)
    template, pdf = admitted["template"], admitted["pdf"]
    result = {
        "course_family_id": kwargs["family_id"],
        "material_ref": kwargs["material_ref"],
        "presentation": {
            "title": (template or pdf)["label"],
            "body": text("template.body" if template else "pdf.body"),
        },
    }
    if template:
        result.update(
            kind="reflection_template",
            template=project_template(template),
            media=None,
            actions=[],
        )
    else:
        asset = await media_assets.get_media_asset(
            str(pdf["media_asset_id"]), conn=conn
        )
        if not asset or asset["state"] != "ready":
            raise MaterialError("material_unavailable", 503)
        result.update(
            kind="pdf_template",
            media={
                "media_id": str(pdf["media_asset_id"]),
                "state": "ready",
                "resolved_url": content_url,
            },
            actions=[action("open_pdf", "GET", content_url, "open.action")],
        )
    return result


async def material_bytes(conn: Any, **kwargs: Any) -> bytes:
    admitted, _ = await authorize_material(conn, **kwargs)
    pdf = admitted["pdf"]
    if pdf is None:
        raise MaterialError("material_not_found", 404)
    asset = await media_assets.get_media_asset(str(pdf["media_asset_id"]), conn=conn)
    if not asset or asset["state"] != "ready":
        raise MaterialError("material_unavailable", 503)
    try:
        content = await media_port.read_practice_material_pdf(
            conn=conn, media_asset=asset
        )
    except ValueError as exc:
        raise MaterialError("material_unavailable", 503) from exc
    if hashlib.sha256(content).hexdigest() != pdf["content_sha256"]:
        raise MaterialError("material_unavailable", 503)
    return content
