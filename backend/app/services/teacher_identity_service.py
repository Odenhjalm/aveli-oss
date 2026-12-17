from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status

from .. import schemas
from ..config import settings
from ..repositories import teacher_identities as teacher_identities_repo
from ..services import courses_service, storage_service
from ..utils.profile_media import profile_projection_with_avatar


_MEDIA_BLOCK_TYPE_TO_ASSET_TYPE = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "pdf": "document",
}


def teacher_identity_profile_path(teacher_id: str | UUID) -> str:
    return f"/teacher/profile/{teacher_id}"


def _nonblank(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


async def _compact_projection_from_identity(
    identity: Mapping[str, Any],
    *,
    featured_media: Mapping[str, Any] | None = None,
) -> schemas.TeacherIdentityCompactProjection | None:
    display_name = _nonblank(identity.get("display_name"))
    teacher_id = identity.get("teacher_id")
    if teacher_id is None or display_name is None:
        return None
    profile = await profile_projection_with_avatar(dict(identity))
    return schemas.TeacherIdentityCompactProjection(
        teacher_id=UUID(str(teacher_id)),
        display_name=display_name,
        profile_image_url=_nonblank(profile.get("photo_url")),
        featured_image_url=_resolved_public_url(
            featured_media.get("playback_object_path") if featured_media else None
        ),
        short_bio=str(identity.get("short_bio") or "").strip(),
        profile_path=teacher_identity_profile_path(teacher_id),
    )


async def get_compact_public_projection(
    teacher_id: str | UUID | None,
) -> schemas.TeacherIdentityCompactProjection | None:
    if teacher_id is None:
        return None
    teacher_id_text = str(teacher_id).strip()
    if not teacher_id_text:
        return None
    identity = await teacher_identities_repo.get_compact_public_identity(
        teacher_id_text
    )
    if identity is None:
        return None
    featured_media = await teacher_identities_repo.get_first_ready_image_block_media(
        teacher_id_text
    )
    return await _compact_projection_from_identity(
        identity,
        featured_media=featured_media,
    )


async def list_compact_public_projections(
    *,
    limit: int = 20,
    excluded_teacher_id: UUID | None = None,
) -> list[schemas.TeacherIdentityCompactProjection]:
    rows = await teacher_identities_repo.list_public_identities(
        limit=limit, excluded_teacher_id=excluded_teacher_id
    )
    featured_media_by_teacher = (
        await teacher_identities_repo.list_first_ready_image_block_media(
            [str(row.get("teacher_id") or "") for row in rows]
        )
    )
    projections: list[schemas.TeacherIdentityCompactProjection] = []
    for row in rows:
        teacher_id = str(row.get("teacher_id") or "").strip()
        projection = await _compact_projection_from_identity(
            row,
            featured_media=featured_media_by_teacher.get(teacher_id),
        )
        if projection is not None:
            projections.append(projection)
    return projections


def _resolved_public_url(playback_object_path: Any) -> str | None:
    object_path = str(playback_object_path or "").strip()
    if not object_path:
        return None
    try:
        public_storage = storage_service.get_storage_service(settings.media_public_bucket)
        resolved = str(public_storage.public_url(object_path) or "").strip()
    except storage_service.StorageServiceError:
        return None
    return resolved or None


def _public_media_from_block(
    row: Mapping[str, Any],
) -> schemas.TeacherIdentityPublicMedia | None:
    block_type = str(row.get("block_type") or "").strip().lower()
    if block_type == "text" or block_type not in _MEDIA_BLOCK_TYPE_TO_ASSET_TYPE:
        return None
    if str(row.get("runtime_state") or "").strip().lower() != "ready":
        return None
    runtime_media_type = str(row.get("runtime_media_type") or "").strip().lower()
    if runtime_media_type != _MEDIA_BLOCK_TYPE_TO_ASSET_TYPE[block_type]:
        return None
    resolved_url = _resolved_public_url(row.get("playback_object_path"))
    if resolved_url is None:
        return None
    return schemas.TeacherIdentityPublicMedia(
        media_type=block_type,  # type: ignore[arg-type]
        state="ready",
        resolved_url=resolved_url,
    )


def _public_block_from_row(
    row: Mapping[str, Any],
) -> schemas.TeacherIdentityPublicBlock | None:
    block_type = str(row.get("block_type") or "").strip().lower()
    title = _nonblank(row.get("title"))
    caption = _nonblank(row.get("caption"))
    if block_type == "text":
        body = _nonblank(row.get("body"))
        if body is None:
            return None
        return schemas.TeacherIdentityPublicBlock(
            type="text",
            title=title,
            body=body,
            caption=None,
            media=None,
        )
    media = _public_media_from_block(row)
    if media is None:
        return None
    return schemas.TeacherIdentityPublicBlock(
        type=block_type,  # type: ignore[arg-type]
        title=title,
        body=None,
        caption=caption,
        media=media,
    )


def _course_card_from_row(row: Mapping[str, Any]) -> schemas.TeacherIdentityPublicCourse:
    cover = row.get("cover")
    cover_url = None
    if isinstance(cover, Mapping):
        cover_url = _nonblank(cover.get("resolved_url"))
    return schemas.TeacherIdentityPublicCourse(
        slug=str(row.get("slug") or "").strip(),
        title=str(row.get("title") or "").strip(),
        description=_nonblank(row.get("description")),
        cover_url=cover_url,
    )


def _offer_card_from_item(
    item: schemas.SpecialOfferDiscoveryItem,
) -> schemas.TeacherIdentityPublicSpecialOffer:
    image_url = item.image.resolved_url if item.image is not None else None
    return schemas.TeacherIdentityPublicSpecialOffer(
        id=item.id,
        product_title=item.product_title,
        product_tagline=item.product_tagline,
        package_description=item.package_description,
        formatted_price=item.formatted_price,
        image_url=image_url,
    )


def _editor_block_from_row(row: Mapping[str, Any]) -> schemas.TeacherIdentityEditorBlock:
    block_type = str(row.get("block_type") or "").strip().lower()
    media = _public_media_from_block(row)
    return schemas.TeacherIdentityEditorBlock(
        id=UUID(str(row["id"])),
        position=int(row["position"]),
        type=block_type,  # type: ignore[arg-type]
        title=_nonblank(row.get("title")),
        body=_nonblank(row.get("body")),
        caption=_nonblank(row.get("caption")),
        media_asset_id=(
            UUID(str(row["media_asset_id"])) if row.get("media_asset_id") else None
        ),
        media_state=_nonblank(row.get("asset_state")),
        media=media,
    )


async def read_public_teacher_identity(
    teacher_id: str | UUID,
) -> schemas.TeacherIdentityPublicResponse | None:
    identity = await teacher_identities_repo.get_public_identity(str(teacher_id))
    if identity is None:
        return None
    teacher = await _compact_projection_from_identity(identity)
    if teacher is None:
        return None
    block_rows = await teacher_identities_repo.list_blocks(str(teacher.teacher_id))
    blocks = [
        block
        for block in (_public_block_from_row(row) for row in block_rows)
        if block is not None
    ]
    courses = [
        _course_card_from_row(row)
        for row in await courses_service.list_public_courses(
            teacher_id=str(teacher.teacher_id),
            limit=24,
            order_mode="catalog",
        )
    ]
    from . import discovery_projection_service

    offer_feed = await discovery_projection_service.read_course_catalog_featured_packages(
        teacher_id=str(teacher.teacher_id),
        limit=12,
    )
    special_offers = [
        _offer_card_from_item(item)
        for item in offer_feed.items
        if isinstance(item, schemas.SpecialOfferDiscoveryItem)
    ]
    return schemas.TeacherIdentityPublicResponse(
        teacher=teacher,
        blocks=blocks,
        courses=courses,
        special_offers=special_offers,
    )


async def read_editor_teacher_identity(
    teacher_id: str | UUID,
) -> schemas.TeacherIdentityEditorResponse:
    identity = await teacher_identities_repo.ensure_identity(str(teacher_id))
    block_rows = await teacher_identities_repo.list_blocks(str(teacher_id))
    return schemas.TeacherIdentityEditorResponse(
        teacher_id=UUID(str(identity["teacher_id"])),
        short_bio=str(identity.get("short_bio") or "").strip(),
        published=bool(identity.get("published")),
        blocks=[_editor_block_from_row(row) for row in block_rows],
    )


async def update_editor_teacher_identity(
    *,
    teacher_id: str | UUID,
    fields: Mapping[str, Any],
) -> schemas.TeacherIdentityEditorResponse:
    await teacher_identities_repo.ensure_identity(str(teacher_id))
    await teacher_identities_repo.update_identity(
        teacher_id=str(teacher_id),
        fields=fields,
    )
    return await read_editor_teacher_identity(teacher_id)


async def _validate_media_block_asset(
    *,
    teacher_id: str,
    block_type: str,
    media_asset_id: str | UUID | None,
) -> str:
    media_asset_id_text = str(media_asset_id or "").strip()
    if not media_asset_id_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="media_asset_id is required for Teacher Identity media blocks",
        )
    expected_media_type = _MEDIA_BLOCK_TYPE_TO_ASSET_TYPE[block_type]
    media_asset = await teacher_identities_repo.get_teacher_identity_media_asset(
        teacher_id=teacher_id,
        media_asset_id=media_asset_id_text,
    )
    if media_asset is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teacher Identity media asset is not owned by this teacher",
        )
    if str(media_asset.get("media_type") or "").strip().lower() != expected_media_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Teacher Identity media asset type does not match the block type",
        )
    return media_asset_id_text


