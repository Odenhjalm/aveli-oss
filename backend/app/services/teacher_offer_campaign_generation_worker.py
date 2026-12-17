
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import uuid4

from ..db import pool
from ..config import settings
from ..repositories import teacher_offer_campaign_generations as generation_repo
from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from . import (
    special_offer_usable_package_description_service as usable_package_service,
)
from .teacher_offer_campaign_content_service import canonical_content_hash
from .teacher_offer_campaign_generation_input_service import (
    TeacherOfferCampaignGenerationInput,
)
from .teacher_offer_campaign_generation_prompt_service import (
    PROMPT_TEMPLATE_VERSION,
    build_generation_prompt,
    hash_prompt_template,
)
from .teacher_offer_campaign_generation_provider import (
    CampaignGenerationProviderError,
    TeacherOfferCampaignGenerationProvider,
    TeacherOfferCampaignGenerationProviderResult,
    build_configured_teacher_offer_campaign_generation_provider,
    validate_generation_output,
)
from .teacher_offer_campaign_generation_safety import assess_generated_letter


@dataclass(frozen=True, slots=True)
class _PreparedCall:
    call_id: str
    occurrence_id: str
    result: TeacherOfferCampaignGenerationProviderResult
    letter: dict[str, str]


logger = logging.getLogger(__name__)
_worker_task: asyncio.Task[None] | None = None


