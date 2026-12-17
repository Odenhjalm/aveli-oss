from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
import re
from typing import Any, AsyncIterator, Mapping
from uuid import UUID

from ..repositories import (
    special_offer_package_description_repository as package_description_repo,
)
from .special_offer_package_description_input_service import (
    build_special_offer_package_description_input,
    PACKAGE_DESCRIPTION_PROFILE,
    RUNTIME_LANGUAGE,
)
from .special_offer_package_description_moderation_service import (
    DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION,
    FakeSpecialOfferPackageDescriptionModerationService,
    SpecialOfferPackageDescriptionModerationResult,
)
from .special_offers_service import (
    SpecialOfferDomainError,
    normalize_product_surface_field,
)


from .education_package_copy_service import copy_facts, narrative_is_valid


DIRECT_DESCRIPTION_NORMALIZATION_VERSION = "special_offer_product_surface_v1"

_INLINE_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")
_MIN_SELECTED_TEXT_LENGTH = 80
_MAX_SELECTED_TEXT_LENGTH = 4000


@dataclass(frozen=True, slots=True)
class UsableSpecialOfferPackageDescription:
    usable: bool
    package_description: str | None = None
    text_hash: str | None = None
    source_kind: str | None = None
    failure_reason: str | None = None
    generation_id: str | None = None
    binding_event_id: str | None = None
    moderation_event_id: str | None = None
    generation_input_hash: str | None = None
    generation_context_stale: bool = False
    advisory_codes: tuple[str, ...] = ()
    education_facts: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class DirectProductDescriptionModerationDecision:
    normalized_text: str
    normalized_text_hash: str
    moderation: SpecialOfferPackageDescriptionModerationResult

    @property
    def approved(self) -> bool:
        return self.moderation.approved


