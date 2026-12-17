"""Acceptance and read projection for occurrence campaign generation."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4

from ..db import pool
from ..repositories import teacher_offer_campaign_generations as generation_repo
from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
from ..repositories import teacher_offer_campaign_occurrence_schedules as schedule_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from ..repositories import special_offers as special_offers_repo
from . import (
    special_offer_usable_package_description_service as usable_package_service,
)
from .special_offer_package_description_input_service import (
    build_special_offer_package_description_input,
)
from .special_offers_service import SpecialOfferDomainError
from .teacher_offer_campaign_generation_input_service import build_generation_input


_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_REQUEST_ID_LENGTH = 128


class CampaignGenerationError(RuntimeError):
    def __init__(self, code: str, *, status_code: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


async def accept_generation(
    *,
    campaign_id: str,
    teacher_id: str,
    request_id: str,
    expected_schedule_revision: int,
    expected_schedule_hash: str,
    targets: Sequence[Mapping[str, Any]],
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, "campaign_invalid_campaign_id")
    normalized_teacher = _uuid(teacher_id, "campaign_invalid_teacher_id")
    normalized_request = " ".join(str(request_id or "").split()).strip()
    if not normalized_request or len(normalized_request) > _MAX_REQUEST_ID_LENGTH:
        raise CampaignGenerationError("campaign_generation_request_id_invalid", status_code=422)
    schedule_hash = str(expected_schedule_hash or "").strip().lower()
    if not _HASH_RE.fullmatch(schedule_hash):
        raise CampaignGenerationError("campaign_schedule_hash_invalid", status_code=422)
    normalized_targets = _normalize_targets(targets)

    async def _execute(active_conn: Any) -> dict[str, Any]:
        campaign = await campaign_repo.get_campaign(
            active_conn, normalized_campaign, for_update=True
        )
        if campaign is None:
            raise CampaignGenerationError("campaign_not_found", status_code=404)
        if str(campaign["teacher_id"]) != normalized_teacher:
            raise CampaignGenerationError("campaign_not_owned", status_code=403)

        existing = await generation_repo.get_by_request_id(
            active_conn,
            campaign_id=normalized_campaign,
            request_id=normalized_request,
        )
        if existing is not None:
            return _projection(existing)

        if str(campaign["lifecycle_status"]) != "draft":
            raise CampaignGenerationError("campaign_not_draft", status_code=409)
        if str(campaign["content_source_kind"]) != "occurrence":
            raise CampaignGenerationError(
                "campaign_occurrence_content_not_selected", status_code=409
            )
        if (
            int(campaign["occurrence_schedule_revision"])
            != int(expected_schedule_revision)
            or str(campaign.get("occurrence_schedule_hash") or "") != schedule_hash
        ):
            raise CampaignGenerationError(
                "campaign_schedule_precondition_failed", status_code=412
            )

        occurrences = await schedule_repo.list_occurrences(
            active_conn, campaign_id=normalized_campaign
        )
        if not occurrences:
            raise CampaignGenerationError(
                "campaign_occurrence_schedule_required", status_code=409
            )
        contents = await content_repo.list_contents(
            active_conn, campaign_id=normalized_campaign
        )
        if len(contents) != len(occurrences):
            raise CampaignGenerationError(
                "campaign_occurrence_content_incomplete", status_code=409
            )
        occurrence_ids = {str(row["id"]) for row in occurrences}
        if set(normalized_targets) != occurrence_ids:
            raise CampaignGenerationError(
                "campaign_generation_target_set_mismatch", status_code=412
            )

        content_by_occurrence = {str(row["occurrence_id"]): row for row in contents}
        target_facts: dict[str, dict[str, Any]] = {}
        target_snapshots: list[dict[str, Any]] = []
        for occurrence in occurrences:
            occurrence_id = str(occurrence["id"])
            target = normalized_targets[occurrence_id]
            content = content_by_occurrence[occurrence_id]
            revision = int(content["content_revision"])
            content_hash = content.get("content_hash")
            if revision != target["content_revision"] or content_hash != target["content_hash"]:
                raise CampaignGenerationError(
                    "campaign_generation_content_precondition_failed", status_code=412
                )
            provenance = content.get("provenance")
            current_item = (
                str(content["current_generation_item_id"])
                if content.get("current_generation_item_id") is not None
                else None
            )
            replacement = target.get("replace_generation_item_id")
            if replacement is not None and (
                provenance != "generated" or current_item != replacement
            ):
                raise CampaignGenerationError(
                    "campaign_generation_regeneration_confirmation_invalid",
                    status_code=409,
                )
            if revision == 0 and content_hash is None and provenance is None:
                protection_class = "empty"
            elif provenance == "generated" and replacement == current_item:
                protection_class = "confirmed_generated"
            else:
                protection_class = "protected"
            target_facts[occurrence_id] = {
                "content_revision": revision,
                "content_hash": content_hash,
                "protection_class": protection_class,
            }
            target_snapshots.append(
                {
                    "occurrence_id": occurrence_id,
                    "content_revision": revision,
                    "content_hash": content_hash,
                    "provenance": provenance,
                    "current_generation_item_id": current_item,
                    "replace_generation_item_id": replacement,
                    "protection_class": protection_class,
                }
            )

        try:
            offer = await special_offers_repo.get_special_offer_for_update(
                active_conn,
                str(campaign["special_offer_id"]),
            )
            if offer is None:
                raise CampaignGenerationError(
                    "campaign_offer_not_found", status_code=404
                )
            package_projection = (
                await usable_package_service.resolve_usable_special_offer_package_description(
                    active_conn,
                    special_offer_id=str(campaign["special_offer_id"]),
                )
            )
            package_input = await build_special_offer_package_description_input(
                active_conn,
                special_offer_id=str(campaign["special_offer_id"]),
            )
        except SpecialOfferDomainError as exc:
            raise CampaignGenerationError(exc.code, status_code=exc.status_code) from exc
        if not package_projection.usable:
            raise CampaignGenerationError(
                "campaign_offer_package_description_missing_or_invalid",
                status_code=409,
            )
        if package_projection.package_description is None:
            raise CampaignGenerationError(
                "campaign_offer_package_description_missing_or_invalid",
                status_code=409,
            )

        if package_projection.source_kind in {
            "selected_manual",
            "selected_generated",
        }:
            source_kind = "selected_package_description_binding"
            moderation_evidence_id = package_projection.moderation_event_id
            direct_moderation_id = None
        elif package_projection.source_kind == "direct_product_description":
            source_kind = "direct_product_description"
            moderation_evidence_id = package_projection.moderation_event_id
            direct_moderation_id = package_projection.moderation_event_id
        else:
            raise CampaignGenerationError(
                "campaign_offer_package_description_missing_or_invalid",
                status_code=409,
            )
        if moderation_evidence_id is None or package_projection.text_hash is None:
            raise CampaignGenerationError(
                "campaign_offer_package_description_missing_or_invalid",
                status_code=409,
            )
        lineage = {
            "source_kind": source_kind,
            "generation_id": package_projection.generation_id,
            "input_hash": package_projection.generation_input_hash,
            "binding_event_id": package_projection.binding_event_id,
            "moderation_evidence_id": moderation_evidence_id,
            "text_hash": package_projection.text_hash,
        }

        generation_input = build_generation_input(
            campaign=campaign,
            occurrences=occurrences,
            package_description=package_projection.package_description,
            package_lineage=lineage,
            package_context=package_input.payload,
            targets=target_facts,
        )
        generation_id = str(uuid4())
        metadata = {
            "target_snapshots": target_snapshots,
            "eligible_count": len(generation_input.payload["target_occurrence_ids"]),
            "protected_count": sum(
                fact["protection_class"] == "protected"
                for fact in target_snapshots
            ),
            "provider_batch_size": 1,
        }
        inserted = await generation_repo.insert_generation(
            active_conn,
            generation_id=generation_id,
            campaign_id=normalized_campaign,
            request_id=normalized_request,
            actor_subject_id=normalized_teacher,
            input_payload=generation_input.payload,
            input_hash=generation_input.input_hash,
            input_schema_version=str(generation_input.payload["schema_version"]),
            schedule_revision=int(expected_schedule_revision),
            schedule_hash=schedule_hash,
            package_description_source_kind=source_kind,
            package_description_generation_id=package_projection.generation_id,
            package_description_input_hash=(
                package_projection.generation_input_hash
            ),
            package_description_text_hash=package_projection.text_hash,
            package_description_text_snapshot=(
                package_projection.package_description
            ),
            package_description_binding_event_id=(
                package_projection.binding_event_id
            ),
            package_description_moderation_event_id=(
                package_projection.moderation_event_id
                if source_kind == "selected_package_description_binding"
                else None
            ),
            direct_product_description_moderation_event_id=direct_moderation_id,
            metadata=metadata,
        )
        if inserted is None:
            inserted = await generation_repo.get_by_request_id(
                active_conn,
                campaign_id=normalized_campaign,
                request_id=normalized_request,
            )
        if inserted is None:
            raise CampaignGenerationError(
                "campaign_generation_acceptance_conflict", status_code=409
            )
        return _projection(inserted)

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        async with active_conn.transaction():
            return await _execute(active_conn)


async def get_generation(
    *,
    campaign_id: str,
    generation_id: str,
    teacher_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_campaign = _uuid(campaign_id, "campaign_invalid_campaign_id")
    normalized_generation = _uuid(
        generation_id, "campaign_generation_id_invalid"
    )
    normalized_teacher = _uuid(teacher_id, "campaign_invalid_teacher_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        generation = await generation_repo.get_generation(
            active_conn, generation_id=normalized_generation
        )
        if generation is None:
            raise CampaignGenerationError("campaign_generation_not_found", status_code=404)
        if str(generation["campaign_id"]) != normalized_campaign:
            raise CampaignGenerationError("campaign_generation_not_found", status_code=404)
        campaign = await campaign_repo.get_campaign(
            active_conn, normalized_campaign, for_update=False
        )
        if campaign is None or str(campaign["teacher_id"]) != normalized_teacher:
            raise CampaignGenerationError("campaign_generation_not_found", status_code=404)
        items = await generation_repo.list_items(
            active_conn, generation_id=normalized_generation
        )
        return _projection(generation, items=items)

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


def _projection(
    row: Mapping[str, Any], *, items: Sequence[Mapping[str, Any]] = ()
) -> dict[str, Any]:
    metadata = row.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    return {
        "generation_id": str(row["id"]),
        "campaign_id": str(row["campaign_id"]),
        "request_id": str(row["request_id"]),
        "status": str(row["request_status"]),
        "schedule_revision": int(row["schedule_revision"]),
        "schedule_hash": str(row["schedule_hash"]),
        "accepted_at": row["accepted_at"],
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "eligible_count": int(metadata.get("eligible_count") or 0),
        "protected_count": int(metadata.get("protected_count") or 0),
        "items": [
            {
                "occurrence_id": str(item["occurrence_id"]),
                "ordinal": int(item["ordinal"]),
                "status": str(item["result_status"]),
                "reason": item.get("result_reason"),
                "persisted_content_revision": item.get("persisted_content_revision"),
            }
            for item in items
        ],
    }


def _normalize_targets(
    targets: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    for target in targets:
        occurrence_id = _uuid(
            target.get("occurrence_id"), "campaign_occurrence_id_invalid"
        )
        if occurrence_id in normalized:
            raise CampaignGenerationError(
                "campaign_generation_target_set_mismatch", status_code=422
            )
        revision = target.get("content_revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise CampaignGenerationError(
                "campaign_generation_content_revision_invalid", status_code=422
            )
        content_hash = target.get("content_hash")
        if content_hash is not None:
            content_hash = str(content_hash).strip().lower()
            if not _HASH_RE.fullmatch(content_hash):
                raise CampaignGenerationError(
                    "campaign_generation_content_hash_invalid", status_code=422
                )
        replacement = target.get("replace_generation_item_id")
        replacement = (
            _uuid(replacement, "campaign_generation_item_id_invalid")
            if replacement is not None
            else None
        )
        normalized[occurrence_id] = {
            "content_revision": revision,
            "content_hash": content_hash,
            "replace_generation_item_id": replacement,
        }
    return normalized


def _uuid(value: Any, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise CampaignGenerationError(code, status_code=422) from exc


__all__ = [
    "CampaignGenerationError",
    "accept_generation",
    "get_generation",
]