async def run_once(
    *,
    provider: TeacherOfferCampaignGenerationProvider | None = None,
    conn: Any | None = None,
) -> int:
    async def _execute(active_conn: Any) -> int:
        interrupted = False
        async with active_conn.transaction():
            generation = await generation_repo.claim_next_generation(active_conn)
            if generation is None:
                generation = await generation_repo.claim_interrupted_generation(
                    active_conn
                )
                interrupted = generation is not None
        if generation is None:
            return 0
        generation_id = str(generation["id"])
        try:
            if interrupted:
                await recover_interrupted_generation(
                    active_conn,
                    generation=generation,
                )
            else:
                await process_generation(
                    active_conn,
                    generation=generation,
                    provider=provider,
                )
            return 1
        finally:
            await generation_repo.release_generation_execution(
                active_conn,
                generation_id=generation_id,
            )

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def process_generation(
    conn: Any,
    *,
    generation: Mapping[str, Any],
    provider: TeacherOfferCampaignGenerationProvider | None = None,
) -> dict[str, Any]:
    provider = provider or build_configured_teacher_offer_campaign_generation_provider()
    generation_id = str(generation["id"])
    campaign_id = str(generation["campaign_id"])
    payload = dict(generation["input_payload"])
    generation_input = TeacherOfferCampaignGenerationInput(
        payload=payload,
        input_hash=str(generation["input_hash"]),
    )
    metadata = dict(generation.get("metadata") or {})
    snapshots = {
        str(item["occurrence_id"]): dict(item)
        for item in metadata.get("target_snapshots") or []
    }
    facts = {
        str(item["occurrence_id"]): dict(item)
        for item in payload.get("occurrences") or []
    }
    ordered_ids = [
        str(item["occurrence_id"])
        for item in sorted(
            payload.get("occurrences") or [],
            key=lambda item: int(item["ordinal"]),
        )
    ]
    eligible = set(payload.get("target_occurrence_ids") or [])
    prepared: list[_PreparedCall] = []

    for call_ordinal, occurrence_id in enumerate(ordered_ids, start=1):
        snapshot = snapshots[occurrence_id]
        if occurrence_id not in eligible:
            await _record_protected(
                conn,
                generation_id=generation_id,
                campaign_id=campaign_id,
                call_ordinal=call_ordinal,
                occurrence_id=occurrence_id,
                snapshot=snapshot,
            )
            continue

        prompt = build_generation_prompt(
            generation_input,
            assigned_occurrence_ids=[occurrence_id],
        )
        call_id = str(uuid4())
        async with conn.transaction():
            await generation_repo.insert_call(
                conn,
                call_id=call_id,
                generation_id=generation_id,
                call_ordinal=call_ordinal,
                assigned_occurrence_set_hash=_assigned_hash(occurrence_id),
                prompt_template_version=prompt.template_version,
                prompt_template_hash=prompt.template_hash,
                provider_name=provider.provider_name,
                provider_model=provider.provider_model,
                provider_model_version=provider.provider_model_version,
                metadata={
                    "assigned_occurrence_ids": [occurrence_id],
                    "provider_invoked": False,
                    "attempt_count": 0,
                },
            )
            if not await generation_repo.mark_call_running(conn, call_id=call_id):
                raise RuntimeError("campaign generation call could not enter running")

        try:
            result = await provider.generate(
                generation_input=generation_input,
                prompt=prompt,
            )
            normalized = validate_generation_output(
                result.output_payload,
                assigned_occurrence_ids=[occurrence_id],
            )
        except CampaignGenerationProviderError as exc:
            invalid_output = exc.code in {
                "campaign_generation_output_invalid",
                "campaign_generation_output_not_swedish",
                "campaign_generation_provider_malformed_response",
            }
            await _record_failed_call(
                conn,
                generation_id=generation_id,
                campaign_id=campaign_id,
                call_id=call_id,
                occurrence_id=occurrence_id,
                snapshot=snapshot,
                reason=exc.code,
                metadata={
                    "assigned_occurrence_ids": [occurrence_id],
                    "provider_invoked": True,
                    "attempt_count": 1,
                    "outcome_indeterminate": exc.indeterminate,
                    "automatic_retry": False,
                },
                result_status=("invalid" if invalid_output else "provider_failed"),
                validation_status=("failed" if invalid_output else "unknown"),
            )
            continue

        output = normalized["occurrences"][0]
        letter = {
            "subject": output["subject"],
            "heading": output["heading"],
            "body": output["body"],
            "paragraph_secondary": output["closing"],
            "cta_label": output["cta_label"],
        }
        prepared.append(
            _PreparedCall(
                call_id=call_id,
                occurrence_id=occurrence_id,
                result=result,
                letter=letter,
            )
        )

    if len(prepared) > 1 and len(
        {canonical_content_hash(item.letter) for item in prepared}
    ) == 1:
        for item in prepared:
            await _record_failed_call(
                conn,
                generation_id=generation_id,
                campaign_id=campaign_id,
                call_id=item.call_id,
                occurrence_id=item.occurrence_id,
                snapshot=snapshots[item.occurrence_id],
                reason="campaign_generation_sequence_identical",
                metadata={
                    **item.result.metadata,
                    "provider_invoked": True,
                    "sequence_validation": "failed_identical",
                },
                result_status="invalid",
                validation_status="failed",
            )
        prepared = []

    for item in prepared:
        await _finalize_prepared_call(
            conn,
            generation=generation,
            call=item,
            snapshot=snapshots[item.occurrence_id],
            occurrence_fact=facts[item.occurrence_id],
        )

    return await _finalize_generation_request(
        conn,
        generation_id=generation_id,
        metadata=metadata,
        total=len(ordered_ids),
    )


