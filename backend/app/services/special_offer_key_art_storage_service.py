from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
from pathlib import Path
from typing import Final
from uuid import UUID

from ..config import settings
from ..services import storage_service
from ..utils import media_paths
from . import special_offer_observability
from .special_offers_service import SpecialOfferDomainError

_CONTENT_TYPE: Final[str] = "image/jpeg"
_PLAYBACK_FORMAT: Final[str] = "jpg"
_SPECIAL_OFFER_KEY_ART_FOLDER: Final[str] = "special-offer-key-art"

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtStorageWrite:
    media_asset_id: UUID
    generation_id: UUID
    source_art_input_hash: str
    original_bucket: str
    original_object_path: str
    playback_bucket: str
    playback_object_path: str
    content_type: str
    size_bytes: int
    content_hash: str


async def persist_special_offer_key_art_source_bytes(
    *,
    special_offer_id: UUID | str,
    generation_id: UUID | str,
    source_art_input_hash: str,
    media_asset_id: UUID | str,
    image_bytes: bytes,
) -> SpecialOfferKeyArtStorageWrite:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_generation_id = UUID(
        _normalize_uuid(
            generation_id,
            code="key_art_generation_failed",
        )
    )
    normalized_media_asset_id = UUID(
        _normalize_uuid(
            media_asset_id,
            code="key_art_generation_failed",
        )
    )
    normalized_input_hash = _normalize_hash(
        source_art_input_hash,
        code="key_art_generation_failed",
    )
    normalized_image_bytes = _require_image_bytes(image_bytes)
    content_hash = hashlib.sha256(normalized_image_bytes).hexdigest()

    try:
        original_object_path = _build_object_path(
            stage="source",
            special_offer_id=normalized_special_offer_id,
            source_art_input_hash=normalized_input_hash,
            generation_id=normalized_generation_id,
            media_asset_id=normalized_media_asset_id,
        )
        playback_object_path = _build_object_path(
            stage="derived",
            special_offer_id=normalized_special_offer_id,
            source_art_input_hash=normalized_input_hash,
            generation_id=normalized_generation_id,
            media_asset_id=normalized_media_asset_id,
        )
    except ValueError as exc:
        special_offer_observability.log_exception(
            logger,
            "special_offer_key_art_storage_failed",
            special_offer_id=normalized_special_offer_id,
            stage="source_art_path_generation",
            error_code="key_art_generation_failed",
            status_code=503,
            exc=exc,
        )
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=503,
            context={"stage": "source_art_path_generation"},
        ) from exc

    original_bucket = settings.media_source_bucket
    playback_bucket = settings.media_public_bucket
    original_storage = storage_service.get_storage_service(original_bucket)
    playback_storage = storage_service.get_storage_service(playback_bucket)

    try:
        await original_storage.upload_object(
            original_object_path,
            content=normalized_image_bytes,
            content_type=_CONTENT_TYPE,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
        await playback_storage.upload_object(
            playback_object_path,
            content=normalized_image_bytes,
            content_type=_CONTENT_TYPE,
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
    except storage_service.StorageServiceError as exc:
        special_offer_observability.log_exception(
            logger,
            "special_offer_key_art_storage_failed",
            special_offer_id=normalized_special_offer_id,
            stage="source_art_upload",
            error_code="key_art_generation_failed",
            status_code=503,
            exc=exc,
        )
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=503,
            context={"stage": "source_art_upload"},
        ) from exc

    return SpecialOfferKeyArtStorageWrite(
        media_asset_id=normalized_media_asset_id,
        generation_id=normalized_generation_id,
        source_art_input_hash=normalized_input_hash,
        original_bucket=original_bucket,
        original_object_path=original_object_path,
        playback_bucket=playback_bucket,
        playback_object_path=playback_object_path,
        content_type=_CONTENT_TYPE,
        size_bytes=len(normalized_image_bytes),
        content_hash=content_hash,
    )


def _build_object_path(
    *,
    stage: str,
    special_offer_id: str,
    source_art_input_hash: str,
    generation_id: UUID,
    media_asset_id: UUID,
) -> str:
    raw_path = (
        Path("media")
        / stage
        / _SPECIAL_OFFER_KEY_ART_FOLDER
        / special_offer_id
        / source_art_input_hash
        / str(generation_id)
        / f"{media_asset_id}.{_PLAYBACK_FORMAT}"
    ).as_posix()
    return media_paths.validate_new_upload_object_path(raw_path)


def _require_image_bytes(image_bytes: bytes) -> bytes:
    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=502,
        )
    return image_bytes


def _normalize_hash(value: str, *, code: str) -> str:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
        raise SpecialOfferDomainError(code, status_code=409)
    return normalized


def _normalize_uuid(value: UUID | str, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


__all__ = [
    "SpecialOfferKeyArtStorageWrite",
    "persist_special_offer_key_art_source_bytes",
]
