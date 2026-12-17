from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping
from uuid import UUID

from ..config import settings
from ..repositories import special_offer_key_art_repository as key_art_repo
from . import storage_service


IMAGE_MISSING = "special_offer_image_missing"
IMAGE_UNBOUND = "special_offer_image_unbound"
IMAGE_INVALID = "special_offer_image_invalid"
IMAGE_MODERATION_REJECTED = "special_offer_image_moderation_rejected"
IMAGE_NOT_READY = "special_offer_image_not_ready"
IMAGE_STORAGE_UNAVAILABLE = "special_offer_image_storage_unavailable"
IMAGE_INTEGRITY_MISMATCH = "special_offer_image_integrity_mismatch"
GENERATION_CONTEXT_STALE = "generation_context_stale"


@dataclass(frozen=True, slots=True)
class UsableSpecialOfferImage:
    usable: bool
    source_kind: str | None
    failure_reason: str | None
    generation_context_stale: bool
    advisory_codes: tuple[str, ...]
    generation_id: str | None = None
    binding_event_id: str | None = None
    moderation_event_id: str | None = None
    media_asset_id: str | None = None
    content_hash: str | None = None
    playback_object_path: str | None = None
    public_url: str | None = None


async def resolve_usable_special_offer_image(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    expected_generation_input_hash: str | None = None,
) -> UsableSpecialOfferImage:
    """Resolve the currently selected usable raw key art without writes.

    Selection, media, moderation, storage-coordinate resolution, and exact
    content-hash integrity authorize use. Provider/input recency never does;
    an input mismatch is returned only as an advisory.
    """

    offer_id = _uuid_text(special_offer_id)
    evidence = await key_art_repo.get_selected_key_art_evidence(
        conn,
        special_offer_id=offer_id,
    )

    binding_status = _lower_text(evidence.get("binding_status"))
    if binding_status is None:
        return _unusable(IMAGE_MISSING)
    if binding_status != "bound":
        return _unusable(IMAGE_UNBOUND)

    generation_id = _text(evidence.get("generation_id"))
    if (
        generation_id is None
        or _text(evidence.get("generation_special_offer_id")) != offer_id
        or _lower_text(evidence.get("generation_status")) != "generated"
    ):
        return _unusable(IMAGE_INVALID)

    moderation_status = _lower_text(evidence.get("moderation_status"))
    if moderation_status in {"rejected", "blocked"}:
        return _unusable(IMAGE_MODERATION_REJECTED)
    if moderation_status != "approved":
        return _unusable(IMAGE_INVALID)

    media_id = _text(evidence.get("source_media_asset_id"))
    if media_id is None:
        return _unusable(IMAGE_INVALID)
    if _lower_text(evidence.get("media_state")) == "deleted":
        return _unusable(IMAGE_INVALID)
    if (
        _lower_text(evidence.get("media_type")) != "image"
        or _lower_text(evidence.get("media_purpose")) != "special_offer_key_art_source"
    ):
        return _unusable(IMAGE_INVALID)
    if _lower_text(evidence.get("media_state")) != "ready":
        return _unusable(IMAGE_NOT_READY)

    playback_path = _text(evidence.get("playback_object_path"))
    if (
        playback_path is None
        or _lower_text(evidence.get("playback_format")) != "jpg"
    ):
        return _unusable(IMAGE_STORAGE_UNAVAILABLE)

    source_hash = _sha256(evidence.get("source_media_content_hash"))
    media_hash = _sha256(evidence.get("media_content_hash"))
    if (
        source_hash is None
        or media_hash is None
        or source_hash != media_hash
        or _lower_text(evidence.get("content_hash_algorithm"), default="sha256")
        != "sha256"
    ):
        return _unusable(IMAGE_INTEGRITY_MISMATCH)

    try:
        public_url = _text(
            storage_service.get_storage_service(
                settings.media_public_bucket
            ).public_url(playback_path)
        )
    except storage_service.StorageServiceError:
        return _unusable(IMAGE_STORAGE_UNAVAILABLE)
    if public_url is None:
        return _unusable(IMAGE_STORAGE_UNAVAILABLE)

    source_input_hash = _sha256(evidence.get("source_art_input_hash"))
    expected_input_hash = _sha256(expected_generation_input_hash)
    generation_context_stale = (
        expected_generation_input_hash is not None
        and source_input_hash != expected_input_hash
    )
    source_kind = (
        "teacher_upload"
        if _lower_text(evidence.get("provider_name")) == "teacher_upload"
        else "generated"
    )
    return UsableSpecialOfferImage(
        usable=True,
        source_kind=source_kind,
        failure_reason=None,
        generation_context_stale=generation_context_stale,
        advisory_codes=(GENERATION_CONTEXT_STALE,)
        if generation_context_stale
        else (),
        generation_id=generation_id,
        binding_event_id=_text(evidence.get("binding_event_id")),
        moderation_event_id=_text(evidence.get("moderation_event_id")),
        media_asset_id=media_id,
        content_hash=source_hash,
        playback_object_path=playback_path,
        public_url=public_url,
    )


def _unusable(reason: str) -> UsableSpecialOfferImage:
    return UsableSpecialOfferImage(
        usable=False,
        source_kind=None,
        failure_reason=reason,
        generation_context_stale=False,
        advisory_codes=(),
    )


def _text(value: Any, *, default: str | None = None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or default


def _lower_text(value: Any, *, default: str | None = None) -> str | None:
    normalized = _text(value, default=default)
    return normalized.lower() if normalized is not None else None


def _sha256(value: Any) -> str | None:
    normalized = _lower_text(value)
    if normalized is None or len(normalized) != 64:
        return None
    if any(character not in "0123456789abcdef" for character in normalized):
        return None
    return normalized


def _uuid_text(value: UUID | str) -> str:
    return str(UUID(str(value).strip()))


def as_readiness_facts(image: UsableSpecialOfferImage) -> Mapping[str, Any]:
    return {
        "usable_image": image.usable,
        "usable_image_source_kind": image.source_kind,
        "image_failure_reason": image.failure_reason,
        "image_generation_context_stale": image.generation_context_stale,
        "usable_image_media_asset_id": image.media_asset_id,
        "usable_image_content_hash": image.content_hash,
        "usable_image_playback_object_path": image.playback_object_path,
    }


__all__ = [
    "GENERATION_CONTEXT_STALE",
    "IMAGE_INTEGRITY_MISMATCH",
    "IMAGE_INVALID",
    "IMAGE_MISSING",
    "IMAGE_MODERATION_REJECTED",
    "IMAGE_NOT_READY",
    "IMAGE_STORAGE_UNAVAILABLE",
    "IMAGE_UNBOUND",
    "UsableSpecialOfferImage",
    "as_readiness_facts",
    "resolve_usable_special_offer_image",
]
