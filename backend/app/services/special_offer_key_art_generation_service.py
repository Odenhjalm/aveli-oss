from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
import logging
from typing import Any, AsyncIterator
from uuid import UUID, uuid4

import httpx
from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row

from ..config import settings
from ..repositories import special_offer_key_art_repository as key_art_repo
from .special_offer_key_art_input_service import (
    PERSISTED_SOURCE_ART_PROFILE,
    bind_prompt_template_to_key_art_input,
    build_special_offer_key_art_input,
    course_cover_reference_items,
)
from .special_offer_key_art_moderation_service import (
    build_configured_special_offer_key_art_moderation_service,
    SpecialOfferKeyArtModerationResult,
)
from .special_offer_key_art_prompt_service import build_special_offer_key_art_prompt
from .special_offer_key_art_provider import (
    OPENAI_CAMPAIGN_ENDPOINT,
    OPENAI_CAMPAIGN_MODEL,
    OPENAI_CAMPAIGN_WORKFLOW_TYPE,
    OPENAI_PROVIDER_NAME,
    SpecialOfferKeyArtProvider,
    SpecialOfferKeyArtReferenceImage,
    SpecialOfferKeyArtProviderResult,
    build_configured_special_offer_key_art_provider,
)
from .special_offer_key_art_storage_service import (
    SpecialOfferKeyArtStorageWrite,
    persist_special_offer_key_art_source_bytes,
)
from .special_offer_media_ready_service import (
    finalize_special_offer_key_art_source_media_ready,
)
from .special_offers_service import (
    SpecialOfferDomainError,
    get_offer,
    require_prepare_product_title,
)
from .special_offer_hybrid_composite_service import (
    create_special_offer_hybrid_composite,
)
from .storage_service import (
    StorageObjectNotFoundError,
    StorageServiceError,
    get_storage_service,
    storage_http_limits,
    storage_http_timeout,
)

logger = logging.getLogger(__name__)
_REAL_CAMPAIGN_PROVIDER_NAMES = {OPENAI_PROVIDER_NAME}


TEACHER_UPLOAD_PROVIDER_NAME = "teacher_upload"
TEACHER_UPLOAD_PROVIDER_MODEL = "manual"
TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION = "teacher_upload_v1"
# Uploads lack a prompt. Supply a deterministic digest for the required hash field.
TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH = hashlib.sha256(
    TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION.encode("utf-8")
).hexdigest()

# The compositor crops the image to its layout boxes, so exact input dimensions are unnecessary.
_UPLOAD_MIN_EDGE_PX = 640
_UPLOAD_MAX_BYTES = 25 * 1024 * 1024
_UPLOAD_JPEG_QUALITY = 92


def normalize_uploaded_key_art_bytes(image_bytes: bytes) -> bytes:
    """Normalize the teacher's upload to a JPEG suitable for storage and moderation."""
    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise SpecialOfferDomainError(
            "key_art_upload_empty_file",
            status_code=400,
        )
    if len(image_bytes) > _UPLOAD_MAX_BYTES:
        raise SpecialOfferDomainError(
            "key_art_upload_file_too_large",
            status_code=413,
        )

    from io import BytesIO

    try:
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=503,
            context={"stage": "upload_normalization"},
        ) from exc

    try:
        with Image.open(BytesIO(image_bytes)) as opened:
            # Apply EXIF orientation before processing portrait images.
            image = ImageOps.exif_transpose(opened)
            image.load()
    except Exception as exc:
        raise SpecialOfferDomainError(
            "key_art_upload_unreadable_image",
            status_code=400,
        ) from exc

    try:
        if min(image.size) < _UPLOAD_MIN_EDGE_PX:
            raise SpecialOfferDomainError(
                "key_art_upload_image_too_small",
                status_code=400,
                context={
                    "width": image.width,
                    "height": image.height,
                    "min_edge": _UPLOAD_MIN_EDGE_PX,
                },
            )
        if image.mode in {"RGBA", "LA", "P"}:
            converted = image.convert("RGBA")
            flattened = Image.new("RGB", converted.size, (255, 255, 255))
            flattened.paste(converted, mask=converted.split()[-1])
            converted.close()
            rgb = flattened
        elif image.mode != "RGB":
            rgb = image.convert("RGB")
        else:
            rgb = image

        buffer = BytesIO()
        try:
            rgb.save(buffer, format="JPEG", quality=_UPLOAD_JPEG_QUALITY)
        finally:
            if rgb is not image:
                rgb.close()
    finally:
        image.close()

    normalized = buffer.getvalue()
    if not normalized:
        raise SpecialOfferDomainError(
            "key_art_upload_unreadable_image",
            status_code=400,
        )
    return normalized