async def recover_interrupted_generation(
    conn: Any,
    *,
    generation: Mapping[str, Any],
) -> dict[str, Any]:
    """Terminalize an orphaned request without repeating an ambiguous call."""
    generation_id = str(generation["id"])
    campaign_id = str(generation["campaign_id"])
    payload = dict(generation["input_payload"])
    metadata = dict(generation.get("metadata") or {})
    snapshots = {
        str(item["occurrence_id"]): dict(item)
        for item in metadata.get("target_snapshots") or []
    }
    ordered_ids = [
        str(item["occurrence_id"])
        for item in sorted(
            payload.get("occurrences") or [],
            key=lambda item: int(item["ordinal"]),
        )
    ]
    eligible = set(payload.get("target_occurrence_ids") or [])
    async with conn.transaction():
        existing_items = {
            str(item["occurrence_id"]): item
            for item in await generation_repo.list_items(
                conn,
                generation_id=generation_id,
            )
        }
        calls = {
            int(call["call_ordinal"]): call
            for call in await generation_repo.list_calls(
                conn,
                generation_id=generation_id,
            )
        }

    for call_ordinal, occurrence_id in enumerate(ordered_ids, start=1):
        if occurrence_id in existing_items:
            continue
        snapshot = snapshots[occurrence_id]
        existing_call = calls.get(call_ordinal)
        if occurrence_id not in eligible and existing_call is None:
            await _record_protected(
                conn,
                generation_id=generation_id,
                campaign_id=campaign_id,
                call_ordinal=call_ordinal,
                occurrence_id=occurrence_id,
                snapshot=snapshot,
            )
            continue

        if existing_call is None:
            call_id = str(uuid4())
            async with conn.transaction():
                await generation_repo.insert_call(
                    conn,
                    call_id=call_id,
                    generation_id=generation_id,
                    call_ordinal=call_ordinal,
                    assigned_occurrence_set_hash=_assigned_hash(occurrence_id),
                    prompt_template_version=PROMPT_TEMPLATE_VERSION,
                    prompt_template_hash=hash_prompt_template(),
                    provider_name="aveli_internal",
                    provider_model="campaign_generation_recovery_v1",
                    provider_model_version="v1",
                    metadata={
                        "assigned_occurrence_ids": [occurrence_id],
                        "provider_invoked": False,
                        "automatic_retry": False,
                    },
                )
                await generation_repo.mark_call_running(conn, call_id=call_id)
            reason = "campaign_generation_worker_interrupted_before_call"
            provider_invoked = False
            outcome_indeterminate = False
        else:
            call_id = str(existing_call["id"])
            reason = "campaign_generation_provider_outcome_indeterminate"
            provider_invoked = True
            outcome_indeterminate = True

        await _record_failed_call(
            conn,
            generation_id=generation_id,
            campaign_id=campaign_id,
            call_id=call_id,
            occurrence_id=occurrence_id,
            snapshot=snapshot,
            reason=reason,
            metadata={
                "assigned_occurrence_ids": [occurrence_id],
                "provider_invoked": provider_invoked,
                "outcome_indeterminate": outcome_indeterminate,
                "automatic_retry": False,
                "recovered_after_worker_interruption": True,
            },
            result_status="provider_failed",
            validation_status="unknown",
        )

    return await _finalize_generation_request(
        conn,
        generation_id=generation_id,
        metadata={**metadata, "recovered_after_worker_interruption": True},
        total=len(ordered_ids),
    )


async def _finalize_generation_request(
    conn: Any,
    *,
    generation_id: str,
    metadata: Mapping[str, Any],
    total: int,
) -> dict[str, Any]:
    async with conn.transaction():
        items = await generation_repo.list_items(conn, generation_id=generation_id)
        status = _terminal_status(items, total=total)
        counts = {
            name: sum(str(item["result_status"]) == name for item in items)
            for name in (
                "persisted",
                "protected",
                "invalid",
                "moderation_rejected",
                "conflict",
                "provider_failed",
            )
        }
        terminal_metadata = {**metadata, "result_counts": counts}
        terminal = await generation_repo.update_generation_terminal(
            conn,
            generation_id=generation_id,
            status=status,
            metadata=terminal_metadata,
        )
        if terminal is None:
            raise RuntimeError("campaign generation could not become terminal")
    return {"generation_id": generation_id, "status": status, "counts": counts}


async def _record_protected(
    conn: Any,
    *,
    generation_id: str,
    campaign_id: str,
    call_ordinal: int,
    occurrence_id: str,
    snapshot: Mapping[str, Any],
) -> None:
    call_id = str(uuid4())
    async with conn.transaction():
        await generation_repo.insert_call(
            conn,
            call_id=call_id,
            generation_id=generation_id,
            call_ordinal=call_ordinal,
            assigned_occurrence_set_hash=_assigned_hash(occurrence_id),
            prompt_template_version=PROMPT_TEMPLATE_VERSION,
            prompt_template_hash=hash_prompt_template(),
            provider_name="aveli_internal",
            provider_model="campaign_generation_protection_gate_v1",
            provider_model_version="v1",
            metadata={
                "assigned_occurrence_ids": [occurrence_id],
                "provider_invoked": False,
                "skip_reason": "existing_teacher_content_protected",
            },
        )
        await generation_repo.mark_call_running(conn, call_id=call_id)
        await generation_repo.insert_item(
            conn,
            values=_item_values(
                generation_id=generation_id,
                call_id=call_id,
                campaign_id=campaign_id,
                occurrence_id=occurrence_id,
                snapshot=snapshot,
                result_status="protected",
                result_reason="existing_teacher_content_protected",
                validation_status="unknown",
                moderation_status="not_required",
            ),
        )
        await generation_repo.complete_call(
            conn,
            call_id=call_id,
            provider_generation_id=None,
            metadata={
                "assigned_occurrence_ids": [occurrence_id],
                "provider_invoked": False,
                "skip_reason": "existing_teacher_content_protected",
            },
        )


