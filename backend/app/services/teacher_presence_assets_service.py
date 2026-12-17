from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

from fastapi import HTTPException, status

from ..config import settings
from ..repositories import media_assets as media_assets_repo
from ..repositories import teacher_presence_assets as presence_assets_repo
from ..services import storage_service
from ..utils import media_paths

_PRESENCE_IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_UPLOAD_SESSION_EXPIRES_SECONDS = 2 * 60 * 60
_SYSTEM_DEFAULT_BACKGROUND_URL = "/backgrounds/aveli-live-classroom-default.jpg"
_ASSET_REQUIRED_MODES = frozenset({"background", "presence_image"})
_ASSET_FORBIDDEN_MODES = frozenset({"live_camera", "blur"})


class TeacherPresenceAssetError(RuntimeError):
    def __init__(self, code: str, *, status_code: int = status.HTTP_409_CONFLICT):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class TeacherPresenceAssetRenderAuthorization:
    media_asset_id: str
    storage_bucket: str
    object_path: str
    filename: str
    content_type: str


def _canonical_upload_endpoint(media_asset_id: str) -> str:
    return f"/api/media-assets/{media_asset_id}/upload-bytes"


def _canonical_completion_endpoint(media_asset_id: str) -> str:
    return f"/api/media-assets/{media_asset_id}/upload-completion"


def _render_url(presence_asset_id: str) -> str:
    return f"/api/teacher-presence/assets/{presence_asset_id}/render"


def _system_fallback_projection() -> dict[str, Any]:
    return {
        "fallback_kind": "system_default_background",
        "presence_mode": "background",
        "render_url": _SYSTEM_DEFAULT_BACKGROUND_URL,
    }


def _normalize_mime_type(value: str) -> str:
    normalized = str(value or "").strip().lower().split(";", 1)[0].strip()
    if normalized not in _PRESENCE_IMAGE_MIME_TYPES:
        raise TeacherPresenceAssetError(
            "unsupported_presence_asset_mime_type",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
    return normalized


def _ingest_format(*, filename: str, mime_type: str) -> str:
    if mime_type == "image/jpeg":
        return "jpeg"
    if mime_type == "image/png":
        return "png"
    if mime_type == "image/webp":
        return "webp"
    suffix = media_paths.media_filename_suffix(filename).lstrip(".")
    return suffix or "image"


def _is_ready_asset(row: dict[str, Any]) -> bool:
    return (
        str(row.get("library_status") or "") == "available"
        and str(row.get("visibility") or "") == "visible"
        and str(row.get("media_state") or "") == "ready"
        and str(row.get("media_type") or "") == "image"
        and str(row.get("media_purpose") or "") == "teacher_presence_asset"
    )


def _asset_projection(
    row: dict[str, Any],
    *,
    selected_asset_id: str | None,
    active_asset_id: str | None,
) -> dict[str, Any]:
    presence_asset_id = str(row.get("presence_asset_id") or "")
    ready_for_activation = _is_ready_asset(row)
    return {
        "presence_asset_id": presence_asset_id,
        "asset_version": int(row.get("asset_version") or 1),
        "display_name": row.get("display_name"),
        "library_status": str(row.get("library_status") or "pending_media"),
        "visibility": str(row.get("visibility") or "visible"),
        "sort_order": int(row.get("sort_order") or 1),
        "ready_for_activation": ready_for_activation,
        "selected": presence_asset_id == selected_asset_id,
        "active": presence_asset_id == active_asset_id,
        "render_url": _render_url(presence_asset_id) if ready_for_activation else None,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "removed_at": row.get("removed_at"),
    }


def _preview_projection(
    *,
    asset: dict[str, Any] | None,
    preview_kind: str,
) -> dict[str, Any]:
    if not asset or not _is_ready_asset(asset):
        return {
            "preview_kind": "none",
            "presence_asset_id": None,
            "asset_version": None,
            "render_url": None,
        }
    presence_asset_id = str(asset["presence_asset_id"])
    return {
        "preview_kind": preview_kind,
        "presence_asset_id": presence_asset_id,
        "asset_version": int(asset.get("asset_version") or 1),
        "render_url": _render_url(presence_asset_id),
    }


def _active_projection(
    *,
    active: dict[str, Any] | None,
    active_asset: dict[str, Any] | None,
) -> dict[str, Any]:
    if not active:
        return {
            "activation_history_id": None,
            "presence_mode": "live_camera",
            "presence_asset_id": None,
            "asset_version": None,
            "activation_version": 0,
            "activated_at": None,
            "render_url": None,
        }
    asset_version = None
    render_url = None
    if active_asset and _is_ready_asset(active_asset):
        asset_version = int(active_asset.get("asset_version") or 1)
        render_url = _render_url(str(active_asset["presence_asset_id"]))
    return {
        "activation_history_id": active.get("activation_history_id"),
        "presence_mode": active.get("current_presence_mode"),
        "presence_asset_id": active.get("current_presence_asset_id"),
        "asset_version": asset_version,
        "activation_version": int(active.get("activation_version") or 0),
        "activated_at": active.get("activated_at"),
        "render_url": render_url,
    }


def _history_projection(history: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "activation_history_id": item["activation_history_id"],
            "presence_mode": item["presence_mode"],
            "presence_asset_id": item.get("presence_asset_id"),
            "asset_version": item.get("presence_asset_version"),
            "activation_version": int(item.get("activation_version") or 0),
            "activated_at": item["activated_at"],
        }
        for item in history
    ]