async def upload_special_offer_key_art_source(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    image_bytes: bytes,
    moderation_service: Any | None = None,
    compose_final_output: bool = True,
    overwrite_final_output: bool = True,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    moderation_service = (
        moderation_service
        or build_configured_special_offer_key_art_moderation_service()
    )

    offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(offer, normalized_teacher_id)
    _ensure_offer_not_archived(offer)
    require_prepare_product_title(getattr(offer, "product_title", None))

    # Normalize the file before writing a generation record to avoid orphaned rows.
    normalized_image_bytes = normalize_uploaded_key_art_bytes(image_bytes)

    key_art_input = await build_special_offer_key_art_input(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    key_art_input = bind_prompt_template_to_key_art_input(
        key_art_input,
        prompt_template_version=TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH,
    )
    generation_id = uuid4()
    provider_generation_id = f"{TEACHER_UPLOAD_PROVIDER_NAME}:{generation_id}"

    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.insert_key_art_generation_requested(
                conn,
                generation_id=generation_id,
                special_offer_id=normalized_special_offer_id,
                source_art_profile=PERSISTED_SOURCE_ART_PROFILE,
                source_art_input_hash=key_art_input.source_art_input_hash,
                prompt_template_version=TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION,
                prompt_template_hash=TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH,
                provider_name=TEACHER_UPLOAD_PROVIDER_NAME,
                provider_model=TEACHER_UPLOAD_PROVIDER_MODEL,
                provider_model_version=None,
                metadata={
                    "source": "teacher_upload",
                    "uploaded_by_subject_id": normalized_teacher_id,
                    "normalized_size_bytes": len(normalized_image_bytes),
                },
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    # Wrap the uploaded bytes in the provider format shared by storage and moderation.
    provider_result = SpecialOfferKeyArtProviderResult(
        image_bytes=normalized_image_bytes,
        provider_name=TEACHER_UPLOAD_PROVIDER_NAME,
        provider_model=TEACHER_UPLOAD_PROVIDER_MODEL,
        provider_model_version=None,
        provider_generation_id=provider_generation_id,
        metadata={"source": "teacher_upload"},
    )
    prompt_bundle = _teacher_upload_prompt_bundle()

    attempt = {"special_offer_id": normalized_special_offer_id, "generation_id": str(generation_id)}
    try:
        storage_write = await persist_special_offer_key_art_source_bytes(
            special_offer_id=normalized_special_offer_id,
            generation_id=generation_id,
            source_art_input_hash=key_art_input.source_art_input_hash,
            media_asset_id=uuid4(),
            image_bytes=normalized_image_bytes,
        )
        await _persist_generated_source_media(
            db,
            generation_id=generation_id,
            provider_result=provider_result,
            storage_write=storage_write,
        )
    except Exception:
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code="campaign_storage_failed",
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={
                    "stage": "source_art_storage",
                    "source": "teacher_upload",
                },
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=provider_generation_id,
        )
        logger.exception(
            "special_offer_key_art_upload_storage_failed",
            extra={"special_offer_id": normalized_special_offer_id},
        )
        return {**attempt, "outcome": "storage_failed"}

    moderation_result = moderation_service.moderate_image(
        key_art_input=key_art_input,
        prompt_bundle=prompt_bundle,
        provider_result=provider_result,
    )
    await _insert_moderation_event(
        db,
        generation_id=generation_id,
        moderation_result=moderation_result,
        actor_subject_id=normalized_teacher_id,
    )
    logger.info(
        "special_offer_key_art_upload_moderated",
        extra={
            "special_offer_id": normalized_special_offer_id,
            "generation_id": str(generation_id),
            "moderation_status": moderation_result.moderation_status,
            "moderation_reason_code": moderation_result.reason_code,
        },
    )

    if not moderation_result.approved:
        policy_rejection = moderation_result.moderation_status in {
            "blocked",
            "rejected",
        } and (
            moderation_result.reason_code
            in {
                "openai_moderation_flagged",
                "key_art_moderation_rejected",
                "key_art_moderation_blocked",
            }
        )
        return {
            **attempt,
            "outcome": "moderation_rejected"
            if policy_rejection
            else "moderation_failed",
        }

    try:
        await _try_auto_bind_generation(
            db,
            special_offer_id=normalized_special_offer_id,
            generation_id=generation_id,
            actor_subject_id=normalized_teacher_id,
        )
    except SpecialOfferDomainError:
        logger.exception("special_offer_key_art_upload_auto_bind_failed", extra=attempt)
        return {**attempt, "outcome": "binding_failed"}

    if not compose_final_output:
        return {**attempt, "outcome": "source_selected"}
    try:
        output = await create_special_offer_hybrid_composite(
            db,
            special_offer_id=normalized_special_offer_id,
            overwrite=bool(overwrite_final_output),
        )
    except SpecialOfferDomainError:
        logger.exception(
            "special_offer_key_art_upload_hybrid_output_failed", extra=attempt
        )
        return {**attempt, "outcome": "source_selected"}

    if (
        str(output.get("special_offer_id")) != normalized_special_offer_id
        or str(output.get("source_art_generation_id")) != str(generation_id)
        or output.get("status") != "succeeded"
    ):
        return {**attempt, "outcome": "unconfirmed"}
    return {
        **attempt,
        "outcome": "composed",
        "hybrid_output": _hybrid_output_payload(output),
    }


def _teacher_upload_prompt_bundle() -> Any:
    """Supply the moderation input required for an image with no prompt."""
    from .special_offer_key_art_prompt_service import (
        SpecialOfferKeyArtPromptBundle,
    )

    return SpecialOfferKeyArtPromptBundle(
        template_version=TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION,
        template_hash=TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH,
        prompt_text="Läraren laddade upp bilden själv. Ingen prompt användes.",
        negative_prompt="",
    )


async def generate_special_offer_key_art_source(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    provider: SpecialOfferKeyArtProvider | None = None,
    moderation_service: Any | None = None,
    compose_final_output: bool = True,
    overwrite_final_output: bool = True,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    provider = provider or build_configured_special_offer_key_art_provider()
    moderation_service = (
        moderation_service
        or build_configured_special_offer_key_art_moderation_service()
    )

    offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(offer, normalized_teacher_id)
    _ensure_offer_not_archived(offer)
    require_prepare_product_title(getattr(offer, "product_title", None))

    key_art_input = await build_special_offer_key_art_input(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    prompt_bundle = build_special_offer_key_art_prompt(key_art_input)
    key_art_input = bind_prompt_template_to_key_art_input(
        key_art_input,
        prompt_template_version=prompt_bundle.template_version,
        prompt_template_hash=prompt_bundle.template_hash,
    )
    generation_id = uuid4()

    await _insert_requested_generation(
        db,
        generation_id=generation_id,
        special_offer_id=normalized_special_offer_id,
        source_art_input_hash=key_art_input.source_art_input_hash,
        prompt_template_version=prompt_bundle.template_version,
        prompt_template_hash=prompt_bundle.template_hash,
        key_art_input=key_art_input,
        provider=provider,
    )

    hybrid_output_result: dict[str, Any] | None = None
    hybrid_output_error_code: str | None = None

    provider_blocked_reason = _campaign_provider_blocked_reason(provider)
    if provider_blocked_reason is not None:
        logger.info(
            "special_offer_campaign_provider_rejected",
            extra={
                "special_offer_id": normalized_special_offer_id,
                "generation_id": str(generation_id),
                "provider_name": provider.provider_name,
                "reason": provider_blocked_reason,
            },
        )
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code=provider_blocked_reason,
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={
                    "stage": "campaign_provider_gate",
                    "provider_name": provider.provider_name,
                },
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=None,
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )

    prompt_block = moderation_service.check_prompt(
        key_art_input=key_art_input,
        prompt_bundle=prompt_bundle,
    )
    if prompt_block is not None:
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=prompt_block,
            actor_subject_id=normalized_teacher_id,
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )

    try:
        reference_images = await _load_course_cover_reference_images(
            db,
            key_art_input=key_art_input,
        )
    except SpecialOfferDomainError as exc:
        logger.info(
            "special_offer_campaign_reference_manifest_failed",
            extra={
                "special_offer_id": normalized_special_offer_id,
                "generation_id": str(generation_id),
                "reason_code": exc.code,
                "reference_failure": exc.context,
            },
        )
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code=exc.code,
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={
                    "stage": "reference_image_loading",
                    "reference_failure": exc.context,
                },
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=None,
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
    logger.info(
        "special_offer_campaign_reference_manifest_loaded",
        extra={
            "special_offer_id": normalized_special_offer_id,
            "generation_id": str(generation_id),
            "reference_count": len(reference_images),
        },
    )

    try:
        provider_result = await provider.generate(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            reference_images=reference_images,
        )
    except SpecialOfferDomainError as exc:
        reason_code = _campaign_generation_error_code(exc.code)
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code=reason_code,
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={
                    "stage": "provider_generation",
                    "upstream_error_code": exc.code,
                },
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=None,
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
    except Exception:
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code="campaign_provider_failed",
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={"stage": "provider_generation"},
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=None,
        )
        logger.exception(
            "special_offer_key_art_provider_failed",
            extra={"special_offer_id": normalized_special_offer_id},
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )

    storage_write: SpecialOfferKeyArtStorageWrite
    try:
        storage_write = await persist_special_offer_key_art_source_bytes(
            special_offer_id=normalized_special_offer_id,
            generation_id=generation_id,
            source_art_input_hash=key_art_input.source_art_input_hash,
            media_asset_id=uuid4(),
            image_bytes=provider_result.image_bytes,
        )
        await _persist_generated_source_media(
            db,
            generation_id=generation_id,
            provider_result=provider_result,
            storage_write=storage_write,
        )
    except SpecialOfferDomainError:
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code="campaign_storage_failed",
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={"stage": "source_art_storage"},
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=provider_result.provider_generation_id,
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
    except Exception:
        await _fail_generation_with_moderation(
            db,
            generation_id=generation_id,
            moderation_result=SpecialOfferKeyArtModerationResult(
                moderation_status="error",
                reason_code="campaign_storage_failed",
                moderation_payload_hash=key_art_input.source_art_input_hash,
                metadata={"stage": "source_art_storage"},
            ),
            actor_subject_id=normalized_teacher_id,
            provider_generation_id=provider_result.provider_generation_id,
        )
        logger.exception(
            "special_offer_key_art_storage_failed",
            extra={"special_offer_id": normalized_special_offer_id},
        )
        return await get_special_offer_key_art_status(
            db,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )

    moderation_result = moderation_service.moderate_image(
        key_art_input=key_art_input,
        prompt_bundle=prompt_bundle,
        provider_result=provider_result,
    )
    await _insert_moderation_event(
        db,
        generation_id=generation_id,
        moderation_result=moderation_result,
        actor_subject_id=normalized_teacher_id,
    )
    logger.info(
        "special_offer_campaign_moderation_completed",
        extra={
            "special_offer_id": normalized_special_offer_id,
            "generation_id": str(generation_id),
            "moderation_status": moderation_result.moderation_status,
            "moderation_reason_code": moderation_result.reason_code,
        },
    )

    if moderation_result.approved:
        binding_succeeded = False
        try:
            await _try_auto_bind_generation(
                db,
                special_offer_id=normalized_special_offer_id,
                generation_id=generation_id,
                actor_subject_id=normalized_teacher_id,
            )
            binding_succeeded = True
        except SpecialOfferDomainError:
            logger.exception(
                "special_offer_key_art_auto_bind_failed",
                extra={"special_offer_id": normalized_special_offer_id},
            )
        if binding_succeeded and bool(compose_final_output):
            try:
                hybrid_output_result = await create_special_offer_hybrid_composite(
                    db,
                    special_offer_id=normalized_special_offer_id,
                    overwrite=bool(overwrite_final_output),
                )
            except SpecialOfferDomainError as exc:
                hybrid_output_error_code = exc.code
                logger.exception(
                    "special_offer_key_art_hybrid_output_failed",
                    extra={"special_offer_id": normalized_special_offer_id},
                )

    status = await get_special_offer_key_art_status(
        db,
        special_offer_id=normalized_special_offer_id,
        teacher_id=normalized_teacher_id,
    )
    if hybrid_output_result is not None:
        status["hybrid_output_status"] = "succeeded"
        status["hybrid_output"] = _hybrid_output_payload(hybrid_output_result)
    elif hybrid_output_error_code is not None:
        status["hybrid_output_status"] = "failed"
        status["hybrid_output_blocked_reason"] = hybrid_output_error_code
    elif bool(compose_final_output) and moderation_result.approved:
        status["hybrid_output_status"] = "not_created"
        status["hybrid_output_blocked_reason"] = status.get("blocked_reason")
    return status


async def get_special_offer_key_art_status(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(offer, normalized_teacher_id)

    async with _connection_scope(db) as conn:
        try:
            row = await key_art_repo.get_key_art_status(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc
    return _status_payload(row, special_offer_id=normalized_special_offer_id)


async def _insert_requested_generation(
    db: Any,
    *,
    generation_id: UUID,
    special_offer_id: str,
    source_art_input_hash: str,
    prompt_template_version: str,
    prompt_template_hash: str,
    key_art_input: Any,
    provider: SpecialOfferKeyArtProvider,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.insert_key_art_generation_requested(
                conn,
                generation_id=generation_id,
                special_offer_id=special_offer_id,
                source_art_profile=PERSISTED_SOURCE_ART_PROFILE,
                source_art_input_hash=source_art_input_hash,
                prompt_template_version=prompt_template_version,
                prompt_template_hash=prompt_template_hash,
                provider_name=provider.provider_name,
                provider_model=provider.provider_model,
                provider_model_version=provider.provider_model_version,
                metadata=_requested_generation_metadata(
                    provider=provider,
                    key_art_input=key_art_input,
                    prompt_template_version=prompt_template_version,
                    prompt_template_hash=prompt_template_hash,
                ),
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc


async def _persist_generated_source_media(
    db: Any,
    *,
    generation_id: UUID,
    provider_result: SpecialOfferKeyArtProviderResult,
    storage_write: SpecialOfferKeyArtStorageWrite,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.insert_key_art_source_media_asset(
                conn,
                storage_write=storage_write,
            )
            await finalize_special_offer_key_art_source_media_ready(
                conn,
                media_asset_id=storage_write.media_asset_id,
                original_object_path=storage_write.original_object_path,
                playback_object_path=storage_write.playback_object_path,
            )
            await key_art_repo.mark_key_art_generation_generated(
                conn,
                generation_id=generation_id,
                provider_generation_id=provider_result.provider_generation_id,
                source_media_asset_id=storage_write.media_asset_id,
                source_media_content_hash=storage_write.content_hash,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc
        except RuntimeError as exc:
            raise SpecialOfferDomainError(
                "key_art_generation_failed",
                status_code=409,
            ) from exc


async def _fail_generation_with_moderation(
    db: Any,
    *,
    generation_id: UUID,
    moderation_result: SpecialOfferKeyArtModerationResult,
    actor_subject_id: str,
    provider_generation_id: str | None = None,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.mark_key_art_generation_failed(
                conn,
                generation_id=generation_id,
                provider_generation_id=provider_generation_id,
            )
            await key_art_repo.insert_key_art_moderation_event(
                conn,
                generation_id=generation_id,
                moderation_status=moderation_result.moderation_status,
                moderation_reason_code=moderation_result.reason_code,
                moderation_provider=moderation_result.moderation_provider,
                moderation_provider_version=moderation_result.moderation_provider_version,
                moderation_payload_hash=moderation_result.moderation_payload_hash,
                actor_subject_id=actor_subject_id,
                metadata=moderation_result.metadata,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc
        except RuntimeError as exc:
            raise SpecialOfferDomainError(
                "key_art_generation_failed",
                status_code=409,
            ) from exc


async def _insert_moderation_event(
    db: Any,
    *,
    generation_id: UUID,
    moderation_result: SpecialOfferKeyArtModerationResult,
    actor_subject_id: str,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.insert_key_art_moderation_event(
                conn,
                generation_id=generation_id,
                moderation_status=moderation_result.moderation_status,
                moderation_reason_code=moderation_result.reason_code,
                moderation_provider=moderation_result.moderation_provider,
                moderation_provider_version=moderation_result.moderation_provider_version,
                moderation_payload_hash=moderation_result.moderation_payload_hash,
                actor_subject_id=actor_subject_id,
                metadata=moderation_result.metadata,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc


async def _try_auto_bind_generation(
    db: Any,
    *,
    special_offer_id: str,
    generation_id: UUID,
    actor_subject_id: str,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await key_art_repo.insert_key_art_binding_event(
                conn,
                special_offer_id=special_offer_id,
                generation_id=generation_id,
                binding_status="bound",
                actor_subject_id=actor_subject_id,
                reason_code="auto_approved",
                request_id=f"auto-bind:{generation_id}",
                metadata={"runtime": "auto_approved_key_art_binding"},
            )
        except PsycopgError as exc:
            raise _map_database_error(
                exc,
                fallback_code="key_art_binding_failed",
                fallback_status=409,
            ) from exc
        except RuntimeError as exc:
            raise SpecialOfferDomainError(
                "key_art_binding_failed",
                status_code=409,
            ) from exc


def _status_payload(
    row: dict[str, Any],
    *,
    special_offer_id: str,
) -> dict[str, Any]:
    generation_id = _optional_uuid(row.get("generation_id"))
    active_generation_id = _optional_uuid(row.get("active_source_art_generation_id"))
    moderation_status = _optional_text(row.get("moderation_status"))
    generation_status = _optional_text(row.get("generation_status"))
    moderation_reason_code = _optional_text(row.get("moderation_reason_code"))
    blocked_reason = _blocked_reason(
        generation_status=generation_status,
        moderation_status=moderation_status,
        moderation_reason_code=moderation_reason_code,
        active_generation_id=active_generation_id,
    )
    campaign_blocked_reason = _campaign_blocked_reason(
        blocked_reason=blocked_reason,
        generation_status=generation_status,
        moderation_status=moderation_status,
    )
    return {
        "special_offer_id": special_offer_id,
        "current_generation_id": generation_id,
        "generation_status": generation_status,
        "moderation_status": moderation_status,
        "moderation_reason_code": moderation_reason_code,
        "source_art_profile": _optional_text(row.get("source_art_profile")),
        "source_art_input_hash": _optional_text(row.get("source_art_input_hash")),
        "prompt_template_version": _optional_text(row.get("prompt_template_version")),
        "provider_name": _optional_text(row.get("provider_name")),
        "provider_model": _optional_text(row.get("provider_model")),
        "provider_model_version": _optional_text(row.get("provider_model_version")),
        "provider_generation_id": _optional_text(row.get("provider_generation_id")),
        "source_media_asset_id": _optional_uuid(row.get("source_media_asset_id")),
        "source_media_content_hash": _optional_text(
            row.get("source_media_content_hash")
        ),
        "active_source_art_generation_id": active_generation_id,
        "active_source_art_profile": _optional_text(
            row.get("active_source_art_profile")
        ),
        "active_source_art_input_hash": _optional_text(
            row.get("active_source_art_input_hash")
        ),
        "source_art_current": bool(
            generation_id is not None and active_generation_id == generation_id
        ),
        "blocked_reason": blocked_reason,
        "campaign_status": _campaign_status(
            generation_status=generation_status,
            blocked_reason=blocked_reason,
            source_art_current=bool(
                generation_id is not None and active_generation_id == generation_id
            ),
        ),
        "campaign_blocked_reason": campaign_blocked_reason,
    }


def _hybrid_output_payload(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "output_id": _optional_uuid(result.get("output_id")),
        "media_asset_id": _optional_uuid(result.get("media_asset_id")),
        "source_art_generation_id": _optional_uuid(
            result.get("source_art_generation_id")
        ),
        "compositor_version": _optional_text(result.get("compositor_version")),
        "output_width": result.get("output_width"),
        "output_height": result.get("output_height"),
        "aspect_ratio": result.get("aspect_ratio"),
        "attempt_id": _optional_uuid(result.get("attempt_id")),
        "status": _optional_text(result.get("status")),
        "source_count": result.get("source_count"),
        "overwrite_applied": bool(result.get("overwrite_applied")),
    }


def _campaign_provider_blocked_reason(
    provider: SpecialOfferKeyArtProvider,
) -> str | None:
    if str(provider.provider_name or "").strip() not in _REAL_CAMPAIGN_PROVIDER_NAMES:
        return "campaign_provider_not_enabled"
    capability_fn = getattr(provider, "campaign_capability", None)
    if not callable(capability_fn):
        return "campaign_provider_invalid_config"
    try:
        capability = capability_fn()
    except SpecialOfferDomainError as exc:
        return _campaign_generation_error_code(exc.code)
    if capability.workflow_type != OPENAI_CAMPAIGN_WORKFLOW_TYPE:
        return "campaign_provider_invalid_config"
    if capability.endpoint != OPENAI_CAMPAIGN_ENDPOINT:
        return "campaign_provider_invalid_config"
    if capability.model != OPENAI_CAMPAIGN_MODEL:
        return "campaign_model_unavailable"
    if not bool(capability.no_silent_fallback):
        return "campaign_provider_invalid_config"
    if not bool(capability.moderation_required):
        return "campaign_provider_invalid_config"
    return None


def _requested_generation_metadata(
    *,
    provider: SpecialOfferKeyArtProvider,
    key_art_input: Any,
    prompt_template_version: str,
    prompt_template_hash: str,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "runtime": "key_art_provider",
        "provider_name": provider.provider_name,
        "provider_model": provider.provider_model,
        "provider_model_version": provider.provider_model_version,
        "workflow_type": OPENAI_CAMPAIGN_WORKFLOW_TYPE,
        "prompt_template_version": prompt_template_version,
        "prompt_template_hash": prompt_template_hash,
        "source_art_input_hash": getattr(key_art_input, "source_art_input_hash", None),
        "moderation_required": True,
        "no_silent_fallback": True,
    }
    capability_fn = getattr(provider, "campaign_capability", None)
    if callable(capability_fn):
        try:
            capability = capability_fn()
        except SpecialOfferDomainError as exc:
            metadata["provider_capability_error"] = exc.code
        else:
            metadata["provider_capability"] = capability.metadata()
    metadata["reference_manifest"] = _input_reference_manifest_metadata(key_art_input)
    return metadata


def _input_reference_manifest_metadata(key_art_input: Any) -> dict[str, Any]:
    manifest = getattr(key_art_input, "payload", {}).get(
        "course_cover_reference_manifest",
        {},
    )
    raw_references = manifest.get("references") if isinstance(manifest, dict) else None
    references = [
        dict(item)
        for item in raw_references or []
        if isinstance(item, dict)
    ]
    normalized_references: list[dict[str, Any]] = []
    for item in references:
        content_hash = str(item.get("content_hash") or "").strip()
        playback_format = str(item.get("playback_format") or "").strip().lower()
        normalized_references.append(
            {
                "reference_id": str(item.get("reference_id") or "").strip(),
                "course_id": str(item.get("course_id") or "").strip(),
                "cover_media_asset_id": str(item.get("media_asset_id") or "").strip(),
                "content_hash": content_hash,
                "downloaded_byte_hash": content_hash,
                "downloaded_byte_hash_source": (
                    "ready_media_content_hash_verified_before_provider_call"
                ),
                "mime_type": _mime_type_for_playback_format(playback_format),
                "role": str(
                    item.get("reference_role") or "course_cover_visual_reference"
                ).strip(),
                "selection_position": item.get("selection_position"),
                "group_position": item.get("group_position"),
                "reference_fidelity_profile": (
                    "gpt-image-2.5-sunburst-default-high-fidelity"
                ),
            }
        )
    manifest_hash = hashlib.sha256(
        json.dumps(
            {
                "ordering": str(manifest.get("ordering") or "")
                if isinstance(manifest, dict)
                else "",
                "references": normalized_references,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return {
        "version": str(manifest.get("version") or "") if isinstance(manifest, dict) else "",
        "ordering": str(manifest.get("ordering") or "")
        if isinstance(manifest, dict)
        else "",
        "reference_count": len(normalized_references),
        "campaign_reference_manifest_hash": manifest_hash,
        "reference_fidelity_profile": "gpt-image-2.5-sunburst-default-high-fidelity",
        "references": normalized_references,
    }


async def _load_course_cover_reference_images(
    db: Any,
    *,
    key_art_input: Any,
) -> tuple[SpecialOfferKeyArtReferenceImage, ...]:
    reference_items = course_cover_reference_items(key_art_input)
    if not reference_items:
        raise SpecialOfferDomainError(
            "campaign_reference_missing",
            status_code=409,
        )

    media_rows = await _get_course_cover_reference_media_rows(
        db,
        media_asset_ids=[str(item.get("media_asset_id")) for item in reference_items],
    )
    media_rows_by_id = {str(row["id"]): dict(row) for row in media_rows}
    reference_images: list[SpecialOfferKeyArtReferenceImage] = []
    for item in reference_items:
        media_asset_id = _normalize_uuid(
            str(item.get("media_asset_id") or ""),
            code="campaign_reference_missing",
        )
        media_row = media_rows_by_id.get(media_asset_id)
        if media_row is None:
            raise SpecialOfferDomainError(
                "campaign_reference_missing",
                status_code=409,
            )
        _validate_course_cover_reference_row(media_row, manifest_item=item)
        playback_object_path = str(media_row.get("playback_object_path") or "").strip()
        image_bytes = await _download_course_cover_reference_bytes(
            playback_object_path=playback_object_path,
        )
        content_hash = str(item.get("content_hash") or "").strip()
        _validate_course_cover_reference_bytes(
            image_bytes,
            expected_content_hash=content_hash,
            manifest_item=item,
        )
        reference_images.append(
            SpecialOfferKeyArtReferenceImage(
                reference_id=str(item.get("reference_id") or "").strip(),
                course_id=str(item.get("course_id") or "").strip(),
                media_asset_id=media_asset_id,
                content_hash=content_hash,
                image_bytes=image_bytes,
                mime_type=_mime_type_for_playback_format(
                    str(media_row.get("playback_format") or "").strip()
                ),
            )
        )
    return tuple(reference_images)


async def _get_course_cover_reference_media_rows(
    db: Any,
    *,
    media_asset_ids: list[str],
) -> list[dict[str, Any]]:
    unique_media_asset_ids = list(dict.fromkeys(str(value) for value in media_asset_ids))
    query = """
        select
            ma.id,
            ma.playback_object_path,
            ma.playback_format,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state,
            ma.content_hash,
            ma.content_hash_algorithm
        from app.media_assets as ma
        where ma.id = any(%s::uuid[])
    """
    async with _connection_scope(db) as conn:
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (unique_media_asset_ids,))
                rows = await cur.fetchall()
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    normalized_rows = [dict(row) for row in (rows or [])]
    if len(normalized_rows) != len(unique_media_asset_ids):
        raise SpecialOfferDomainError(
            "campaign_reference_missing",
            status_code=409,
            context={
                "requirement": "media_asset_row",
                "expected_reference_count": len(unique_media_asset_ids),
                "actual_reference_count": len(normalized_rows),
            },
        )
    return normalized_rows


def _validate_course_cover_reference_row(
    row: dict[str, Any],
    *,
    manifest_item: dict[str, Any],
) -> None:
    context = _reference_failure_context(manifest_item, row)
    if str(row.get("media_type") or "").strip() != "image":
        raise SpecialOfferDomainError(
            "campaign_reference_missing",
            status_code=409,
            context={**context, "requirement": "media_type_image"},
        )
    if str(row.get("purpose") or "").strip() != "course_cover":
        raise SpecialOfferDomainError(
            "campaign_reference_missing",
            status_code=409,
            context={**context, "requirement": "purpose_course_cover"},
        )
    if str(row.get("state") or "").strip() != "ready":
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
            context={**context, "requirement": "state_ready"},
        )
    if not str(row.get("playback_object_path") or "").strip():
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
            context={**context, "requirement": "playback_object_path"},
        )
    row_content_hash = str(row.get("content_hash") or "").strip()
    manifest_content_hash = str(manifest_item.get("content_hash") or "").strip()
    if not row_content_hash or row_content_hash != manifest_content_hash:
        raise SpecialOfferDomainError(
            "campaign_reference_hash_missing",
            status_code=409,
            context={**context, "requirement": "content_hash_match"},
        )


def _validate_course_cover_reference_bytes(
    image_bytes: bytes,
    *,
    expected_content_hash: str,
    manifest_item: dict[str, Any],
) -> None:
    context = _reference_failure_context(manifest_item, {})
    if not image_bytes:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
            context={**context, "requirement": "source_bytes"},
        )
    actual_hash = hashlib.sha256(image_bytes).hexdigest()
    if actual_hash != expected_content_hash:
        raise SpecialOfferDomainError(
            "campaign_reference_hash_missing",
            status_code=409,
            context={**context, "requirement": "source_bytes_hash_match"},
        )


def _reference_failure_context(
    manifest_item: dict[str, Any],
    row: dict[str, Any],
) -> dict[str, Any]:
    return {
        "reference_id": str(manifest_item.get("reference_id") or "").strip() or None,
        "course_id": str(manifest_item.get("course_id") or "").strip() or None,
        "media_asset_id": str(
            row.get("id") or manifest_item.get("media_asset_id") or ""
        ).strip()
        or None,
    }


async def _download_course_cover_reference_bytes(*, playback_object_path: str) -> bytes:
    storage = get_storage_service(settings.media_public_bucket)
    try:
        signed = await storage.get_presigned_url(
            playback_object_path,
            ttl=max(60, int(settings.media_playback_url_ttl_seconds)),
            download=False,
        )
    except StorageObjectNotFoundError as exc:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
        ) from exc
    except StorageServiceError as exc:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
        ) from exc

    async with httpx.AsyncClient(
        timeout=storage_http_timeout(),
        limits=storage_http_limits(),
    ) as client:
        try:
            response = await client.get(signed.url)
        except httpx.HTTPError as exc:
            raise SpecialOfferDomainError(
                "campaign_reference_not_ready",
                status_code=409,
            ) from exc

    if response.status_code == 404:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
        )
    if response.status_code >= 400:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
        )
    if not response.content:
        raise SpecialOfferDomainError(
            "campaign_reference_not_ready",
            status_code=409,
        )
    return response.content


def _mime_type_for_playback_format(playback_format: str) -> str:
    normalized = str(playback_format or "").strip().lower()
    if normalized == "png":
        return "image/png"
    if normalized == "webp":
        return "image/webp"
    return "image/jpeg"


def _blocked_reason(
    *,
    generation_status: str | None,
    moderation_status: str | None,
    moderation_reason_code: str | None,
    active_generation_id: str | None,
) -> str | None:
    if generation_status is None:
        return "key_art_generation_not_available"
    if generation_status == "requested":
        return None
    if generation_status == "failed":
        if moderation_status == "blocked":
            return "key_art_prompt_blocked"
        return moderation_reason_code or "key_art_generation_failed"
    if moderation_status in {"rejected", "blocked"}:
        return "key_art_moderation_rejected"
    if moderation_status == "error":
        return moderation_reason_code or "key_art_generation_failed"
    if moderation_status != "approved":
        return "key_art_not_approved"
    if active_generation_id is None:
        return "key_art_binding_failed"
    return None


def _campaign_blocked_reason(
    *,
    blocked_reason: str | None,
    generation_status: str | None,
    moderation_status: str | None,
) -> str | None:
    if blocked_reason and blocked_reason.startswith("campaign_"):
        return blocked_reason
    if blocked_reason in {"provider_unavailable", "key_art_generation_failed"}:
        return "campaign_provider_failed"
    if blocked_reason in {
        "special_offer_source_invalid_media",
        "campaign_reference_missing",
    }:
        return "campaign_reference_missing"
    if blocked_reason in {
        "special_offer_source_not_ready",
        "campaign_reference_not_ready",
    }:
        return "campaign_reference_not_ready"
    if blocked_reason == "campaign_reference_hash_missing":
        return "campaign_reference_hash_missing"
    if blocked_reason == "campaign_reference_manifest_invalid":
        return "campaign_reference_manifest_invalid"
    if blocked_reason in {"key_art_prompt_blocked", "key_art_moderation_rejected"}:
        return "campaign_moderation_rejected"
    if blocked_reason == "key_art_binding_failed":
        return "campaign_binding_failed"
    if generation_status == "failed":
        return "campaign_provider_failed"
    if moderation_status in {"rejected", "blocked"}:
        return "campaign_moderation_rejected"
    return None


def _campaign_generation_error_code(error_code: Any) -> str:
    normalized = str(error_code or "").strip()
    if normalized in {
        "campaign_provider_invalid_config",
        "campaign_model_unavailable",
        "campaign_openai_auth_failed",
        "campaign_openai_edits_moderation_blocked",
        "campaign_openai_edits_unavailable",
        "campaign_reference_missing",
        "campaign_reference_not_ready",
        "campaign_reference_hash_missing",
        "campaign_reference_manifest_invalid",
    }:
        return normalized
    if normalized == "provider_unavailable":
        return "campaign_provider_failed"
    return "campaign_provider_failed"


def _campaign_status(
    *,
    generation_status: str | None,
    blocked_reason: str | None,
    source_art_current: bool,
) -> str:
    if _campaign_blocked_reason(
        blocked_reason=blocked_reason,
        generation_status=generation_status,
        moderation_status=None,
    ):
        return "failed"
    if source_art_current:
        return "source_ready"
    if generation_status is None:
        return "not_started"
    return "not_ready"


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


@asynccontextmanager
async def _write_transaction(db: Any) -> AsyncIterator[Any]:
    async with _connection_scope(db) as conn:
        try:
            yield conn
        except Exception:
            await conn.rollback()
            raise
        else:
            await conn.commit()


def _ensure_offer_owner(offer: Any, teacher_id: str) -> None:
    if str(getattr(offer, "teacher_id", "") or "").strip() != teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)


def _ensure_offer_not_archived(offer: Any) -> None:
    if str(getattr(offer, "lifecycle_status", "") or "").strip().lower() == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)


def _normalize_uuid(value: UUID | str, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _optional_uuid(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError):
        return None


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _map_database_error(
    exc: PsycopgError,
    *,
    fallback_code: str = "special_offer_domain_unavailable",
    fallback_status: int = 503,
) -> SpecialOfferDomainError:
    if isinstance(exc, (psycopg_errors.UndefinedTable, psycopg_errors.UndefinedColumn)):
        return SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if isinstance(
        exc,
        (
            psycopg_errors.CheckViolation,
            psycopg_errors.ForeignKeyViolation,
            psycopg_errors.NotNullViolation,
            psycopg_errors.UniqueViolation,
        ),
    ):
        return SpecialOfferDomainError(fallback_code, status_code=fallback_status)
    return SpecialOfferDomainError(fallback_code, status_code=fallback_status)


__all__ = [
    "generate_special_offer_key_art_source",
    "get_special_offer_key_art_status",
]
