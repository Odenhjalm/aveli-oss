"""Canonical, personal-data-free input for occurrence letter generation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo
from .education_package_copy_service import copy_facts


GENERATION_PROFILE = "teacher_offer_campaign_occurrence_sequence_v1"
INPUT_SCHEMA_VERSION = "teacher_offer_campaign_occurrence_sequence_input_v2"
RUNTIME_LANGUAGE = "sv-SE"
STOCKHOLM = ZoneInfo("Europe/Stockholm")


@dataclass(frozen=True, slots=True)
class TeacherOfferCampaignGenerationInput:
    payload: dict[str, Any]
    input_hash: str


def canonical_generation_input_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def hash_generation_input(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        canonical_generation_input_json(payload).encode("utf-8")
    ).hexdigest()


def build_generation_input(
    *,
    campaign: Mapping[str, Any],
    occurrences: Sequence[Mapping[str, Any]],
    package_description: str,
    package_lineage: Mapping[str, Any],
    package_context: Mapping[str, Any],
    targets: Mapping[str, Mapping[str, Any]],
) -> TeacherOfferCampaignGenerationInput:
    ordered = sorted(
        occurrences,
        key=lambda row: (int(row["ordinal"]), str(row["id"])),
    )
    total = len(ordered)
    if total < 1 or total > 365:
        raise ValueError("campaign generation requires 1-365 occurrences")

    starts_at = _aware_datetime(campaign["starts_at"])
    ends_at = _aware_datetime(campaign["ends_at"])
    end_local = ends_at.astimezone(STOCKHOLM)
    facts: list[dict[str, Any]] = []
    for row in ordered:
        occurrence_id = str(row["id"])
        target = targets[occurrence_id]
        due_at = _aware_datetime(row["due_at"])
        send_until_at = _aware_datetime(row["send_until_at"])
        remaining_seconds = max(0, int((ends_at - due_at).total_seconds()))
        remaining_days, remainder = divmod(remaining_seconds, 24 * 60 * 60)
        remaining_hours, remainder = divmod(remainder, 60 * 60)
        remaining_minutes = remainder // 60
        facts.append(
            {
                "occurrence_id": occurrence_id,
                "ordinal": int(row["ordinal"]),
                "total": total,
                "stockholm_local_date": str(row["stockholm_local_date"]),
                "stockholm_local_time": _time_text(row["stockholm_local_time"]),
                "timezone": "Europe/Stockholm",
                "due_at": due_at.isoformat(),
                "send_until_at": send_until_at.isoformat(),
                "expected_content_revision": int(target["content_revision"]),
                "expected_content_hash": target.get("content_hash"),
                "protection_class": str(target["protection_class"]),
                "campaign_end_stockholm_date": end_local.date().isoformat(),
                "campaign_end_stockholm_time": end_local.time().replace(
                    tzinfo=None, microsecond=0
                ).isoformat(),
                "remaining_seconds": remaining_seconds,
                "remaining_days": remaining_days,
                "remaining_hours": remaining_hours,
                "remaining_minutes": remaining_minutes,
                "is_final_occurrence": int(row["ordinal"]) == total,
                "campaign_end_inside_authorized_send_window": (
                    due_at <= ends_at <= send_until_at
                ),
            }
        )

    safe_courses = []
    for raw in list(package_context.get("selected_courses") or []):
        course = raw if isinstance(raw, Mapping) else {}
        safe_courses.append(
            {
                "course_id": str(course.get("course_id") or ""),
                "selection_position": int(course.get("selection_position") or 0),
                "title": str(course.get("title") or "").strip(),
                "family_name": (
                    str(course.get("family_name") or "").strip() or None
                ),
            }
        )

    product = package_context.get("product")
    product = product if isinstance(product, Mapping) else {}
    approved_description = {
        "source_kind": str(package_lineage["source_kind"]),
        "text_hash": str(package_lineage["text_hash"]),
        "text": str(package_description),
        "moderation_evidence_id": str(package_lineage["moderation_evidence_id"]),
    }
    for key in ("generation_id", "input_hash", "binding_event_id"):
        value = package_lineage.get(key)
        if value is not None:
            approved_description[key] = str(value)

    education_facts = copy_facts(package_context.get("education_facts") or {})
    payload = {
        "schema_version": INPUT_SCHEMA_VERSION,
        "generation_profile": GENERATION_PROFILE,
        "runtime_language": RUNTIME_LANGUAGE,
        "campaign": {
            "campaign_id": str(campaign["id"]),
            "special_offer_id": str(campaign["special_offer_id"]),
            "lifecycle_status": "draft",
            "starts_at": starts_at.isoformat(),
            "ends_at": ends_at.isoformat(),
            "schedule_revision": int(campaign["occurrence_schedule_revision"]),
            "schedule_hash": str(campaign["occurrence_schedule_hash"]),
        },
        "package": {
            "product": {
                "title": str(product.get("title") or "").strip(),
                "tagline": str(product.get("tagline") or "").strip() or None,
            },
            "selected_courses": safe_courses,
            **({"education_facts": education_facts} if education_facts else {}),
            "approved_description": approved_description,
        },
        "cta": {
            "destination_kind": "special_offer",
            "special_offer_id": str(campaign["special_offer_id"]),
            "label_max_length": 40,
        },
        "field_limits": {
            "subject": 160,
            "heading": 120,
            "body": 4000,
            "closing": 400,
            "cta_label": 40,
        },
        "occurrences": facts,
        "target_occurrence_ids": [
            fact["occurrence_id"]
            for fact in facts
            if fact["protection_class"] in {"empty", "confirmed_generated"}
        ],
    }
    return TeacherOfferCampaignGenerationInput(
        payload=payload,
        input_hash=hash_generation_input(payload),
    )


def _aware_datetime(value: Any) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("campaign generation timestamps must be timezone-aware")
    return parsed


def _time_text(value: Any) -> str:
    if hasattr(value, "replace") and not isinstance(value, str):
        return value.replace(tzinfo=None, microsecond=0).isoformat()
    return str(value).split("+")[0].split("-")[0][:8]


__all__ = [
    "GENERATION_PROFILE",
    "INPUT_SCHEMA_VERSION",
    "RUNTIME_LANGUAGE",
    "TeacherOfferCampaignGenerationInput",
    "build_generation_input",
    "canonical_generation_input_json",
    "hash_generation_input",
]