async def _record_failed_call(
    conn: Any,
    *,
    generation_id: str,
    campaign_id: str,
    call_id: str,
    occurrence_id: str,
    snapshot: Mapping[str, Any],
    reason: str,
    metadata: Mapping[str, Any],
    result_status: str,
    validation_status: str,
) -> None:
    async with conn.transaction():
        await generation_repo.insert_item(
            conn,
            values=_item_values(
                generation_id=generation_id,
                call_id=call_id,
                campaign_id=campaign_id,
                occurrence_id=occurrence_id,
                snapshot=snapshot,
                result_status=result_status,
                result_reason=reason,
                validation_status=validation_status,
                validation_reason=reason,
                moderation_status="unknown",
            ),
        )
        await generation_repo.fail_call(
            conn,
            call_id=call_id,
            reason=reason,
            metadata=metadata,
        )


async def _finalize_prepared_call(
    conn: Any,
    *,
    generation: Mapping[str, Any],
    call: _PreparedCall,
    snapshot: Mapping[str, Any],
    occurrence_fact: Mapping[str, Any],
) -> None:
    campaign_id = str(generation["campaign_id"])
    generation_id = str(generation["id"])
    next_hash = canonical_content_hash(call.letter)
    hashes = _letter_hashes(call.letter, next_hash=next_hash)
    item_id = str(uuid4())
    conflict_reason: str | None = None

    async with conn.transaction():
        campaign = await campaign_repo.get_campaign(
            conn, campaign_id, for_update=True
        )
        if campaign is None or str(campaign["lifecycle_status"]) != "draft":
            conflict_reason = "campaign_generation_campaign_not_draft"
        elif str(campaign["content_source_kind"]) != "occurrence":
            conflict_reason = "campaign_generation_content_source_changed"
        elif (
            int(campaign["occurrence_schedule_revision"])
            != int(generation["schedule_revision"])
            or str(campaign.get("occurrence_schedule_hash") or "")
            != str(generation["schedule_hash"])
        ):
            conflict_reason = "campaign_generation_schedule_changed"

        current = None
        if conflict_reason is None:
            current = await content_repo.get_content(
                conn,
                campaign_id=campaign_id,
                occurrence_id=call.occurrence_id,
                for_update=True,
            )
            if current is None:
                conflict_reason = "campaign_generation_occurrence_changed"
            elif not _content_matches_snapshot(current, snapshot):
                conflict_reason = "campaign_generation_content_changed"

        if conflict_reason is None:
            projection = await usable_package_service.resolve_usable_special_offer_package_description(
                conn,
                special_offer_id=str(campaign["special_offer_id"]),
            )
            if not _package_source_matches_generation(projection, generation):
                conflict_reason = "campaign_generation_package_description_changed"

        expected_facts = (generation.get("input_payload") or {}).get("package", {}).get("education_facts")
        if conflict_reason is None and getattr(projection, "education_facts", None) != expected_facts:
            conflict_reason = "education_campaign_commercial_facts_stale"
        safety = assess_generated_letter(
            call.letter,
            occurrence_fact={**occurrence_fact, **({"education_facts": expected_facts} if expected_facts else {})},
        )
        if conflict_reason is None and not safety.approved:
            await generation_repo.insert_item(
                conn,
                values=_item_values(
                    generation_id=generation_id,
                    call_id=call.call_id,
                    campaign_id=campaign_id,
                    occurrence_id=call.occurrence_id,
                    snapshot=snapshot,
                    result_status="moderation_rejected",
                    result_reason=safety.reason_code,
                    validation_status="passed",
                    moderation_status="rejected",
                    moderation_reason=safety.reason_code,
                    hashes=hashes,
                    item_id=item_id,
                ),
            )
            await generation_repo.complete_call(
                conn,
                call_id=call.call_id,
                provider_generation_id=call.result.provider_generation_id,
                metadata={**call.result.metadata, "provider_invoked": True},
            )
            return

        if conflict_reason is not None:
            await generation_repo.insert_item(
                conn,
                values=_item_values(
                    generation_id=generation_id,
                    call_id=call.call_id,
                    campaign_id=campaign_id,
                    occurrence_id=call.occurrence_id,
                    snapshot=snapshot,
                    result_status="conflict",
                    result_reason=conflict_reason,
                    validation_status="passed",
                    moderation_status="passed",
                    moderation_reason="campaign_generation_claims_passed",
                    hashes=hashes,
                    item_id=item_id,
                ),
            )
            await generation_repo.complete_call(
                conn,
                call_id=call.call_id,
                provider_generation_id=call.result.provider_generation_id,
                metadata={**call.result.metadata, "provider_invoked": True},
            )
            return

        await generation_repo.insert_item(
            conn,
            values=_item_values(
                generation_id=generation_id,
                call_id=call.call_id,
                campaign_id=campaign_id,
                occurrence_id=call.occurrence_id,
                snapshot=snapshot,
                result_status="persisted",
                validation_status="passed",
                moderation_status="passed",
                moderation_reason=safety.reason_code,
                persisted_content_revision=int(snapshot["content_revision"]) + 1,
                hashes=hashes,
                item_id=item_id,
            ),
        )
        moved = await content_repo.write_generated_content_cas(
            conn,
            campaign_id=campaign_id,
            occurrence_id=call.occurrence_id,
            expected_revision=int(snapshot["content_revision"]),
            expected_hash=snapshot.get("content_hash"),
            expected_provenance=snapshot.get("provenance"),
            expected_generation_item_id=snapshot.get("current_generation_item_id"),
            letter=call.letter,
            next_hash=next_hash,
            generation_item_id=item_id,
        )
        if not moved:
            raise RuntimeError("campaign generation CAS changed under locked row")
        await generation_repo.complete_call(
            conn,
            call_id=call.call_id,
            provider_generation_id=call.result.provider_generation_id,
            metadata={**call.result.metadata, "provider_invoked": True},
        )


