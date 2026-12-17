"""C2 and C3 material routes; all protected responses are private/no-store."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError

from ..db import pool
from ..permissions import AppEntryUser, TeacherEntryUser
from ..schemas.diploma_requirements import (
    DraftPut,
    Publish,
    PdfUploadCreate,
    PdfUploadComplete,
    PdfRevisionRegister,
)
from ..services import diploma_requirements as service
from ..services import diploma_requirement_materials as materials
from ..services import text_catalog_service
from ..services import practice_material_media as media_port


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def private(request):
            try:
                response = await original(request)
                response.headers["Cache-Control"] = "no-store"
                return response
            except RequestValidationError as exc:
                errors = [
                    {k: v for k, v in item.items() if k in {"loc", "type", "msg"}}
                    for item in exc.errors()
                ]
                return JSONResponse(
                    {"detail": jsonable_encoder(errors)},
                    status_code=422,
                    headers={"Cache-Control": "no-store"},
                )
            except HTTPException as exc:
                return JSONResponse(
                    {"detail": jsonable_encoder(exc.detail)},
                    status_code=exc.status_code,
                    headers={**(exc.headers or {}), "Cache-Control": "no-store"},
                )

        return private


router = APIRouter(tags=["diploma-requirements"], route_class=PrivateRoute)


def respond(payload: dict, bundle: str, status_code: int = 200) -> JSONResponse:
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(payload), [bundle], "sv-SE"
    )
    if payload.get("conduct_text_version"):
        body["text_bundles"].append(
            text_catalog_service.get_bundle("credential.conduct.v1", "sv-SE")
        )
    # Exact HI template binding selects its original bundle, never today's v2 by schema.
    binding = (payload.get("template") or {}).get("presentation_binding")
    if binding:
        exact = text_catalog_service.get_bundle(binding["bundle_id"], binding["locale"])
        if any(exact[key] != binding[key] for key in ("version", "hash")):
            raise materials.MaterialError("material_unavailable", 503)
        body["text_bundles"].append(exact)
    return JSONResponse(
        body, status_code=status_code, headers={"Cache-Control": "no-store"}
    )


async def run(operation, *, bundle: str, binary: bool = False):
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                result = await operation(conn)
                if binary:
                    response = Response(
                        result,
                        media_type="application/pdf",
                        headers={
                            "Cache-Control": "no-store",
                            "Content-Disposition": 'attachment; filename="praktikmall.pdf"',
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
                else:
                    payload, code = (
                        result if isinstance(result, tuple) else (result, 200)
                    )
                    response = respond(payload, bundle, code)
            return response
    except (service.DiplomaRequirementsError, materials.MaterialError) as exc:
        return JSONResponse(
            {"detail": exc.detail()},
            status_code=exc.status_code,
            headers={"Cache-Control": "no-store"},
        )
    except DatabaseError:
        # Never log a driver diagnostic: it can contain an entire private tuple.
        return JSONResponse(
            {"detail": "Service unavailable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )


def exact_query(request: Request, name: str, *, material: bool = False) -> str:
    values = request.query_params.getlist(name)
    if len(values) != 1 or not values[0].strip() or set(request.query_params) != {name}:
        if material:
            raise materials.MaterialError("material_not_found", 404)
        raise service.DiplomaRequirementsError("course_family_not_found", 404)
    return values[0]


@router.get("/studio/course-families/{family_id}/diploma-requirements")
async def studio_requirements(family_id: UUID, current: TeacherEntryUser):
    return await run(
        lambda conn: service.studio_read(
            conn, family_id=str(family_id), actor_id=str(current["id"])
        ),
        bundle=service.STUDIO,
    )


@router.put("/studio/course-families/{family_id}/diploma-requirements/draft")
async def save_requirements(
    family_id: UUID, payload: DraftPut, current: TeacherEntryUser
):
    return await run(
        lambda conn: service.save_draft(
            conn, family_id=str(family_id), actor_id=str(current["id"]), payload=payload
        ),
        bundle=service.STUDIO,
    )


@router.post("/studio/course-families/{family_id}/diploma-requirements/publish")
async def publish_requirements(
    family_id: UUID, payload: Publish, current: TeacherEntryUser
):
    return await run(
        lambda conn: service.publish(
            conn, family_id=str(family_id), actor_id=str(current["id"]), payload=payload
        ),
        bundle=service.STUDIO,
    )


@router.get("/course-families/{family_id}/diploma-requirements")
async def learner_requirements(family_id: str, current: AppEntryUser):
    return await run(
        lambda conn: service.learner_read(
            conn, subject_id=str(current["id"]), family_id=str(family_id)
        ),
        bundle=service.LEARNER,
    )


@router.get(
    "/course-families/{family_id}/qualification-rounds/{round_ref}/requirements"
)
async def exact_requirements(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await run(
        lambda conn: service.learner_read(
            conn,
            subject_id=str(current["id"]),
            family_id=str(family_id),
            round_ref=round_ref,
            requirements_version_ref=exact_query(request, "requirements_version_ref"),
        ),
        bundle=service.LEARNER,
    )


@router.get("/course-families/{family_id}/diploma-restart-context")
async def restart_context(family_id: str, request: Request, current: AppEntryUser):
    return await run(
        lambda conn: service.restart_context(
            conn,
            subject_id=str(current["id"]),
            family_id=str(family_id),
            revoked_credential_id=exact_query(request, "revoked_credential_id"),
        ),
        bundle=service.LEARNER,
    )


@router.get("/studio/course-families/{family_id}/practice-materials")
async def material_catalog(family_id: UUID, current: TeacherEntryUser):
    return await run(
        lambda conn: materials.catalog_read(
            conn, family_id=str(family_id), actor_id=str(current["id"])
        ),
        bundle=materials.BUNDLE,
    )


@router.post("/studio/course-families/{family_id}/practice-materials/pdf-uploads")
async def initialize_pdf(
    family_id: UUID, payload: PdfUploadCreate, current: TeacherEntryUser
):
    return await run(
        lambda conn: materials.initialize_upload(
            conn, family_id=str(family_id), actor_id=str(current["id"]), payload=payload
        ),
        bundle=materials.BUNDLE,
    )


@router.put(
    "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/bytes"
)
async def upload_pdf_bytes(
    family_id: UUID, media_asset_id: UUID, request: Request, current: TeacherEntryUser
):
    async def operation(conn):
        # Authorize before accepting content; enforce the same Media size ceiling
        # incrementally, including clients without Content-Length.
        await materials._upload(
            conn,
            family_id=str(family_id),
            actor_id=str(current["id"]),
            media_asset_id=str(media_asset_id),
        )
        maximum = media_port.PRACTICE_PDF_MAX_BYTES
        if (
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/pdf"
        ):
            raise materials.MaterialError("material_request_invalid", 422)
        chunks, total = [], 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > maximum:
                raise materials.MaterialError("material_upload_too_large", 413)
            chunks.append(chunk)
        return await materials.receive_bytes(
            conn,
            family_id=str(family_id),
            actor_id=str(current["id"]),
            media_asset_id=str(media_asset_id),
            content=b"".join(chunks),
        )

    return await run(operation, bundle=materials.BUNDLE)


@router.post(
    "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/complete"
)
async def complete_pdf(
    family_id: UUID,
    media_asset_id: UUID,
    payload: PdfUploadComplete,
    current: TeacherEntryUser,
):
    return await run(
        lambda conn: materials.complete_upload(
            conn,
            family_id=str(family_id),
            actor_id=str(current["id"]),
            media_asset_id=str(media_asset_id),
        ),
        bundle=materials.BUNDLE,
    )


@router.get(
    "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}"
)
async def pdf_status(family_id: UUID, media_asset_id: UUID, current: TeacherEntryUser):
    return await run(
        lambda conn: materials.upload_status(
            conn,
            family_id=str(family_id),
            actor_id=str(current["id"]),
            media_asset_id=str(media_asset_id),
        ),
        bundle=materials.BUNDLE,
    )


@router.post("/studio/course-families/{family_id}/practice-materials/pdf-revisions")
async def register_pdf(
    family_id: UUID, payload: PdfRevisionRegister, current: TeacherEntryUser
):
    return await run(
        lambda conn: materials.register_pdf(
            conn, family_id=str(family_id), actor_id=str(current["id"]), payload=payload
        ),
        bundle=materials.BUNDLE,
    )


@router.get("/studio/course-families/{family_id}/practice-materials/{material_ref}")
async def studio_material(
    family_id: UUID, material_ref: str, current: TeacherEntryUser
):
    return await run(
        lambda conn: materials.material_read(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            studio=True,
        ),
        bundle=materials.BUNDLE,
    )


@router.get(
    "/studio/course-families/{family_id}/practice-materials/{material_ref}/content"
)
async def studio_material_content(
    family_id: UUID, material_ref: str, current: TeacherEntryUser
):
    return await run(
        lambda conn: materials.material_bytes(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            studio=True,
        ),
        bundle=materials.BUNDLE,
        binary=True,
    )


@router.get(
    "/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}"
)
async def pinned_material(
    family_id: str,
    round_ref: str,
    material_ref: str,
    request: Request,
    current: AppEntryUser,
):
    return await run(
        lambda conn: materials.material_read(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            round_ref=round_ref,
            version_ref=exact_query(request, "requirements_version_ref", material=True),
        ),
        bundle=materials.BUNDLE,
    )


@router.get(
    "/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}/content"
)
async def pinned_material_content(
    family_id: str,
    round_ref: str,
    material_ref: str,
    request: Request,
    current: AppEntryUser,
):
    return await run(
        lambda conn: materials.material_bytes(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            round_ref=round_ref,
            version_ref=exact_query(request, "requirements_version_ref", material=True),
        ),
        bundle=materials.BUNDLE,
        binary=True,
    )


@router.get(
    "/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}"
)
async def preview_material(
    family_id: str, material_ref: str, request: Request, current: AppEntryUser
):
    return await run(
        lambda conn: materials.material_read(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            preview=True,
            version_ref=exact_query(
                request, "requirements_version_preview_ref", material=True
            ),
        ),
        bundle=materials.BUNDLE,
    )


@router.get(
    "/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}/content"
)
async def preview_material_content(
    family_id: str, material_ref: str, request: Request, current: AppEntryUser
):
    return await run(
        lambda conn: materials.material_bytes(
            conn,
            actor_id=str(current["id"]),
            family_id=str(family_id),
            material_ref=material_ref,
            preview=True,
            version_ref=exact_query(
                request, "requirements_version_preview_ref", material=True
            ),
        ),
        bundle=materials.BUNDLE,
        binary=True,
    )