def _recently_used_ids(history: Iterable[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in history:
        asset_id = str(item.get("presence_asset_id") or "").strip()
        if not asset_id or asset_id in seen:
            continue
        seen.add(asset_id)
        ordered.append(asset_id)
    return ordered


async def _refresh_ready_assets(teacher_id: str, *, actor_subject_id: str | None) -> None:
    changed = await presence_assets_repo.refresh_available_assets(teacher_id)
    if actor_subject_id is None:
        return
    for row in changed:
        await presence_assets_repo.record_audit_event(
            teacher_id=teacher_id,
            presence_asset_id=str(row["presence_asset_id"]),
            actor_subject_id=actor_subject_id,
            event_type="asset_available",
            audit_detail="canonical_media_ready_consumed",
        )


async def create_upload_intent(
    *,
    teacher_id: str,
    filename: str,
    mime_type: str,
    size_bytes: int,
    display_name: str | None,
) -> dict[str, Any]:
    if size_bytes > max(1, int(settings.media_upload_max_image_bytes)):
        raise TeacherPresenceAssetError(
            "presence_asset_file_too_large",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    exact_mime_type = _normalize_mime_type(mime_type)
    ingest_format = _ingest_format(filename=filename, mime_type=exact_mime_type)
    media_asset_id = str(uuid4())
    object_path = media_paths.build_media_asset_source_object_path(media_asset_id)
    try:
        object_path = media_paths.validate_new_upload_object_path(object_path)
    except ValueError as exc:
        raise TeacherPresenceAssetError(
            "presence_asset_upload_path_invalid",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        ) from exc

    library = await presence_assets_repo.ensure_library(teacher_id)
    asset_count = await presence_assets_repo.count_library_assets(teacher_id)
    if asset_count >= int(library.get("max_assets") or 12):
        raise TeacherPresenceAssetError("presence_asset_library_full")
    media_asset = await media_assets_repo.create_media_asset(
        media_asset_id=media_asset_id,
        media_type="image",
        purpose="teacher_presence_asset",
        original_filename=filename,
        owner_user_id=teacher_id,
        original_object_path=object_path,
        ingest_format=ingest_format,
        state="pending_upload",
    )
    asset = await presence_assets_repo.create_asset(
        teacher_id=teacher_id,
        media_asset_id=str(media_asset["id"]),
        display_name=display_name,
    )
    await presence_assets_repo.record_audit_event(
        teacher_id=teacher_id,
        presence_asset_id=str(asset["presence_asset_id"]),
        actor_subject_id=teacher_id,
        event_type="upload_intent_created",
        audit_detail="canonical_media_upload_intent_delegated",
    )
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=_UPLOAD_SESSION_EXPIRES_SECONDS
    )
    return {
        "presence_asset_id": asset["presence_asset_id"],
        "media_asset_id": media_asset["id"],
        "asset_state": "pending_upload",
        "upload_session_id": media_asset["id"],
        "upload_endpoint": _canonical_upload_endpoint(str(media_asset["id"])),
        "upload_method": "PUT",
        "upload_headers": {},
        "completion_endpoint": _canonical_completion_endpoint(str(media_asset["id"])),
        "expires_at": expires_at,
    }


async def read_library(
    teacher_id: str,
    *,
    actor_subject_id: str | None = None,
    include_removed: bool = False,
) -> dict[str, Any]:
    library = await presence_assets_repo.ensure_library(teacher_id)
    await _refresh_ready_assets(teacher_id, actor_subject_id=actor_subject_id)
    assets = await presence_assets_repo.list_assets(
        teacher_id,
        include_removed=include_removed,
    )
    selection = await presence_assets_repo.get_selection(teacher_id)
    active = await presence_assets_repo.get_active_state(teacher_id)
    history = await presence_assets_repo.list_activation_history(teacher_id)

    selected_asset_id = str(selection.get("presence_asset_id") or "") if selection else None
    active_asset_id = str(active.get("current_presence_asset_id") or "") if active else None
    active_asset = None
    if active_asset_id:
        active_asset = next(
            (
                item
                for item in assets
                if str(item.get("presence_asset_id") or "") == active_asset_id
            ),
            None,
        )
    selected_asset = None
    if selected_asset_id:
        selected_asset = next(
            (
                item
                for item in assets
                if str(item.get("presence_asset_id") or "") == selected_asset_id
            ),
            None,
        )
    preview = _preview_projection(
        asset=selected_asset or active_asset,
        preview_kind="selected" if selected_asset else ("active" if active_asset else "none"),
    )
    return {
        "teacher_id": library["teacher_id"],
        "max_assets": int(library["max_assets"]),
        "assets": [
            _asset_projection(
                item,
                selected_asset_id=selected_asset_id,
                active_asset_id=active_asset_id,
            )
            for item in assets
        ],
        "selected": {
            "presence_asset_id": selected_asset_id,
            "selected_at": selection.get("selected_at") if selection else None,
            "preview": preview,
        },
        "active": _active_projection(active=active, active_asset=active_asset),
        "history": _history_projection(history),
        "recently_used_presence_asset_ids": _recently_used_ids(history),
        "system_fallback": _system_fallback_projection(),
    }


async def select_asset(
    *,
    teacher_id: str,
    presence_asset_id: str,
) -> dict[str, Any]:
    await presence_assets_repo.ensure_library(teacher_id)
    await _refresh_ready_assets(teacher_id, actor_subject_id=teacher_id)
    asset = await presence_assets_repo.get_asset(
        teacher_id=teacher_id,
        presence_asset_id=presence_asset_id,
    )
    if asset is None:
        raise TeacherPresenceAssetError(
            "presence_asset_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if not _is_ready_asset(asset):
        raise TeacherPresenceAssetError("presence_asset_not_available")
    selection = await presence_assets_repo.select_asset(
        teacher_id=teacher_id,
        presence_asset_id=presence_asset_id,
        selected_by_subject_id=teacher_id,
    )
    await presence_assets_repo.record_audit_event(
        teacher_id=teacher_id,
        presence_asset_id=presence_asset_id,
        actor_subject_id=teacher_id,
        event_type="selection_changed",
        audit_detail="selection_not_activation",
    )
    library = await read_library(teacher_id, actor_subject_id=teacher_id)
    return {
        "selection": {
            "presence_asset_id": selection["presence_asset_id"],
            "selected_at": selection["selected_at"],
            "preview": _preview_projection(asset=asset, preview_kind="selected"),
        },
        "library": library,
    }


async def reorder_library(
    *,
    teacher_id: str,
    presence_asset_ids: list[str],
) -> dict[str, Any]:
    await presence_assets_repo.ensure_library(teacher_id)
    current_assets = await presence_assets_repo.list_assets(teacher_id)
    current_ids = {str(item["presence_asset_id"]) for item in current_assets}
    requested_ids = [str(item) for item in presence_asset_ids]
    if set(requested_ids) != current_ids:
        raise TeacherPresenceAssetError(
            "presence_asset_order_must_include_library_assets",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    await presence_assets_repo.update_library_order(
        teacher_id=teacher_id,
        ordered_presence_asset_ids=requested_ids,
    )
    return await read_library(teacher_id, actor_subject_id=teacher_id)


async def activate(
    *,
    teacher_id: str,
    presence_mode: str,
    presence_asset_id: str | None,
) -> dict[str, Any]:
    normalized_mode = str(presence_mode or "").strip()
    await presence_assets_repo.ensure_library(teacher_id)
    await _refresh_ready_assets(teacher_id, actor_subject_id=teacher_id)

    asset: dict[str, Any] | None = None
    if normalized_mode in _ASSET_REQUIRED_MODES:
        selection = await presence_assets_repo.get_selection(teacher_id)
        selected_asset_id = str(selection.get("presence_asset_id") or "") if selection else None
        requested_asset_id = str(presence_asset_id or selected_asset_id or "").strip()
        if not requested_asset_id:
            raise TeacherPresenceAssetError("presence_asset_activation_requires_selection")
        if selected_asset_id and requested_asset_id != selected_asset_id:
            raise TeacherPresenceAssetError("presence_asset_activation_requires_selected_asset")
        asset = await presence_assets_repo.get_asset(
            teacher_id=teacher_id,
            presence_asset_id=requested_asset_id,
        )
        if asset is None:
            raise TeacherPresenceAssetError(
                "presence_asset_not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if not _is_ready_asset(asset):
            raise TeacherPresenceAssetError("presence_asset_not_available")
        presence_asset_id = requested_asset_id
    elif normalized_mode in _ASSET_FORBIDDEN_MODES:
        if presence_asset_id is not None:
            raise TeacherPresenceAssetError(
                "presence_mode_does_not_accept_asset",
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        presence_asset_id = None
    else:
        raise TeacherPresenceAssetError(
            "unsupported_presence_mode",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    result = await presence_assets_repo.activate(
        teacher_id=teacher_id,
        presence_mode=normalized_mode,
        presence_asset_id=presence_asset_id,
        presence_asset_version=int(asset.get("asset_version") or 1) if asset else None,
        actor_subject_id=teacher_id,
    )
    active = result["active"]
    library = await read_library(teacher_id, actor_subject_id=teacher_id)
    active_asset = asset
    return {
        "activation": _active_projection(active=active, active_asset=active_asset),
        "library": library,
    }


async def remove_asset(
    *,
    teacher_id: str,
    presence_asset_id: str,
) -> dict[str, Any]:
    asset = await presence_assets_repo.get_asset(
        teacher_id=teacher_id,
        presence_asset_id=presence_asset_id,
    )
    if asset is None:
        raise TeacherPresenceAssetError(
            "presence_asset_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    try:
        removed = await presence_assets_repo.remove_asset(
            teacher_id=teacher_id,
            presence_asset_id=presence_asset_id,
            actor_subject_id=teacher_id,
        )
    except RuntimeError as exc:
        if str(exc) == "active_presence_asset_removal_blocked":
            raise TeacherPresenceAssetError(
                "active_presence_asset_removal_blocked"
            ) from exc
        raise
    if removed is None:
        raise TeacherPresenceAssetError(
            "presence_asset_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    library = await read_library(
        teacher_id,
        actor_subject_id=teacher_id,
        include_removed=False,
    )
    return {
        "presence_asset_id": presence_asset_id,
        "removed": True,
        "media_deletion_delegation": "delegated_not_requested",
        "library": library,
    }


async def read_public_safe_projection(teacher_id: str) -> dict[str, Any]:
    assets = await presence_assets_repo.list_assets(teacher_id)
    active = await presence_assets_repo.get_active_state(teacher_id)
    active_asset_id = str(active.get("current_presence_asset_id") or "") if active else None
    active_asset = None
    if active_asset_id:
        active_asset = next(
            (
                item
                for item in assets
                if str(item.get("presence_asset_id") or "") == active_asset_id
            ),
            None,
        )
    return {
        "teacher_id": teacher_id,
        "active": _active_projection(active=active, active_asset=active_asset),
        "system_fallback": _system_fallback_projection(),
    }


async def authorize_render(
    *,
    presence_asset_id: str,
) -> TeacherPresenceAssetRenderAuthorization:
    asset = await presence_assets_repo.get_asset_by_id(presence_asset_id)
    if asset is None or not _is_ready_asset(asset):
        raise TeacherPresenceAssetError(
            "presence_asset_render_unavailable",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    object_path = str(asset.get("playback_object_path") or "").strip().lstrip("/")
    if not object_path:
        raise TeacherPresenceAssetError(
            "presence_asset_render_unavailable",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    media_asset = {
        "id": asset.get("media_asset_id"),
        "purpose": asset.get("media_purpose"),
        "media_type": asset.get("media_type"),
        "playback_object_path": object_path,
    }
    playback_format = str(asset.get("playback_format") or "").strip().lower()
    content_type = "image/png" if playback_format == "png" else "image/jpeg"
    filename = Path(str(asset.get("original_filename") or "")).name or "presence.jpg"
    return TeacherPresenceAssetRenderAuthorization(
        media_asset_id=str(asset["media_asset_id"]),
        storage_bucket=storage_service.canonical_source_bucket_for_media_asset(media_asset),
        object_path=object_path,
        filename=filename,
        content_type=content_type,
    )


def http_error(exc: TeacherPresenceAssetError) -> HTTPException:
    messages = {
        "unsupported_presence_asset_mime_type": "Endast JPEG-, PNG- eller WebP-bilder stöds.",
        "presence_asset_file_too_large": "Filen är för stor.",
        "presence_asset_not_found": "Närvarobilden hittades inte.",
        "presence_asset_not_available": "Närvarobilden är inte klar.",
        "presence_asset_activation_requires_selection": "Välj en närvarobild innan aktivering.",
        "presence_asset_activation_requires_selected_asset": "Aktiveringen måste använda den valda närvarobilden.",
        "presence_mode_does_not_accept_asset": "Närvaroläget använder ingen bild.",
        "unsupported_presence_mode": "Närvaroläget stöds inte.",
        "active_presence_asset_removal_blocked": "Aktiva närvarobilder kan inte tas bort.",
        "presence_asset_library_full": "Närvarobiblioteket är fullt.",
        "presence_asset_order_must_include_library_assets": (
            "Ordningen måste innehålla alla tillgängliga närvarobilder."
        ),
        "presence_asset_render_unavailable": "Närvarobilden är inte tillgänglig.",
    }
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": messages.get(exc.code, exc.code)},
    )
