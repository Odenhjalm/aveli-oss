from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator
from uuid import UUID, uuid4

from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors

from ..repositories import (
    special_offer_package_description_repository as package_description_repo,
)
from .special_offer_package_description_input_service import (
    PACKAGE_DESCRIPTION_PROFILE,
    RUNTIME_LANGUAGE,
    SpecialOfferPackageDescriptionInput,
    build_special_offer_package_description_input,
)
from .special_offer_package_description_moderation_service import (
    FakeSpecialOfferPackageDescriptionModerationService,
    SpecialOfferPackageDescriptionModerationResult,
)
from .special_offer_package_description_prompt_service import (
    build_special_offer_package_description_prompt,
)
from .special_offer_package_description_provider import (
    SpecialOfferPackageDescriptionProvider,
    SpecialOfferPackageDescriptionProviderResult,
    build_configured_special_offer_package_description_provider,
)
from .special_offers_service import (
    SpecialOfferDomainError,
    get_offer,
    require_prepare_product_title,
)


from .education_package_copy_service import narrative_is_valid


_WHITESPACE_RE = re.compile(r"\s+")
_INLINE_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_ANY_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_MIN_GENERATED_TEXT_LENGTH = 80
_MAX_GENERATED_TEXT_LENGTH = 4000
_MAX_REQUEST_ID_LENGTH = 128
_MAX_TEACHER_DESCRIPTION_GUIDANCE_LENGTH = 500


@dataclass(frozen=True, slots=True)
class SpecialOfferPackageDescriptionRuntimeProjection:
    package_description: str
    lineage: dict[str, Any]