def normalize_selected_package_description(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid selected package description")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _INLINE_CONTROL_CHAR_RE.sub(" ", normalized)
    paragraphs = [
        _WHITESPACE_RE.sub(" ", paragraph).strip()
        for paragraph in normalized.split("\n")
    ]
    normalized = "\n\n".join(paragraph for paragraph in paragraphs if paragraph)
    if not _MIN_SELECTED_TEXT_LENGTH <= len(normalized) <= _MAX_SELECTED_TEXT_LENGTH:
        raise ValueError("invalid selected package description")
    return normalized


def hash_normalized_package_description(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_direct_product_description(value: Any) -> str | None:
    return normalize_product_surface_field("product_description", value)


def moderate_direct_product_description_candidate(
    value: Any,
    *,
    moderation_service: FakeSpecialOfferPackageDescriptionModerationService
    | None = None,
) -> DirectProductDescriptionModerationDecision | None:
    normalized_text = normalize_direct_product_description(value)
    if normalized_text is None:
        return None
    text_hash = hash_normalized_package_description(normalized_text)
    moderator = moderation_service or FakeSpecialOfferPackageDescriptionModerationService()
    moderation = moderator.moderate_direct_text(
        normalized_text=normalized_text,
        normalized_text_hash=text_hash,
    )
    return DirectProductDescriptionModerationDecision(
        normalized_text=normalized_text,
        normalized_text_hash=text_hash,
        moderation=moderation,
    )


async def append_direct_product_description_moderation_evidence(
    conn: Any,
    *,
    special_offer_id: UUID | str,
    actor_subject_id: UUID | str,
    decision: DirectProductDescriptionModerationDecision,
    request_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    moderation = decision.moderation
    return await package_description_repo.insert_direct_product_description_moderation_event(
        conn,
        special_offer_id=special_offer_id,
        normalized_text=decision.normalized_text,
        normalized_text_hash=decision.normalized_text_hash,
        normalization_version=DIRECT_DESCRIPTION_NORMALIZATION_VERSION,
        moderation_policy_version=DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION,
        moderation_status=moderation.moderation_status,
        moderation_reason_code=moderation.reason_code,
        moderation_provider=moderation.moderation_provider,
        moderation_provider_version=moderation.moderation_provider_version,
        moderation_payload_hash=moderation.moderation_payload_hash,
        actor_subject_id=actor_subject_id,
        request_id=request_id,
        metadata={
            "runtime": "direct_product_description_save",
            "content_generator_called": False,
            **dict(moderation.metadata),
            **dict(metadata or {}),
        },
    )


async def resolve_usable_special_offer_package_description(
    db: Any,
    *,
    special_offer_id: UUID | str,
    expected_generation_input_hash: str | None = None,
) -> UsableSpecialOfferPackageDescription:
    """Resolve current usable teacher-owned package text without side effects.

    Selected manual and provider-authored text have identical authorization
    requirements.  Their original generation context is retained only as an
    advisory.  Direct product text is a fallback only when an exact-hash,
    current moderation event approves the exact persisted value.
    """

    normalized_offer_id = _normalize_uuid(special_offer_id)
    async with _connection_scope(db) as conn:
        selected = await package_description_repo.get_selected_package_description_evidence(
            conn,
            special_offer_id=normalized_offer_id,
        )
        if selected and selected.get("terms_version") == "education_package_v3":
            current_input = await build_special_offer_package_description_input(conn, special_offer_id=normalized_offer_id)
            expected_generation_input_hash = current_input.input_hash
        selected_result = _resolve_selected(
            selected,
            special_offer_id=normalized_offer_id,
            expected_generation_input_hash=expected_generation_input_hash,
        )
        if selected_result is not None and selected_result.usable:
            return selected_result

        direct = await package_description_repo.get_direct_product_description_evidence(
            conn,
            special_offer_id=normalized_offer_id,
        )

    direct_result = _resolve_direct(direct, special_offer_id=normalized_offer_id)
    if direct_result.usable:
        return direct_result
    if selected_result is not None and selected_result.failure_reason not in {
        "special_offer_package_description_missing",
        "special_offer_package_description_unbound",
    }:
        return selected_result
    if direct_result.failure_reason != "special_offer_package_description_missing":
        return direct_result
    if selected_result is not None:
        return selected_result
    return direct_result


def _resolve_selected(
    evidence: dict[str, Any] | None,
    *,
    special_offer_id: str,
    expected_generation_input_hash: str | None,
) -> UsableSpecialOfferPackageDescription | None:
    if evidence is None:
        return None
    if _text(evidence.get("special_offer_id")) != special_offer_id:
        return _unusable("special_offer_package_description_integrity_mismatch")
    if _lower(evidence.get("binding_status")) == "unbound":
        return _unusable("special_offer_package_description_unbound")
    if _lower(evidence.get("binding_status")) != "bound":
        return _unusable("special_offer_package_description_invalid")
    if _text(evidence.get("generation_special_offer_id")) != special_offer_id:
        return _unusable("special_offer_package_description_integrity_mismatch")
    generation_id = _uuid_text(evidence.get("generation_id"))
    binding_event_id = _uuid_text(evidence.get("binding_event_id"))
    moderation_event_id = _uuid_text(evidence.get("moderation_event_id"))
    if not generation_id or not binding_event_id or not moderation_event_id:
        return _unusable("special_offer_package_description_invalid")
    if _text(evidence.get("description_profile")) not in {
        "",
        build_special_offer_package_description_input,
    PACKAGE_DESCRIPTION_PROFILE,
    }:
        return _unusable("special_offer_package_description_invalid")
    if _text(evidence.get("runtime_language")) != RUNTIME_LANGUAGE:
        return _unusable("special_offer_package_description_invalid")
    moderation_status = _lower(evidence.get("moderation_status"))
    if moderation_status in {"rejected", "blocked"}:
        return _unusable("special_offer_package_description_moderation_rejected")
    if moderation_status != "approved":
        return _unusable("special_offer_package_description_invalid")
    try:
        normalized_text = normalize_selected_package_description(
            evidence.get("generated_text")
        )
    except ValueError:
        return _unusable("special_offer_package_description_invalid")
    text_hash = hash_normalized_package_description(normalized_text)
    if _lower(evidence.get("generated_text_hash")) != text_hash:
        return _unusable("special_offer_package_description_integrity_mismatch")
    input_hash = _lower(evidence.get("input_hash")) or None
    expected_hash = _lower(expected_generation_input_hash) or None
    stale = bool(expected_hash is not None and input_hash != expected_hash)
    if evidence.get("terms_version") == "education_package_v3":
        if not expected_hash or stale:
            return _unusable("package_description_not_current")
        if not narrative_is_valid(normalized_text, copy_facts(evidence)):
            return _unusable("education_package_copy_conflict")
    provider_name = _lower(evidence.get("provider_name"))
    provider_model = _lower(evidence.get("provider_model"))
    source_kind = (
        "selected_manual"
        if provider_name == "teacher" and provider_model == "manual_edit"
        else "selected_generated"
    )
    return UsableSpecialOfferPackageDescription(
        usable=True,
        education_facts=copy_facts(evidence) or None,
        package_description=normalized_text,
        text_hash=text_hash,
        source_kind=source_kind,
        generation_id=generation_id,
        binding_event_id=binding_event_id,
        moderation_event_id=moderation_event_id,
        generation_input_hash=input_hash,
        generation_context_stale=stale,
        advisory_codes=("generation_context_stale",) if stale else (),
    )


def _resolve_direct(
    evidence: dict[str, Any] | None,
    *,
    special_offer_id: str,
) -> UsableSpecialOfferPackageDescription:
    if evidence is None:
        return _unusable("special_offer_package_description_missing")
    if _text(evidence.get("special_offer_id")) != special_offer_id:
        return _unusable("special_offer_package_description_integrity_mismatch")
    try:
        normalized_text = normalize_direct_product_description(
            evidence.get("product_description")
        )
    except SpecialOfferDomainError:
        return _unusable("special_offer_package_description_invalid")
    if normalized_text is None:
        return _unusable("special_offer_package_description_missing")
    moderation_event_id = _uuid_text(evidence.get("moderation_event_id"))
    if moderation_event_id is None:
        return _unusable("special_offer_package_description_direct_moderation_missing")
    if _text(evidence.get("normalization_version")) != (
        DIRECT_DESCRIPTION_NORMALIZATION_VERSION
    ):
        return _unusable("special_offer_package_description_invalid")
    if _text(evidence.get("normalized_text")) != normalized_text:
        return _unusable("special_offer_package_description_integrity_mismatch")
    text_hash = hash_normalized_package_description(normalized_text)
    if _lower(evidence.get("normalized_text_hash")) != text_hash:
        return _unusable("special_offer_package_description_integrity_mismatch")
    moderation_status = _lower(evidence.get("moderation_status"))
    if moderation_status in {"rejected", "blocked"}:
        return _unusable("special_offer_package_description_moderation_rejected")
    if moderation_status != "approved":
        return _unusable("special_offer_package_description_invalid")
    if evidence.get("terms_version") == "education_package_v3" and not narrative_is_valid(normalized_text, copy_facts(evidence)):
        return _unusable("education_package_copy_conflict")
    return UsableSpecialOfferPackageDescription(
        usable=True,
        education_facts=copy_facts(evidence) or None,
        package_description=normalized_text,
        text_hash=text_hash,
        source_kind="direct_product_description",
        moderation_event_id=moderation_event_id,
    )


def _unusable(reason: str) -> UsableSpecialOfferPackageDescription:
    return UsableSpecialOfferPackageDescription(usable=False, failure_reason=reason)


def _normalize_uuid(value: Any) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError("special_offer_invalid_id", status_code=400) from exc


def _text(value: Any) -> str:
    return str(value or "").strip()


def _lower(value: Any) -> str:
    return _text(value).lower()


def _uuid_text(value: Any) -> str | None:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError):
        return None


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    # Repository seams are deliberately mockable in focused tests.
    yield db


__all__ = [
    "DIRECT_DESCRIPTION_MODERATION_POLICY_VERSION",
    "DIRECT_DESCRIPTION_NORMALIZATION_VERSION",
    "DirectProductDescriptionModerationDecision",
    "UsableSpecialOfferPackageDescription",
    "append_direct_product_description_moderation_evidence",
    "hash_normalized_package_description",
    "moderate_direct_product_description_candidate",
    "normalize_direct_product_description",
    "normalize_selected_package_description",
    "resolve_usable_special_offer_package_description",
]
