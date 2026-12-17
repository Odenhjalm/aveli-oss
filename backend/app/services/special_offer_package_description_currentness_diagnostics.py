from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

from psycopg import Error as PsycopgError
from psycopg.rows import dict_row

from .special_offer_package_description_input_service import (
    RUNTIME_LANGUAGE,
    build_special_offer_package_description_input,
    hash_package_description_input_payload,
)
from .special_offers_service import SpecialOfferDomainError


REPORT_SCHEMA_VERSION = (
    "aveli.special_offer_package_description_currentness_report.v1"
)
LEGACY_REMOVED_INPUT_AUTHORITY_KEYS = ("teacher_context",)
REMEDIATION_RECOMMEND_REGENERATE = "regenerate_current_package_description"


def _stable_hash(document: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _without_keys(
    document: Mapping[str, Any],
    keys: Sequence[str],
) -> dict[str, Any]:
    ignored = set(keys)
    return {key: value for key, value in document.items() if key not in ignored}


def classify_package_description_currentness(
    *,
    special_offer_id: str,
    title: str | None,
    current_input_hash: str | None,
    current_input_payload: Mapping[str, Any] | None,
    binding_generation_id: str | None,
    binding_input_hash: str | None,
    binding_input_payload: Mapping[str, Any] | None = None,
    binding_runtime_language: str | None = None,
    binding_moderation_status: str | None = None,
) -> dict[str, Any]:
    reasons: list[str] = []
    if binding_generation_id is None or binding_input_hash is None:
        reasons.append("missing_current_binding")
    if current_input_hash is None:
        reasons.append("current_input_unavailable")
    elif binding_input_hash is not None and binding_input_hash != current_input_hash:
        reasons.append("input_hash_mismatch")
    if (
        binding_runtime_language is not None
        and binding_runtime_language != RUNTIME_LANGUAGE
    ):
        reasons.append("runtime_language_mismatch")
    if (
        binding_moderation_status is not None
        and binding_moderation_status != "approved"
    ):
        reasons.append("moderation_not_approved")

    compatibility: dict[str, Any] | None = None
    if (
        "input_hash_mismatch" in reasons
        and current_input_payload is not None
        and binding_input_payload is not None
    ):
        removed_keys = [
            key
            for key in LEGACY_REMOVED_INPUT_AUTHORITY_KEYS
            if key in binding_input_payload and key not in current_input_payload
        ]
        if removed_keys:
            historical_without_removed = _without_keys(
                binding_input_payload,
                removed_keys,
            )
            compatibility = {
                "type": "legacy_removed_input_authority_keys",
                "removed_keys": removed_keys,
                "matches_current_after_removal": (
                    historical_without_removed == dict(current_input_payload)
                ),
            }
            if compatibility["matches_current_after_removal"]:
                compatibility["remediation"] = REMEDIATION_RECOMMEND_REGENERATE

    return {
        "special_offer_id": special_offer_id,
        "title": title,
        "current": not reasons,
        "reasons": reasons,
        "binding_generation_id": binding_generation_id,
        "binding_input_hash": binding_input_hash,
        "current_input_hash": current_input_hash,
        "binding_runtime_language": binding_runtime_language,
        "binding_moderation_status": binding_moderation_status,
        "compatibility": compatibility,
        "recommended_action": (
            None if not reasons else REMEDIATION_RECOMMEND_REGENERATE
        ),
    }


def build_currentness_report(
    statuses: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    items = [dict(status) for status in statuses]
    stale_items = [item for item in items if not bool(item.get("current"))]
    teacher_context_only_items = [
        item
        for item in stale_items
        if (item.get("compatibility") or {}).get("type")
        == "legacy_removed_input_authority_keys"
        and (item.get("compatibility") or {}).get("removed_keys")
        == ["teacher_context"]
        and (item.get("compatibility") or {}).get("matches_current_after_removal")
        is True
    ]
    core = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "candidate_count": len(items),
        "current_count": len(items) - len(stale_items),
        "stale_count": len(stale_items),
        "teacher_context_only_stale_count": len(teacher_context_only_items),
        "items": items,
    }
    return {
        **core,
        "report_hash": _stable_hash(core),
    }


async def build_active_prepared_sellable_currentness_report(
    conn: Any,
) -> dict[str, Any]:
    statuses: list[dict[str, Any]] = []
    for row in await _active_prepared_sellable_offer_rows(conn):
        special_offer_id = str(row["special_offer_id"])
        current_input_hash: str | None = None
        current_payload: Mapping[str, Any] | None = None
        try:
            package_input = await build_special_offer_package_description_input(
                conn,
                special_offer_id=special_offer_id,
            )
            current_input_hash = package_input.input_hash
            current_payload = package_input.payload
        except SpecialOfferDomainError as exc:
            statuses.append(
                {
                    "special_offer_id": special_offer_id,
                    "title": row.get("product_title"),
                    "current": False,
                    "reasons": ["current_input_unavailable"],
                    "input_error_code": exc.code,
                    "binding_generation_id": (
                        str(row["binding_generation_id"])
                        if row.get("binding_generation_id") is not None
                        else None
                    ),
                    "binding_input_hash": row.get("binding_input_hash"),
                    "current_input_hash": None,
                    "recommended_action": REMEDIATION_RECOMMEND_REGENERATE,
                }
            )
            continue

        binding_payload = row.get("binding_input_payload")
        if binding_payload is not None and not isinstance(binding_payload, Mapping):
            binding_payload = None
        statuses.append(
            classify_package_description_currentness(
                special_offer_id=special_offer_id,
                title=row.get("product_title"),
                current_input_hash=current_input_hash,
                current_input_payload=current_payload,
                binding_generation_id=(
                    str(row["binding_generation_id"])
                    if row.get("binding_generation_id") is not None
                    else None
                ),
                binding_input_hash=row.get("binding_input_hash"),
                binding_input_payload=binding_payload,
                binding_runtime_language=row.get("binding_runtime_language"),
                binding_moderation_status=row.get("binding_moderation_status"),
            )
        )
    return build_currentness_report(statuses)


async def _active_prepared_sellable_offer_rows(conn: Any) -> list[dict[str, Any]]:
    query = """
        select r.special_offer_id,
               r.product_title,
               b.generation_id as binding_generation_id,
               b.input_hash as binding_input_hash,
               b.runtime_language as binding_runtime_language,
               b.moderation_status as binding_moderation_status,
               g.input_payload as binding_input_payload
          from app.special_offer_prepare_readiness_surface as r
          left join app.special_offer_package_description_current_binding as b
            on b.special_offer_id = r.special_offer_id
          left join app.special_offer_package_description_generations as g
            on g.id = b.generation_id
         where lower(coalesce(r.lifecycle_status, '')) = 'active'
           and r.sellable is true
           and r.prepared_state_hash is not null
           and r.prepared_state_hash = r.state_hash
         order by r.product_title nulls last, r.special_offer_id
    """
    try:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            rows = await cur.fetchall()
    except PsycopgError as exc:
        raise SpecialOfferDomainError(
            "package_description_currentness_report_unavailable",
            status_code=503,
        ) from exc
    return [dict(row) for row in rows or []]


__all__ = [
    "LEGACY_REMOVED_INPUT_AUTHORITY_KEYS",
    "REMEDIATION_RECOMMEND_REGENERATE",
    "REPORT_SCHEMA_VERSION",
    "build_active_prepared_sellable_currentness_report",
    "build_currentness_report",
    "classify_package_description_currentness",
    "hash_package_description_input_payload",
]