def _content_matches_snapshot(
    current: Mapping[str, Any], snapshot: Mapping[str, Any]
) -> bool:
    return (
        int(current["content_revision"]) == int(snapshot["content_revision"])
        and current.get("content_hash") == snapshot.get("content_hash")
        and current.get("provenance") == snapshot.get("provenance")
        and current.get("current_generation_item_id")
        == snapshot.get("current_generation_item_id")
        and (
            snapshot.get("protection_class") == "empty"
            or (
                snapshot.get("protection_class") == "confirmed_generated"
                and snapshot.get("replace_generation_item_id")
                == snapshot.get("current_generation_item_id")
            )
        )
    )


def _package_source_matches_generation(
    projection: Any,
    generation: Mapping[str, Any],
) -> bool:
    if not bool(getattr(projection, "usable", False)):
        return False
    if (
        str(getattr(projection, "package_description", "") or "")
        != str(generation.get("package_description_text_snapshot") or "")
        or str(getattr(projection, "text_hash", "") or "")
        != str(generation.get("package_description_text_hash") or "")
    ):
        return False

    source_kind = str(generation.get("package_description_source_kind") or "")
    projection_kind = str(getattr(projection, "source_kind", "") or "")
    if source_kind == "selected_package_description_binding":
        return (
            projection_kind in {"selected_manual", "selected_generated"}
            and str(getattr(projection, "generation_id", "") or "")
            == str(generation.get("package_description_generation_id") or "")
            and str(getattr(projection, "generation_input_hash", "") or "")
            == str(generation.get("package_description_input_hash") or "")
            and str(getattr(projection, "binding_event_id", "") or "")
            == str(generation.get("package_description_binding_event_id") or "")
            and str(getattr(projection, "moderation_event_id", "") or "")
            == str(generation.get("package_description_moderation_event_id") or "")
        )
    if source_kind == "direct_product_description":
        return (
            projection_kind == "direct_product_description"
            and generation.get("package_description_generation_id") is None
            and generation.get("package_description_input_hash") is None
            and generation.get("package_description_binding_event_id") is None
            and generation.get("package_description_moderation_event_id") is None
            and str(getattr(projection, "moderation_event_id", "") or "")
            == str(
                generation.get("direct_product_description_moderation_event_id")
                or ""
            )
        )
    return False