async def create_editor_block(
    *,
    teacher_id: str | UUID,
    payload: schemas.TeacherIdentityBlockCreateRequest,
) -> schemas.TeacherIdentityEditorResponse:
    teacher_id_text = str(teacher_id)
    await teacher_identities_repo.ensure_identity(teacher_id_text)
    block_type = str(payload.type).strip().lower()
    body = _nonblank(payload.body)
    media_asset_id: str | None = None
    if block_type == "text":
        if body is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Text blocks require body",
            )
    else:
        media_asset_id = await _validate_media_block_asset(
            teacher_id=teacher_id_text,
            block_type=block_type,
            media_asset_id=payload.media_asset_id,
        )
    await teacher_identities_repo.create_block(
        teacher_id=teacher_id_text,
        block_type=block_type,
        title=payload.title,
        body=body,
        caption=payload.caption,
        media_asset_id=media_asset_id,
    )
    return await read_editor_teacher_identity(teacher_id_text)


async def update_editor_block(
    *,
    teacher_id: str | UUID,
    block_id: str | UUID,
    payload: schemas.TeacherIdentityBlockUpdateRequest,
    fields_set: set[str],
) -> schemas.TeacherIdentityEditorResponse:
    teacher_id_text = str(teacher_id)
    block = await teacher_identities_repo.get_block(
        teacher_id=teacher_id_text,
        block_id=str(block_id),
    )
    if block is None:
        raise HTTPException(status_code=404, detail="Teacher Identity block not found")
    fields: dict[str, Any] = {}
    block_type = str(block.get("block_type") or "").strip().lower()
    for field in ("title", "body", "caption"):
        if field in fields_set:
            value = getattr(payload, field)
            if field == "body" and block_type == "text" and _nonblank(value) is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Text blocks require body",
                )
            fields[field] = value
    if "media_asset_id" in fields_set:
        if block_type == "text":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Text blocks cannot have media_asset_id",
            )
        fields["media_asset_id"] = await _validate_media_block_asset(
            teacher_id=teacher_id_text,
            block_type=block_type,
            media_asset_id=payload.media_asset_id,
        )
    await teacher_identities_repo.update_block(
        teacher_id=teacher_id_text,
        block_id=str(block_id),
        fields=fields,
    )
    return await read_editor_teacher_identity(teacher_id_text)


async def delete_editor_block(
    *,
    teacher_id: str | UUID,
    block_id: str | UUID,
) -> None:
    deleted = await teacher_identities_repo.delete_block(
        teacher_id=str(teacher_id),
        block_id=str(block_id),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Teacher Identity block not found")


async def reorder_editor_blocks(
    *,
    teacher_id: str | UUID,
    payload: schemas.TeacherIdentityBlockReorderRequest,
) -> schemas.TeacherIdentityEditorResponse:
    reordered = await teacher_identities_repo.reorder_blocks(
        teacher_id=str(teacher_id),
        block_ids=[str(block_id) for block_id in payload.block_ids],
    )
    if not reordered:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Teacher Identity block order must include all current blocks",
        )
    return await read_editor_teacher_identity(teacher_id)