async def generate_special_offer_package_description(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    actor_subject_id: UUID | str | None = None,
    provider: SpecialOfferPackageDescriptionProvider | None = None,
    moderation_service: FakeSpecialOfferPackageDescriptionModerationService | None = None,
    bind_current: bool = False,
    parent_generation_id: UUID | str | None = None,
    request_id: str | None = None,
    teacher_description_guidance: str | None = None,
    regenerate: bool = False,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_actor_subject_id = _normalize_uuid(
        actor_subject_id or normalized_teacher_id,
        code="package_description_invalid_actor_subject_id",
    )
    normalized_parent_generation_id = (
        _normalize_uuid(
            parent_generation_id,
            code="package_description_invalid_parent_generation_id",
        )
        if parent_generation_id is not None
        else None
    )
    normalized_request_id = _normalize_request_id(request_id)
    normalized_guidance = _normalize_teacher_description_guidance(
        teacher_description_guidance
    )
    provider = provider or build_configured_special_offer_package_description_provider()
    moderation_service = (
        moderation_service or FakeSpecialOfferPackageDescriptionModerationService()
    )

    offer = await get_offer(db, normalized_special_offer_id)
    if str(offer.teacher_id) != normalized_teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)
    if str(offer.lifecycle_status or "").strip().lower() == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)
    require_prepare_product_title(getattr(offer, "product_title", None))

    if normalized_request_id is not None:
        async with _connection_scope(db) as conn:
            try:
                existing_generation = (
                    await package_description_repo.get_package_description_generation_by_request_id(
                        conn,
                        special_offer_id=normalized_special_offer_id,
                        request_id=normalized_request_id,
                    )
                )
            except PsycopgError as exc:
                raise _map_database_error(exc) from exc
        if existing_generation is not None:
            result = _generation_result_from_row(existing_generation)
            if not bind_current and result["moderation_status"] == "approved":
                result["suggestion"] = existing_generation["generated_text"]
            return result

    package_input = await build_special_offer_package_description_input(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    if bool(regenerate) and normalized_parent_generation_id is None:
        current_projection = await read_current_package_description_projection(
            db,
            special_offer_id=normalized_special_offer_id,
        )
        if current_projection is not None:
            parent_generation_id_text = str(
                current_projection.lineage.get("generation_id") or ""
            ).strip()
            if parent_generation_id_text:
                normalized_parent_generation_id = _normalize_uuid(
                    parent_generation_id_text,
                    code="package_description_invalid_parent_generation_id",
                )

    prompt_bundle = build_special_offer_package_description_prompt(
        package_input,
        teacher_description_guidance=normalized_guidance,
    )
    provider_result = await provider.generate(
        package_input=package_input,
        prompt_bundle=prompt_bundle,
    )
    generated_text = _normalize_generated_text(provider_result.generated_text)
    if not narrative_is_valid(generated_text, package_input.payload.get("education_facts") or {}):
        raise SpecialOfferDomainError("education_package_copy_conflict", status_code=409)
    generated_text_hash = _hash_generated_text(generated_text)
    generation_id = uuid4()
    normalized_provider_result = SpecialOfferPackageDescriptionProviderResult(
        generated_text=generated_text,
        provider_name=provider_result.provider_name,
        provider_model=provider_result.provider_model,
        provider_model_version=provider_result.provider_model_version,
        provider_generation_id=provider_result.provider_generation_id,
        metadata=provider_result.metadata,
    )
    moderation_result = moderation_service.moderate_text(
        package_input=package_input,
        prompt_bundle=prompt_bundle,
        provider_result=normalized_provider_result,
        generated_text_hash=generated_text_hash,
    )

    await _insert_generation_and_moderation(
        db,
        generation_id=generation_id,
        special_offer_id=normalized_special_offer_id,
        actor_subject_id=normalized_actor_subject_id,
        package_input=package_input,
        prompt_template_version=prompt_bundle.template_version,
        prompt_template_hash=prompt_bundle.template_hash,
        provider_result=normalized_provider_result,
        generated_text=generated_text,
        generated_text_hash=generated_text_hash,
        moderation_result=moderation_result,
        parent_generation_id=normalized_parent_generation_id,
        request_id=normalized_request_id,
        teacher_description_guidance=normalized_guidance,
    )

    bound_current = False
    if moderation_result.approved and bool(bind_current):
        await bind_current_package_description_generation(
            db,
            special_offer_id=normalized_special_offer_id,
            generation_id=generation_id,
            actor_subject_id=normalized_actor_subject_id,
            request_id=normalized_request_id
            or f"package-description-bind:{generation_id}",
            reason_code="explicit_approved_current_binding",
        )
        bound_current = True

    return {
        "special_offer_id": normalized_special_offer_id,
        "generation_id": str(generation_id),
        "description_profile": PACKAGE_DESCRIPTION_PROFILE,
        "runtime_language": RUNTIME_LANGUAGE,
        "input_hash": package_input.input_hash,
        "prompt_template_version": prompt_bundle.template_version,
        "prompt_template_hash": prompt_bundle.template_hash,
        "generated_text_hash": generated_text_hash,
        "moderation_status": moderation_result.moderation_status,
        "moderation_reason_code": moderation_result.reason_code,
        "current_binding_applied": bound_current,
        **({"suggestion": generated_text} if not bind_current and moderation_result.approved else {}),
        "request_id": normalized_request_id,
        "teacher_description_guidance_hash": (
            _hash_teacher_description_guidance(normalized_guidance)
            if normalized_guidance is not None
            else None
        ),
        "parent_generation_id": normalized_parent_generation_id,
        "provider_name": provider_result.provider_name,
        "provider_model": provider_result.provider_model,
        "provider_model_version": provider_result.provider_model_version,
        "provider_generation_id": provider_result.provider_generation_id,
    }


TEACHER_MANUAL_PROVIDER_NAME = "teacher"
TEACHER_MANUAL_PROVIDER_MODEL = "manual_edit"
TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION = "teacher_manual_v1"
# Supply a deterministic hash for handwritten text with no prompt.
TEACHER_MANUAL_PROMPT_TEMPLATE_HASH = hashlib.sha256(
    TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION.encode("utf-8")
).hexdigest()


async def write_manual_special_offer_package_description(
    db: Any,
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    package_description: str,
    actor_subject_id: UUID | str | None = None,
    moderation_service: FakeSpecialOfferPackageDescriptionModerationService | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_actor_subject_id = _normalize_uuid(
        actor_subject_id or normalized_teacher_id,
        code="package_description_invalid_actor_subject_id",
    )
    normalized_request_id = _normalize_request_id(request_id)
    moderation_service = (
        moderation_service or FakeSpecialOfferPackageDescriptionModerationService()
    )

    offer = await get_offer(db, normalized_special_offer_id)
    if str(offer.teacher_id) != normalized_teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)
    if str(offer.lifecycle_status or "").strip().lower() == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)
    require_prepare_product_title(getattr(offer, "product_title", None))

    if normalized_request_id is not None:
        async with _connection_scope(db) as conn:
            try:
                existing_generation = (
                    await package_description_repo.get_package_description_generation_by_request_id(
                        conn,
                        special_offer_id=normalized_special_offer_id,
                        request_id=normalized_request_id,
                    )
                )
            except PsycopgError as exc:
                raise _map_database_error(exc) from exc
        if existing_generation is not None:
            return _generation_result_from_row(existing_generation)

    # Check the database length limits here to provide a useful error.
    generated_text = _normalize_generated_text(package_description)

    package_input = await build_special_offer_package_description_input(
        db,
        special_offer_id=normalized_special_offer_id,
    )

    # Preserve the link to the source text when rewriting a description.
    parent_generation_id: str | None = None
    current_projection = await read_current_package_description_projection(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    if current_projection is not None:
        candidate = str(
            current_projection.lineage.get("generation_id") or ""
        ).strip()
        if candidate:
            parent_generation_id = _normalize_uuid(
                candidate,
                code="package_description_invalid_parent_generation_id",
            )

    if not narrative_is_valid(generated_text, package_input.payload.get("education_facts") or {}):
        raise SpecialOfferDomainError("education_package_copy_conflict", status_code=409)
    generated_text_hash = _hash_generated_text(generated_text)
    generation_id = uuid4()
    provider_result = SpecialOfferPackageDescriptionProviderResult(
        generated_text=generated_text,
        provider_name=TEACHER_MANUAL_PROVIDER_NAME,
        provider_model=TEACHER_MANUAL_PROVIDER_MODEL,
        provider_model_version=None,
        provider_generation_id=f"{TEACHER_MANUAL_PROVIDER_NAME}:{generation_id}",
        metadata={
            "source": "teacher_manual",
            "written_by_subject_id": normalized_actor_subject_id,
        },
    )
    prompt_bundle = _teacher_manual_prompt_bundle()
    moderation_result = moderation_service.moderate_text(
        package_input=package_input,
        prompt_bundle=prompt_bundle,
        provider_result=provider_result,
        generated_text_hash=generated_text_hash,
    )

    await _insert_generation_and_moderation(
        db,
        generation_id=generation_id,
        special_offer_id=normalized_special_offer_id,
        actor_subject_id=normalized_actor_subject_id,
        package_input=package_input,
        prompt_template_version=TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=TEACHER_MANUAL_PROMPT_TEMPLATE_HASH,
        provider_result=provider_result,
        generated_text=generated_text,
        generated_text_hash=generated_text_hash,
        moderation_result=moderation_result,
        parent_generation_id=parent_generation_id,
        request_id=normalized_request_id,
        teacher_description_guidance=None,
    )

    bound_current = False
    if moderation_result.approved:
        await bind_current_package_description_generation(
            db,
            special_offer_id=normalized_special_offer_id,
            generation_id=generation_id,
            actor_subject_id=normalized_actor_subject_id,
            request_id=normalized_request_id
            or f"package-description-manual-bind:{generation_id}",
            reason_code="teacher_manual_description_binding",
        )
        bound_current = True

    return {
        "special_offer_id": normalized_special_offer_id,
        "generation_id": str(generation_id),
        "description_profile": PACKAGE_DESCRIPTION_PROFILE,
        "runtime_language": RUNTIME_LANGUAGE,
        "input_hash": package_input.input_hash,
        "prompt_template_version": TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION,
        "prompt_template_hash": TEACHER_MANUAL_PROMPT_TEMPLATE_HASH,
        "generated_text_hash": generated_text_hash,
        "moderation_status": moderation_result.moderation_status,
        "moderation_reason_code": moderation_result.reason_code,
        "current_binding_applied": bound_current,
        "request_id": normalized_request_id,
        "teacher_description_guidance_hash": None,
        "parent_generation_id": parent_generation_id,
        "provider_name": provider_result.provider_name,
        "provider_model": provider_result.provider_model,
        "provider_model_version": provider_result.provider_model_version,
        "provider_generation_id": provider_result.provider_generation_id,
    }


def _teacher_manual_prompt_bundle() -> Any:
    """Supply the moderation input required for text with no prompt."""
    from .special_offer_package_description_prompt_service import (
        SpecialOfferPackageDescriptionPromptBundle,
    )

    return SpecialOfferPackageDescriptionPromptBundle(
        template_version=TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION,
        template_hash=TEACHER_MANUAL_PROMPT_TEMPLATE_HASH,
        prompt_text="Läraren skrev texten själv. Ingen prompt användes.",
    )


async def bind_current_package_description_generation(
    db: Any,
    *,
    special_offer_id: UUID | str,
    generation_id: UUID | str,
    actor_subject_id: UUID | str | None = None,
    reason_code: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_generation_id = _normalize_uuid(
        generation_id,
        code="package_description_invalid_generation_id",
    )
    normalized_actor_subject_id = (
        _normalize_uuid(
            actor_subject_id,
            code="package_description_invalid_actor_subject_id",
        )
        if actor_subject_id is not None
        else None
    )
    async with _write_transaction(db) as conn:
        try:
            return await package_description_repo.insert_package_description_binding_event(
                conn,
                special_offer_id=normalized_special_offer_id,
                generation_id=normalized_generation_id,
                binding_status="bound",
                actor_subject_id=normalized_actor_subject_id,
                reason_code=reason_code,
                request_id=request_id,
                metadata={"runtime": "explicit_package_description_binding"},
            )
        except PsycopgError as exc:
            raise _map_database_error(
                exc,
                fallback_code="package_description_binding_failed",
                fallback_status=409,
            ) from exc


async def read_current_package_description_projection(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> SpecialOfferPackageDescriptionRuntimeProjection | None:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    async with _connection_scope(db) as conn:
        try:
            binding = (
                await package_description_repo.get_current_package_description_binding(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                )
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc
        if binding is None:
            return None
        current_input = await build_special_offer_package_description_input(
            conn,
            special_offer_id=normalized_special_offer_id,
        )

    if str(binding.get("runtime_language") or "").strip() != RUNTIME_LANGUAGE:
        return None
    if str(binding.get("input_hash") or "").strip() != current_input.input_hash:
        return None
    if str(binding.get("moderation_status") or "").strip() != "approved":
        return None
    generated_text = _normalize_generated_text(binding.get("generated_text"))
    if not narrative_is_valid(generated_text, current_input.payload.get("education_facts") or {}):
        return None
    generated_text_hash = _hash_generated_text(generated_text)
    if str(binding.get("generated_text_hash") or "").strip() != generated_text_hash:
        return None
    return SpecialOfferPackageDescriptionRuntimeProjection(
        package_description=generated_text,
        lineage={
            "generation_id": str(binding.get("generation_id") or ""),
            "description_profile": str(binding.get("description_profile") or ""),
            "runtime_language": RUNTIME_LANGUAGE,
            "input_hash": current_input.input_hash,
            "prompt_template_version": str(
                binding.get("prompt_template_version") or ""
            ),
            "prompt_template_hash": str(binding.get("prompt_template_hash") or ""),
            "generated_text_hash": generated_text_hash,
            "moderation_status": "approved",
            "current": True,
        },
    )


async def _insert_generation_and_moderation(
    db: Any,
    *,
    generation_id: UUID,
    special_offer_id: str,
    actor_subject_id: str,
    package_input: SpecialOfferPackageDescriptionInput,
    prompt_template_version: str,
    prompt_template_hash: str,
    provider_result: SpecialOfferPackageDescriptionProviderResult,
    generated_text: str,
    generated_text_hash: str,
    moderation_result: SpecialOfferPackageDescriptionModerationResult,
    parent_generation_id: str | None,
    request_id: str | None,
    teacher_description_guidance: str | None,
) -> None:
    async with _write_transaction(db) as conn:
        try:
            await package_description_repo.insert_package_description_generation(
                conn,
                generation_id=generation_id,
                special_offer_id=special_offer_id,
                description_profile=PACKAGE_DESCRIPTION_PROFILE,
                runtime_language=RUNTIME_LANGUAGE,
                input_hash=package_input.input_hash,
                input_payload=package_input.payload,
                prompt_template_version=prompt_template_version,
                prompt_template_hash=prompt_template_hash,
                provider_name=provider_result.provider_name,
                provider_model=provider_result.provider_model,
                provider_model_version=provider_result.provider_model_version,
                provider_generation_id=provider_result.provider_generation_id,
                generated_text=generated_text,
                generated_text_hash=generated_text_hash,
                parent_generation_id=parent_generation_id,
                created_by_subject_id=actor_subject_id,
                request_id=request_id,
                metadata={
                    "runtime": "package_description_provider",
                    "provider_metadata": provider_result.metadata,
                    "moderation_required": True,
                    "frontend_synthesis_allowed": False,
                    "live_runtime_generation_allowed": False,
                    "teacher_description_guidance": teacher_description_guidance,
                    "teacher_description_guidance_hash": (
                        _hash_teacher_description_guidance(
                            teacher_description_guidance
                        )
                        if teacher_description_guidance is not None
                        else None
                    ),
                },
            )
            await package_description_repo.insert_package_description_moderation_event(
                conn,
                generation_id=generation_id,
                moderation_status=moderation_result.moderation_status,
                moderation_reason_code=moderation_result.reason_code,
                moderation_provider=moderation_result.moderation_provider,
                moderation_provider_version=(
                    moderation_result.moderation_provider_version
                ),
                moderation_payload_hash=moderation_result.moderation_payload_hash,
                actor_subject_id=actor_subject_id,
                metadata=moderation_result.metadata,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc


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
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        # A caller-owned transaction (including catalogue cutover) must remain
        # atomic with this generation and binding. Never commit its prefix.
        async with db.transaction():
            yield db
        return
    async with _connection_scope(db) as conn:
        try:
            yield conn
        except Exception:
            await conn.rollback()
            raise
        else:
            await conn.commit()


def _normalize_uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _normalize_generated_text(value: Any) -> str:
    if not isinstance(value, str):
        raise SpecialOfferDomainError(
            "package_description_invalid_generated_text",
            status_code=400,
        )
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _INLINE_CONTROL_CHAR_RE.sub(" ", normalized)
    paragraphs = [
        _WHITESPACE_RE.sub(" ", paragraph).strip()
        for paragraph in normalized.split("\n")
    ]
    normalized = "\n\n".join(paragraph for paragraph in paragraphs if paragraph)
    if (
        len(normalized) < _MIN_GENERATED_TEXT_LENGTH
        or len(normalized) > _MAX_GENERATED_TEXT_LENGTH
    ):
        raise SpecialOfferDomainError(
            "package_description_invalid_generated_text",
            status_code=400,
        )
    return normalized


def _normalize_request_id(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SpecialOfferDomainError(
            "package_description_invalid_request_id",
            status_code=400,
        )
    normalized = _WHITESPACE_RE.sub(" ", value).strip()
    if (
        not normalized
        or len(normalized) > _MAX_REQUEST_ID_LENGTH
        or _ANY_CONTROL_CHAR_RE.search(value)
    ):
        raise SpecialOfferDomainError(
            "package_description_invalid_request_id",
            status_code=400,
        )
    return normalized


def _normalize_teacher_description_guidance(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SpecialOfferDomainError(
            "package_description_invalid_teacher_guidance",
            status_code=400,
        )
    normalized = _WHITESPACE_RE.sub(" ", value).strip()
    if not normalized:
        return None
    if (
        len(normalized) > _MAX_TEACHER_DESCRIPTION_GUIDANCE_LENGTH
        or _ANY_CONTROL_CHAR_RE.search(value)
    ):
        raise SpecialOfferDomainError(
            "package_description_invalid_teacher_guidance",
            status_code=400,
        )
    return normalized


def _hash_generated_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash_teacher_description_guidance(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _generation_result_from_row(row: dict[str, Any]) -> dict[str, Any]:
    raw_metadata = row.get("metadata")
    metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
    return {
        "special_offer_id": str(row.get("special_offer_id") or ""),
        "generation_id": str(row.get("id") or row.get("generation_id") or ""),
        "description_profile": str(row.get("description_profile") or ""),
        "runtime_language": str(row.get("runtime_language") or ""),
        "input_hash": str(row.get("input_hash") or ""),
        "prompt_template_version": str(row.get("prompt_template_version") or ""),
        "prompt_template_hash": str(row.get("prompt_template_hash") or ""),
        "generated_text_hash": str(row.get("generated_text_hash") or ""),
        "moderation_status": str(row.get("moderation_status") or ""),
        "moderation_reason_code": row.get("moderation_reason_code"),
        "current_binding_applied": bool(row.get("current_binding_applied")),
        "request_id": row.get("request_id"),
        "teacher_description_guidance_hash": metadata.get(
            "teacher_description_guidance_hash"
        ),
        "parent_generation_id": (
            str(row.get("parent_generation_id"))
            if row.get("parent_generation_id") is not None
            else None
        ),
        "provider_name": str(row.get("provider_name") or ""),
        "provider_model": str(row.get("provider_model") or ""),
        "provider_model_version": row.get("provider_model_version"),
        "provider_generation_id": str(row.get("provider_generation_id") or ""),
        "idempotent_replay": True,
    }


def _map_database_error(
    exc: PsycopgError,
    *,
    fallback_code: str = "package_description_persistence_failed",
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
    "SpecialOfferPackageDescriptionRuntimeProjection",
    "bind_current_package_description_generation",
    "generate_special_offer_package_description",
    "read_current_package_description_projection",
]