def _item_values(
    *,
    generation_id: str,
    call_id: str,
    campaign_id: str,
    occurrence_id: str,
    snapshot: Mapping[str, Any],
    result_status: str,
    validation_status: str,
    moderation_status: str,
    result_reason: str | None = None,
    validation_reason: str | None = None,
    moderation_reason: str | None = None,
    persisted_content_revision: int | None = None,
    hashes: Mapping[str, str] | None = None,
    item_id: str | None = None,
) -> dict[str, Any]:
    hashes = hashes or {}
    return {
        "id": item_id or str(uuid4()),
        "generation_id": generation_id,
        "call_id": call_id,
        "campaign_id": campaign_id,
        "occurrence_id": occurrence_id,
        "captured_content_revision": int(snapshot["content_revision"]),
        "captured_content_hash": snapshot.get("content_hash"),
        "result_status": result_status,
        "result_reason": result_reason,
        "normalized_content_hash": hashes.get("normalized_content_hash"),
        "subject_hash": hashes.get("subject_hash"),
        "heading_hash": hashes.get("heading_hash"),
        "body_hash": hashes.get("body_hash"),
        "closing_hash": hashes.get("closing_hash"),
        "cta_label_hash": hashes.get("cta_label_hash"),
        "validation_status": validation_status,
        "validation_reason": validation_reason,
        "moderation_status": moderation_status,
        "moderation_reason": moderation_reason,
        "persisted_content_revision": persisted_content_revision,
        "parent_generation_item_id": snapshot.get("current_generation_item_id"),
    }


def _letter_hashes(letter: Mapping[str, str], *, next_hash: str) -> dict[str, str]:
    return {
        "normalized_content_hash": next_hash,
        "subject_hash": _text_hash(letter["subject"]),
        "heading_hash": _text_hash(letter["heading"]),
        "body_hash": _text_hash(letter["body"]),
        "closing_hash": _text_hash(letter["paragraph_secondary"]),
        "cta_label_hash": _text_hash(letter["cta_label"]),
    }


def _text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _assigned_hash(occurrence_id: str) -> str:
    canonical = json.dumps([occurrence_id], separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _terminal_status(items: list[Mapping[str, Any]], *, total: int) -> str:
    persisted = sum(item["result_status"] == "persisted" for item in items)
    if persisted == total and total > 0:
        return "completed"
    if persisted > 0:
        return "partial"
    if items and all(item["result_status"] == "conflict" for item in items):
        return "stale"
    return "failed"


async def _poll_loop(*, poll_interval_seconds: float) -> None:
    while True:
        try:
            processed = await run_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("teacher_offer_campaign_generation_cycle_failed")
            processed = 0
        if processed == 0:
            await asyncio.sleep(poll_interval_seconds)


async def start_worker(*, poll_interval_seconds: float | None = None) -> None:
    global _worker_task
    if _worker_task is not None and not _worker_task.done():
        return
    interval = float(
        poll_interval_seconds
        or settings.teacher_offer_campaign_generation_worker_interval_seconds
    )
    _worker_task = asyncio.create_task(_poll_loop(poll_interval_seconds=interval))
    logger.info("teacher_offer_campaign_generation_worker_started")


async def stop_worker() -> None:
    global _worker_task
    task = _worker_task
    _worker_task = None
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


__all__ = [
    "process_generation",
    "recover_interrupted_generation",
    "run_once",
    "start_worker",
    "stop_worker",
]
