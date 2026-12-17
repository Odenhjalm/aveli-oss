from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID, uuid5

from ..config import settings
from ..repositories import intro_completion_special_offer_eligibilities as repo


from ..observability.unknown_values import observe_unknown_value

logger = logging.getLogger(__name__)

MODE_DISABLED = "disabled"
MODE_DRY_RUN = "dry_run"
MODE_MILESTONE_WRITE = "milestone_write"
MODE_WRITE = "write"

OUTCOME_ELIGIBLE_DRY_RUN = "eligible_dry_run"
OUTCOME_ELIGIBILITY_CREATED = "eligibility_created"
OUTCOME_SKIPPED_DISABLED = "skipped_disabled"
OUTCOME_SKIPPED_PREVIOUSLY_REVOKED = "skipped_previously_revoked"
OUTCOME_SKIPPED_OWNERSHIP_SUPPRESSED = "skipped_ownership_suppressed"
OUTCOME_SKIPPED_MISSING_OFFER_BINDING = "skipped_missing_offer_binding"
OUTCOME_SKIPPED_INVALID_OFFER_BINDING = "skipped_invalid_offer_binding"
OUTCOME_SKIPPED_MISSING_FAMILY_OFFER_BINDING = (
    "skipped_missing_family_offer_binding"
)
OUTCOME_SKIPPED_FAMILY_BINDING_DISABLED = "skipped_family_binding_disabled"
OUTCOME_SKIPPED_FAMILY_BINDING_NOT_WRITE_ENABLED = (
    "skipped_family_binding_not_write_enabled"
)
OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_ARCHIVED = (
    "skipped_family_binding_offer_archived"
)
OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY = (
    "skipped_family_binding_offer_not_ready"
)
OUTCOME_SKIPPED_FAMILY_BINDING_WRONG_FAMILY = (
    "skipped_family_binding_wrong_family"
)
OUTCOME_SKIPPED_FAMILY_BINDING_INTRO_COURSE_IN_PACKAGE = (
    "skipped_family_binding_intro_course_in_package"
)
OUTCOME_SKIPPED_FAMILY_BINDING_PROVIDER_MISSING = (
    "skipped_family_binding_provider_missing"
)
OUTCOME_SKIPPED_NON_INTRO = "skipped_non_intro"
OUTCOME_SKIPPED_PARTIAL_COMPLETION = "skipped_partial_completion"
OUTCOME_SKIPPED_FINAL_NOT_UNLOCKED = "skipped_final_not_unlocked"
OUTCOME_SKIPPED_EXISTING_ELIGIBILITY = "skipped_existing_eligibility"
OUTCOME_SKIPPED_UNACCEPTED_SOURCE_QUALITY = "skipped_unaccepted_source_quality"
OUTCOME_SKIPPED_INVALID_TRANSITION_WINDOW = "skipped_invalid_transition_window"
OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT = "skipped_invalid_intro_alignment"
OUTCOME_SKIPPED_MISSING_BASIS_REFERENCE = "skipped_missing_basis_reference"
OUTCOME_GENERATOR_ERROR = "generator_error"

_CONFIG_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_BASIS_VERSION = "intro_completion_special_offer_eligibility_basis_v1"
_MILESTONE_BASIS_VERSION = (
    "intro_transition_milestone_special_offer_eligibility_basis_v1"
)
_IDEMPOTENCY_VERSION = "intro_completion_special_offer_eligibility:v1"
_MILESTONE_IDEMPOTENCY_VERSION = (
    "intro_transition_milestone_special_offer_eligibility:v1"
)
_MILESTONE_TRIGGER_SOURCE = "intro_transition_milestone"
_FAMILY_BINDING_SOURCE_AUTHORITY = "premium_offer_family_binding"
_FAMILY_BINDING_OFFER_CONFIG_PREFIX = "premium_offer_family_binding:"
_SOURCE_ID_NAMESPACE = UUID("29fb1436-dc02-5b0c-84d6-5fc373c5e194")
_ELIGIBILITY_WINDOW = timedelta(days=7)
MILESTONE_ELIGIBILITY_ACCEPTED_SOURCE_QUALITIES = frozenset(
    {"runtime_grant", "enrollment_initial_unlock", "learner_open"}
)

WINDOW_ANCHOR_LEARNER_OPEN = "learner_open_v1"
_DEFAULT_ACCEPTED_MILESTONE_SOURCE_QUALITIES = (
    MILESTONE_ELIGIBILITY_ACCEPTED_SOURCE_QUALITIES
)
_MILESTONE_SOURCE_QUALITIES = frozenset(
    {
        "runtime_grant",
        "enrollment_initial_unlock",
        "legacy_backfill",
        "operator_accepted_historical",
        "learner_open",
        "unknown",
    }
)


@dataclass(frozen=True)
class OfferBinding:
    offer_config_id: str
    special_offer_id: str
    package_id: str | None = None
    campaign_id: str | None = None


@dataclass(frozen=True)
class FamilyBindingReadResult:
    binding: OfferBinding | None
    evidence: dict[str, Any] | None = None
    outcome: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class EligibilityGenerationResult:
    outcome: str
    mode: str
    trigger_source: str
    user_id: str
    course_id: str
    lesson_id: str | None = None
    completion_id: str | None = None
    intro_enrollment_id: str | None = None
    intro_course_id: str | None = None
    special_offer_id: str | None = None
    offer_config_id: str | None = None
    eligibility_id: str | None = None
    milestone_id: str | None = None
    basis_id: str | None = None
    course_shape_hash: str | None = None
    source_quality: str | None = None
    eligibility_started_at: datetime | None = None
    eligibility_ends_at: datetime | None = None
    completion_basis_hash: str | None = None
    idempotency_key_hash: str | None = None
    existing_eligibility_id: str | None = None
    detail: str | None = None

    def log_extra(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None
        }


def _normalized_mode() -> str:
    mode = str(
        getattr(settings, "intro_completion_special_offer_generation_mode", "")
        or MODE_DISABLED
    ).strip().lower()
    if mode in {MODE_DISABLED, MODE_DRY_RUN, MODE_MILESTONE_WRITE, MODE_WRITE}:
        return mode
    return MODE_DISABLED


def _milestone_write_enabled(mode: str) -> bool:
    return mode in {MODE_MILESTONE_WRITE, MODE_WRITE}


def _legacy_completion_disabled(mode: str) -> bool:
    return mode in {MODE_DISABLED, MODE_MILESTONE_WRITE}


def _optional_uuid(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    return str(UUID(normalized))


def _required_uuid(value: Any) -> str | None:
    try:
        return _optional_uuid(value)
    except ValueError:
        return None


def _optional_config_id(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    if _CONFIG_ID_RE.fullmatch(normalized) is None:
        return None
    return normalized


def _configured_offer_binding() -> tuple[OfferBinding | None, str | None]:
    raw_offer_config_id = getattr(
        settings,
        "intro_completion_special_offer_offer_config_id",
        None,
    )
    raw_special_offer_id = getattr(
        settings,
        "intro_completion_special_offer_special_offer_id",
        None,
    )
    raw_package_id = getattr(
        settings,
        "intro_completion_special_offer_package_id",
        None,
    )
    raw_campaign_id = getattr(
        settings,
        "intro_completion_special_offer_campaign_id",
        None,
    )
    offer_config_id = _optional_config_id(raw_offer_config_id)
    special_offer_id = _required_uuid(raw_special_offer_id)
    if not str(raw_offer_config_id or "").strip() or not str(
        raw_special_offer_id or ""
    ).strip():
        return None, "missing"
    if offer_config_id is None or special_offer_id is None:
        return None, "invalid"
    try:
        package_id = _optional_uuid(raw_package_id)
    except ValueError:
        return None, "invalid"
    campaign_id = _optional_config_id(raw_campaign_id)
    if package_id is not None and package_id != special_offer_id:
        return None, "invalid"
    if (
        raw_campaign_id is not None
        and str(raw_campaign_id).strip()
        and campaign_id is None
    ):
        return None, "invalid"
    return OfferBinding(
        offer_config_id=offer_config_id,
        special_offer_id=special_offer_id,
        package_id=package_id,
        campaign_id=campaign_id,
    ), None


def configured_offer_binding() -> tuple[OfferBinding | None, str | None]:
    return _configured_offer_binding()


def _normalized_milestone_source_qualities(
    accepted_source_qualities: Iterable[str] | None,
) -> frozenset[str]:
    if accepted_source_qualities is None:
        return _DEFAULT_ACCEPTED_MILESTONE_SOURCE_QUALITIES
    if isinstance(accepted_source_qualities, str):
        accepted_source_qualities = (accepted_source_qualities,)
    accepted = {
        str(value).strip()
        for value in accepted_source_qualities
        if str(value).strip()
    }
    return frozenset(accepted & _MILESTONE_SOURCE_QUALITIES)


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.astimezone(timezone.utc).isoformat()
    if isinstance(value, UUID):
        return str(value)
    return str(value)


def _canonical_hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _json_safe_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(payload, default=_json_default).encode("utf-8")
    return json.loads(encoded.decode("utf-8"))


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.astimezone(timezone.utc)
    raw = _text(value)
    if raw is None:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    aware = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return aware.astimezone(timezone.utc)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _payload_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return _json_safe_payload(dict(value))
    return {}


def _payload_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, Mapping):
            result.append(dict(item))
    return _json_safe_payload({"items": result})["items"]


def _milestone_basis_reference(
    milestone: Mapping[str, Any],
) -> tuple[str | None, str | None, dict[str, Any]]:
    source_evidence = _payload_mapping(milestone.get("source_evidence_snapshot"))
    basis = _payload_mapping(source_evidence.get("basis"))
    basis_id = _text(basis.get("basis_id")) or _text(basis.get("id"))
    course_shape_hash = (
        _text(basis.get("course_shape_hash"))
        or _text(source_evidence.get("basis_course_shape_hash"))
        or _text(source_evidence.get("course_shape_hash"))
    )
    return basis_id, course_shape_hash, basis


def _milestone_has_stable_basis_reference(milestone: Mapping[str, Any]) -> bool:
    basis_id, course_shape_hash, _basis = _milestone_basis_reference(milestone)
    if basis_id is not None or course_shape_hash is not None:
        return True
    return bool(
        _payload_list(milestone.get("enrollment_time_required_lesson_snapshot"))
    )


def _milestone_transition_window(milestone: Mapping[str, Any]) -> tuple[
    datetime | None,
    datetime | None,
    datetime | None,
]:
    observed_at = _coerce_datetime(milestone.get("observed_at"))
    started_at = _coerce_datetime(milestone.get("transition_window_started_at"))
    ends_at = _coerce_datetime(milestone.get("transition_window_ends_at"))
    return observed_at, started_at, ends_at


def _milestone_transition_window_valid(milestone: Mapping[str, Any]) -> bool:
    observed_at, started_at, ends_at = _milestone_transition_window(milestone)
    if observed_at is None or started_at is None or ends_at is None:
        return False
    return started_at == observed_at and ends_at == started_at + _ELIGIBILITY_WINDOW


def _milestone_intro_alignment_valid(milestone: Mapping[str, Any]) -> bool:
    user_id = _text(milestone.get("user_id"))
    course_id = _text(milestone.get("intro_course_id"))
    enrollment_id = _text(milestone.get("intro_enrollment_id"))
    if user_id is None or course_id is None or enrollment_id is None:
        return False
    return (
        _text(milestone.get("enrollment_user_id")) == user_id
        and _text(milestone.get("enrollment_course_id")) == course_id
        and _text(milestone.get("enrollment_source")) == "intro"
        and _text(milestone.get("required_enrollment_source")) == "intro"
    )


def _completion_id(completion: Mapping[str, Any] | None) -> str | None:
    if not isinstance(completion, Mapping):
        return None
    return _text(completion.get("id"))


def _lesson_id(completion: Mapping[str, Any] | None, fallback: str | None) -> str | None:
    if isinstance(completion, Mapping):
        value = _text(completion.get("lesson_id"))
        if value:
            return value
    return _text(fallback)


def _build_completion_basis(
    *,
    basis_candidate: Mapping[str, Any],
    binding: OfferBinding,
    trigger_source: str,
    trigger_lesson_id: str | None,
    completion: Mapping[str, Any] | None,
    evaluated_at: datetime,
) -> dict[str, Any]:
    required_lessons = list(basis_candidate.get("required_lessons") or [])
    completion_evidence = list(basis_candidate.get("completion_evidence") or [])
    return {
        "version": _BASIS_VERSION,
        "trigger_source": trigger_source,
        "trigger_evaluated_at": evaluated_at,
        "triggering_completion": {
            "completion_id": _completion_id(completion),
            "lesson_id": _lesson_id(completion, trigger_lesson_id),
            "completed_at": (
                completion.get("completed_at")
                if isinstance(completion, Mapping)
                else None
            ),
            "completion_source": (
                completion.get("completion_source")
                if isinstance(completion, Mapping)
                else None
            ),
        },
        "learner_id": str(basis_candidate["user_id"]),
        "intro_enrollment_id": str(basis_candidate["intro_enrollment_id"]),
        "intro_course_id": str(basis_candidate["intro_course_id"]),
        "enrollment": {
            "source": basis_candidate.get("enrollment_source"),
            "required_enrollment_source": basis_candidate.get(
                "required_enrollment_source"
            ),
            "granted_at": basis_candidate.get("granted_at"),
            "drip_started_at": basis_candidate.get("drip_started_at"),
            "current_unlock_position": basis_candidate.get(
                "current_unlock_position"
            ),
            "drip_mode": basis_candidate.get("drip_mode"),
        },
        "required_lessons": required_lessons,
        "required_lesson_count": int(
            basis_candidate.get("required_lesson_count") or 0
        ),
        "completion_evidence": completion_evidence,
        "completed_required_lesson_count": int(
            basis_candidate.get("completed_required_lesson_count") or 0
        ),
        "final_unlock_evidence": {
            "final_lesson_id": basis_candidate.get("final_lesson_id"),
            "final_lesson_position": basis_candidate.get("final_lesson_position"),
            "unlocked": bool(basis_candidate.get("final_lesson_unlocked")),
            "granted_at": basis_candidate.get("final_unlock_granted_at"),
            "grant_source": basis_candidate.get("final_unlock_grant_source"),
        },
        "offer_binding": asdict(binding),
    }


def _idempotency_hash(
    *,
    basis_candidate: Mapping[str, Any],
    binding: OfferBinding,
) -> str:
    key = "|".join(
        [
            _IDEMPOTENCY_VERSION,
            str(basis_candidate["user_id"]),
            str(basis_candidate["intro_enrollment_id"]),
            str(basis_candidate["intro_course_id"]),
            binding.offer_config_id,
            binding.special_offer_id,
            binding.package_id or "no_package",
            binding.campaign_id or "no_campaign",
        ]
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _eligibility_source_id(idempotency_key_hash: str) -> str:
    return str(uuid5(_SOURCE_ID_NAMESPACE, idempotency_key_hash))


def _milestone_idempotency_hash(
    *,
    milestone: Mapping[str, Any],
    binding: OfferBinding,
) -> str:
    return _canonical_hash(
        {
            "idempotency_version": _MILESTONE_IDEMPOTENCY_VERSION,
            "user_id": _text(milestone.get("user_id")),
            "intro_enrollment_id": _text(milestone.get("intro_enrollment_id")),
            "intro_course_id": _text(milestone.get("intro_course_id")),
            "milestone_id": _text(milestone.get("milestone_id"))
            or _text(milestone.get("id")),
            "offer_config_id": binding.offer_config_id,
            "special_offer_id": binding.special_offer_id,
            "package_id": binding.package_id or "no_package",
            "campaign_id": binding.campaign_id or "no_campaign",
        }
    )


def _build_milestone_basis_payload(
    *,
    milestone: Mapping[str, Any],
    binding: OfferBinding,
    evaluated_at: datetime,
    family_binding_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    basis_id, course_shape_hash, basis_reference = _milestone_basis_reference(
        milestone
    )
    observed_at, started_at, ends_at = _milestone_transition_window(milestone)
    final_lesson_identity_snapshot = _payload_mapping(
        milestone.get("final_lesson_identity_snapshot")
    )
    required_lesson_snapshot = _payload_list(
        milestone.get("enrollment_time_required_lesson_snapshot")
    )
    payload: dict[str, Any] = {
        "version": _MILESTONE_BASIS_VERSION,
        "source_authority": _MILESTONE_TRIGGER_SOURCE,
        "trigger_source": _MILESTONE_TRIGGER_SOURCE,
        "milestone_id": _text(milestone.get("milestone_id"))
        or _text(milestone.get("id")),
        "learner_id": _text(milestone.get("user_id")),
        "intro_enrollment_id": _text(milestone.get("intro_enrollment_id")),
        "intro_course_id": _text(milestone.get("intro_course_id")),
        "milestone_source_quality": _text(milestone.get("source_quality")),
        "observed_at": observed_at,
        "transition_window_started_at": started_at,
        "transition_window_ends_at": ends_at,
        "final_lesson_id": _text(milestone.get("final_lesson_id")),
        "final_lesson_position": milestone.get("final_lesson_position"),
        "final_lesson_identity_snapshot": final_lesson_identity_snapshot,
        "required_lesson_basis_snapshot": required_lesson_snapshot,
        "offer_binding": asdict(binding),
        "trigger_evaluated_at": evaluated_at,
    }
    if family_binding_evidence is not None:
        payload["premium_offer_family_binding"] = _json_safe_payload(
            dict(family_binding_evidence)
        )
    if basis_id is not None:
        payload["basis_id"] = basis_id
    if course_shape_hash is not None:
        payload["course_shape_hash"] = course_shape_hash
    if basis_reference:
        payload["basis_reference"] = basis_reference
    return _json_safe_payload(payload)


def _family_binding_offer_config_id(binding_id: str) -> str:
    return f"{_FAMILY_BINDING_OFFER_CONFIG_PREFIX}{binding_id}"


def _bool(value: Any) -> bool:
    return bool(value)


def _readiness_evidence(readiness: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "special_offer_id": _text(readiness.get("special_offer_id")),
        "lifecycle_status": _text(readiness.get("lifecycle_status")),
        "state_hash": _text(readiness.get("state_hash")),
        "prepared_state_hash": _text(readiness.get("prepared_state_hash")),
        "prepared_at": readiness.get("prepared_at"),
        "sellable": _bool(readiness.get("sellable")),
        "checkout_ready": _bool(readiness.get("checkout_ready")),
        "checkout_available": _bool(readiness.get("checkout_available")),
        "stripe_product_id_present": _text(readiness.get("stripe_product_id"))
        is not None,
        "active_stripe_price_id_present": _text(
            readiness.get("active_stripe_price_id")
        )
        is not None,
        "provider_price_mapping_exists": _bool(
            readiness.get("provider_price_mapping_exists")
        ),
    }


def _package_evidence(
    package_courses: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "course_count": len(package_courses),
        "course_ids": [
            _text(row.get("course_id"))
            for row in package_courses
            if _text(row.get("course_id")) is not None
        ],
        "course_group_ids": sorted(
            {
                _text(row.get("course_group_id"))
                for row in package_courses
                if _text(row.get("course_group_id")) is not None
            }
        ),
        "required_enrollment_sources": sorted(
            {
                _text(row.get("required_enrollment_source"))
                for row in package_courses
                if _text(row.get("required_enrollment_source")) is not None
            }
        ),
    }


async def _resolve_family_offer_binding_for_milestone(
    *,
    milestone: Mapping[str, Any],
    evaluation_mode: str,
    conn: Any | None,
) -> FamilyBindingReadResult:
    intro_course_id = _text(milestone.get("intro_course_id"))
    if intro_course_id is None:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT,
            detail="intro_course_id_missing",
        )

    intro_family = await repo.resolve_intro_course_family(
        intro_course_id=intro_course_id,
        conn=conn,
    )
    if intro_family is None or _text(intro_family.get("course_group_id")) is None:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT,
            detail="intro_course_family_missing",
        )

    course_group_id = _text(intro_family.get("course_group_id"))
    assert course_group_id is not None
    family_binding = await repo.load_active_premium_offer_family_binding(
        course_group_id=course_group_id,
        conn=conn,
    )
    if family_binding is None:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_MISSING_FAMILY_OFFER_BINDING,
            detail=f"course_group_id={course_group_id}",
        )

    binding_id = _text(family_binding.get("id"))
    special_offer_id = _text(family_binding.get("special_offer_id"))
    rollout_state = _text(family_binding.get("rollout_state"))
    package_id = _text(family_binding.get("package_id")) or special_offer_id
    if binding_id is None or special_offer_id is None or rollout_state is None:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail="family_binding_identity_incomplete",
        )

    if rollout_state == MODE_DISABLED:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_DISABLED,
            detail=f"binding_id={binding_id}",
        )
    if rollout_state not in {MODE_DRY_RUN, MODE_WRITE}:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_DISABLED,
            detail=f"rollout_state={rollout_state}",
        )
    if _milestone_write_enabled(evaluation_mode) and rollout_state != MODE_WRITE:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_NOT_WRITE_ENABLED,
            detail=f"rollout_state={rollout_state}",
        )

    readiness = await repo.load_family_binding_special_offer_readiness(
        special_offer_id=special_offer_id,
        conn=conn,
    )
    if readiness is None:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail="readiness_missing",
        )

    lifecycle_status = _text(readiness.get("lifecycle_status"))
    if lifecycle_status == "archived":
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_ARCHIVED,
            detail=f"binding_id={binding_id}",
        )
    if lifecycle_status != "active":
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail=f"lifecycle_status={lifecycle_status or 'missing'}",
        )

    if readiness.get("sellable") is not True:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail="offer_unsellable",
        )

    if readiness.get("checkout_ready") is not True:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail="checkout_not_ready",
        )

    if (
        _text(readiness.get("stripe_product_id")) is None
        or _text(readiness.get("active_stripe_price_id")) is None
        or readiness.get("provider_price_mapping_exists") is not True
    ):
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_PROVIDER_MISSING,
            detail="provider_mapping_missing",
        )

    package_courses = await repo.list_family_binding_package_courses(
        special_offer_id=special_offer_id,
        conn=conn,
    )
    if not package_courses:
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY,
            detail="package_empty",
        )

    if any(_text(row.get("course_id")) == intro_course_id for row in package_courses):
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_INTRO_COURSE_IN_PACKAGE,
            detail="intro_course_in_package",
        )

    intro_sources = {"intro", "intro_enrollment"}
    if any(
        _text(row.get("required_enrollment_source")) in intro_sources
        for row in package_courses
    ):
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_INTRO_COURSE_IN_PACKAGE,
            detail="intro_source_course_in_package",
        )

    if any(
        _text(row.get("course_group_id")) != course_group_id
        for row in package_courses
    ):
        return FamilyBindingReadResult(
            binding=None,
            outcome=OUTCOME_SKIPPED_FAMILY_BINDING_WRONG_FAMILY,
            detail="package_course_family_mismatch",
        )

    binding = OfferBinding(
        offer_config_id=_family_binding_offer_config_id(binding_id),
        special_offer_id=special_offer_id,
        package_id=package_id,
        campaign_id=_text(family_binding.get("campaign_id")),
    )
    evidence = {
        "source_authority": _FAMILY_BINDING_SOURCE_AUTHORITY,
        "binding_id": binding_id,
        "course_group_id": course_group_id,
        "rollout_state": rollout_state,
        "special_offer_id": special_offer_id,
        "package_id": package_id,
        "campaign_id": binding.campaign_id,
        "readiness": _readiness_evidence(readiness),
        "package": _package_evidence(package_courses),
    }
    return FamilyBindingReadResult(binding=binding, evidence=evidence)


def _event_metadata(
    *,
    mode: str,
    trigger_source: str,
    basis_candidate: Mapping[str, Any],
    binding: OfferBinding,
    completion_basis_hash: str,
    idempotency_key_hash: str,
) -> dict[str, Any]:
    return {
        "source_authority": "intro_completion_special_offer_eligibility",
        "mode": mode,
        "trigger_source": trigger_source,
        "learner_id": str(basis_candidate["user_id"]),
        "intro_enrollment_id": str(basis_candidate["intro_enrollment_id"]),
        "intro_course_id": str(basis_candidate["intro_course_id"]),
        "offer_config_id": binding.offer_config_id,
        "special_offer_id": binding.special_offer_id,
        "package_id": binding.package_id,
        "campaign_id": binding.campaign_id,
        "completion_basis_hash": completion_basis_hash,
        "idempotency_key_hash": idempotency_key_hash,
    }


def _milestone_event_metadata(
    *,
    mode: str,
    trigger_source: str,
    milestone: Mapping[str, Any],
    binding: OfferBinding,
    completion_basis_hash: str,
    idempotency_key_hash: str,
    family_binding_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = {
        "source_authority": "intro_completion_special_offer_eligibility",
        "mode": mode,
        "trigger_source": trigger_source,
        "eligibility_source_authority": _MILESTONE_TRIGGER_SOURCE,
        "milestone_id": _text(milestone.get("milestone_id"))
        or _text(milestone.get("id")),
        "learner_id": _text(milestone.get("user_id")),
        "intro_enrollment_id": _text(milestone.get("intro_enrollment_id")),
        "intro_course_id": _text(milestone.get("intro_course_id")),
        "offer_config_id": binding.offer_config_id,
        "special_offer_id": binding.special_offer_id,
        "package_id": binding.package_id,
        "campaign_id": binding.campaign_id,
        "completion_basis_hash": completion_basis_hash,
        "idempotency_key_hash": idempotency_key_hash,
    }
    if family_binding_evidence is not None:
        binding_id = _text(family_binding_evidence.get("binding_id"))
        course_group_id = _text(family_binding_evidence.get("course_group_id"))
        if binding_id is not None:
            metadata["premium_offer_family_binding_id"] = binding_id
        if course_group_id is not None:
            metadata["course_group_id"] = course_group_id
    return metadata


def _result(
    *,
    outcome: str,
    mode: str,
    trigger_source: str,
    user_id: str,
    course_id: str,
    lesson_id: str | None,
    completion: Mapping[str, Any] | None = None,
    binding: OfferBinding | None = None,
    basis_candidate: Mapping[str, Any] | None = None,
    eligibility_id: str | None = None,
    completion_basis_hash: str | None = None,
    idempotency_key_hash: str | None = None,
    existing_eligibility_id: str | None = None,
    detail: str | None = None,
) -> EligibilityGenerationResult:
    return EligibilityGenerationResult(
        outcome=outcome,
        mode=mode,
        trigger_source=trigger_source,
        user_id=user_id,
        course_id=course_id,
        lesson_id=lesson_id,
        completion_id=_completion_id(completion),
        intro_enrollment_id=(
            str(basis_candidate["intro_enrollment_id"])
            if basis_candidate is not None
            and basis_candidate.get("intro_enrollment_id") is not None
            else None
        ),
        intro_course_id=(
            str(basis_candidate["intro_course_id"])
            if basis_candidate is not None
            and basis_candidate.get("intro_course_id") is not None
            else None
        ),
        special_offer_id=binding.special_offer_id if binding else None,
        offer_config_id=binding.offer_config_id if binding else None,
        eligibility_id=eligibility_id,
        completion_basis_hash=completion_basis_hash,
        idempotency_key_hash=idempotency_key_hash,
        existing_eligibility_id=existing_eligibility_id,
        detail=detail,
    )


def _milestone_result(
    *,
    outcome: str,
    mode: str,
    trigger_source: str,
    milestone: Mapping[str, Any],
    binding: OfferBinding | None = None,
    eligibility_id: str | None = None,
    completion_basis_hash: str | None = None,
    idempotency_key_hash: str | None = None,
    existing_eligibility_id: str | None = None,
    detail: str | None = None,
) -> EligibilityGenerationResult:
    basis_id, course_shape_hash, _basis = _milestone_basis_reference(milestone)
    _observed_at, started_at, ends_at = _milestone_transition_window(milestone)
    return EligibilityGenerationResult(
        outcome=outcome,
        mode=mode,
        trigger_source=trigger_source,
        user_id=_text(milestone.get("user_id")) or "",
        course_id=_text(milestone.get("intro_course_id")) or "",
        intro_enrollment_id=_text(milestone.get("intro_enrollment_id")),
        intro_course_id=_text(milestone.get("intro_course_id")),
        special_offer_id=binding.special_offer_id if binding else None,
        offer_config_id=binding.offer_config_id if binding else None,
        eligibility_id=eligibility_id,
        milestone_id=_text(milestone.get("milestone_id"))
        or _text(milestone.get("id")),
        basis_id=basis_id,
        course_shape_hash=course_shape_hash,
        source_quality=_text(milestone.get("source_quality")),
        eligibility_started_at=started_at,
        eligibility_ends_at=ends_at,
        completion_basis_hash=completion_basis_hash,
        idempotency_key_hash=idempotency_key_hash,
        existing_eligibility_id=existing_eligibility_id,
        detail=detail,
    )


def _log_result(result: EligibilityGenerationResult) -> None:
    level = (
        logging.ERROR if result.outcome == OUTCOME_GENERATOR_ERROR else logging.INFO
    )
    logger.log(
        level,
        "INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_GENERATION",
        extra=result.log_extra(),
    )


async def evaluate_after_intro_transition_milestone(
    *,
    milestone: Mapping[str, Any],
    trigger_source: str = "intro_transition_milestone_reconciliation",
    evaluated_at: datetime | None = None,
    accepted_source_qualities: Iterable[str] | None = None,
    window_override: tuple[datetime, datetime] | None = None,
    conn: Any | None = None,
) -> EligibilityGenerationResult:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
        )
        _log_result(result)
        return result

    evaluated_at = (evaluated_at or datetime.now(timezone.utc)).astimezone(
        timezone.utc
    )

    if not _milestone_intro_alignment_valid(milestone):
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
        )
        _log_result(result)
        return result

    accepted = _normalized_milestone_source_qualities(accepted_source_qualities)
    source_quality = _text(milestone.get("source_quality"))
    if source_quality not in accepted:
        if source_quality not in _MILESTONE_SOURCE_QUALITIES:
            observe_unknown_value(
                surface="intro_completion_offer.milestone_source_quality",
                field="source_quality",
                value=source_quality,
                known_values=_MILESTONE_SOURCE_QUALITIES,
                context={"trigger_source": trigger_source},
            )
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_UNACCEPTED_SOURCE_QUALITY,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            detail=f"source_quality={source_quality or 'missing'}",
        )
        _log_result(result)
        return result

    if not _milestone_transition_window_valid(milestone):
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_INVALID_TRANSITION_WINDOW,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
        )
        _log_result(result)
        return result

    _observed_at, started_at, ends_at = _milestone_transition_window(milestone)
    if window_override is not None:
        started_at, ends_at = window_override
    if (
        _milestone_write_enabled(mode)
        and started_at is not None
        and ends_at is not None
        and not (started_at <= evaluated_at < ends_at)
    ):
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_INVALID_TRANSITION_WINDOW,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            detail="transition_window_expired",
        )
        _log_result(result)
        return result

    if not _milestone_has_stable_basis_reference(milestone):
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_MISSING_BASIS_REFERENCE,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
        )
        _log_result(result)
        return result

    revoked_tombstone = await repo.get_revoked_eligibility_for_intro_enrollment(
        user_id=_text(milestone.get("user_id")) or "",
        intro_enrollment_id=_text(milestone.get("intro_enrollment_id")) or "",
        conn=conn,
    )
    if revoked_tombstone is not None:
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_PREVIOUSLY_REVOKED,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            detail=f"revoked_eligibility_id={revoked_tombstone.get('id')}",
        )
        _log_result(result)
        return result

    family_binding_result = await _resolve_family_offer_binding_for_milestone(
        milestone=milestone,
        evaluation_mode=mode,
        conn=conn,
    )
    if family_binding_result.binding is None:
        result = _milestone_result(
            outcome=family_binding_result.outcome
            or OUTCOME_SKIPPED_MISSING_FAMILY_OFFER_BINDING,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            detail=family_binding_result.detail,
        )
        _log_result(result)
        return result

    binding = family_binding_result.binding

    suppression_course_group_id = _text(
        (family_binding_result.evidence or {}).get("course_group_id")
    )
    if suppression_course_group_id is not None:
        suppressed = await repo.read_intro_offer_ownership_suppression(
            user_id=_text(milestone.get("user_id")) or "",
            course_group_id=suppression_course_group_id,
            conn=conn,
        )
        if suppressed:
            result = _milestone_result(
                outcome=OUTCOME_SKIPPED_OWNERSHIP_SUPPRESSED,
                mode=mode,
                trigger_source=trigger_source,
                milestone=milestone,
                detail=f"course_group_id={suppression_course_group_id}",
            )
            _log_result(result)
            return result

    completion_basis = _build_milestone_basis_payload(
        milestone=milestone,
        binding=binding,
        evaluated_at=evaluated_at,
        family_binding_evidence=family_binding_result.evidence,
    )
    # Anchor the window to the learner's action.
    if (
        _text(milestone.get("source_quality")) == "learner_open"
        or window_override is not None
    ):
        completion_basis["window_anchor"] = WINDOW_ANCHOR_LEARNER_OPEN
        completion_basis["window_started_at"] = _json_default(started_at)
        completion_basis["window_ends_at"] = _json_default(ends_at)
    completion_basis_hash = _canonical_hash(completion_basis)
    idempotency_key_hash = _milestone_idempotency_hash(
        milestone=milestone,
        binding=binding,
    )
    user_id = _text(milestone.get("user_id"))
    intro_enrollment_id = _text(milestone.get("intro_enrollment_id"))
    intro_course_id = _text(milestone.get("intro_course_id"))
    if user_id is None or intro_enrollment_id is None or intro_course_id is None:
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            binding=binding,
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
        )
        _log_result(result)
        return result

    existing = await repo.get_eligibility_by_replay_identity(
        idempotency_key_hash=idempotency_key_hash,
        user_id=user_id,
        intro_enrollment_id=intro_enrollment_id,
        offer_config_id=binding.offer_config_id,
        conn=conn,
    )
    if existing is not None:
        if _milestone_write_enabled(mode):
            await repo.record_eligibility_event(
                eligibility_id=str(existing["id"]),
                event_type="generation_replayed",
                previous_state=str(existing["state"]),
                next_state=str(existing["state"]),
                idempotency_key_hash=idempotency_key_hash,
                event_metadata=_milestone_event_metadata(
                    mode=mode,
                    trigger_source=trigger_source,
                    milestone=milestone,
                    binding=binding,
                    completion_basis_hash=completion_basis_hash,
                    idempotency_key_hash=idempotency_key_hash,
                    family_binding_evidence=family_binding_result.evidence,
                ),
                conn=conn,
            )
        result = _milestone_result(
            outcome=OUTCOME_SKIPPED_EXISTING_ELIGIBILITY,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            binding=binding,
            eligibility_id=str(existing["id"]),
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            existing_eligibility_id=str(existing["id"]),
        )
        _log_result(result)
        return result

    if _milestone_write_enabled(mode):
        eligibility_id = _eligibility_source_id(idempotency_key_hash)
        assert started_at is not None
        assert ends_at is not None
        persisted, created = await repo.create_eligibility_if_absent(
            eligibility_id=eligibility_id,
            user_id=user_id,
            intro_enrollment_id=intro_enrollment_id,
            intro_course_id=intro_course_id,
            special_offer_id=binding.special_offer_id,
            package_id=binding.package_id,
            offer_config_id=binding.offer_config_id,
            campaign_id=binding.campaign_id,
            completion_basis=completion_basis,
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            eligibility_started_at=started_at,
            eligibility_ends_at=ends_at,
            event_metadata=_milestone_event_metadata(
                mode=mode,
                trigger_source=trigger_source,
                milestone=milestone,
                binding=binding,
                completion_basis_hash=completion_basis_hash,
                idempotency_key_hash=idempotency_key_hash,
                family_binding_evidence=family_binding_result.evidence,
            ),
            conn=conn,
        )
        result = _milestone_result(
            outcome=(
                OUTCOME_ELIGIBILITY_CREATED
                if created
                else OUTCOME_SKIPPED_EXISTING_ELIGIBILITY
            ),
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            binding=binding,
            eligibility_id=str(persisted["id"]),
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            existing_eligibility_id=(None if created else str(persisted["id"])),
        )
        _log_result(result)
        return result

    result = _milestone_result(
        outcome=OUTCOME_ELIGIBLE_DRY_RUN,
        mode=mode,
        trigger_source=trigger_source,
        milestone=milestone,
        binding=binding,
        completion_basis_hash=completion_basis_hash,
        idempotency_key_hash=idempotency_key_hash,
    )
    _log_result(result)
    return result


async def evaluate_after_intro_transition_milestone_safely(
    *,
    milestone: Mapping[str, Any],
    trigger_source: str = "intro_transition_milestone_reconciliation",
    evaluated_at: datetime | None = None,
    accepted_source_qualities: Iterable[str] | None = None,
    window_override: tuple[datetime, datetime] | None = None,
    conn: Any | None = None,
) -> EligibilityGenerationResult:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        return await evaluate_after_intro_transition_milestone(
            milestone=milestone,
            trigger_source=trigger_source,
            evaluated_at=evaluated_at,
            accepted_source_qualities=accepted_source_qualities,
            window_override=window_override,
            conn=conn,
        )
    try:
        return await evaluate_after_intro_transition_milestone(
            milestone=milestone,
            trigger_source=trigger_source,
            evaluated_at=evaluated_at,
            accepted_source_qualities=accepted_source_qualities,
            window_override=window_override,
            conn=conn,
        )
    except Exception as exc:
        result = _milestone_result(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            milestone=milestone,
            detail=exc.__class__.__name__,
        )
        logger.exception(
            "INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_GENERATION_ERROR",
            extra=result.log_extra(),
        )
        return result


async def reconcile_intro_transition_milestone_special_offer_eligibility(
    *,
    limit: int = 100,
    accepted_source_qualities: Iterable[str] | None = None,
    evaluated_at: datetime | None = None,
    conn: Any | None = None,
) -> list[EligibilityGenerationResult]:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        return []
    if mode not in {MODE_DRY_RUN, MODE_MILESTONE_WRITE}:
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_MILESTONE_RECONCILIATION_BLOCKED",
            extra={
                "mode": mode,
                "reason": "milestone_reconciliation_unsupported_mode",
            },
        )
        return []

    page_size = repo.milestone_candidate_page_size(limit)
    open_at = (
        (evaluated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if _milestone_write_enabled(mode)
        else None
    )
    results: list[EligibilityGenerationResult] = []
    after: tuple[datetime, str] | None = None
    while True:
        milestones = await repo.list_intro_transition_milestone_eligibility_candidates(
            limit=page_size,
            open_at=open_at,
            after=after,
            conn=conn,
        )
        for milestone in milestones:
            results.append(
                await evaluate_after_intro_transition_milestone_safely(
                    milestone=milestone,
                    trigger_source="intro_transition_milestone_reconciliation",
                    evaluated_at=evaluated_at,
                    accepted_source_qualities=accepted_source_qualities,
                    conn=conn,
                )
            )
        if len(milestones) < page_size:
            break
        last_created_at = milestones[-1].get("milestone_created_at")
        last_milestone_id = _text(milestones[-1].get("milestone_id"))
        # A page that does not move the keyset forward would repeat itself.
        if (
            last_created_at is None
            or last_milestone_id is None
            or (last_created_at, last_milestone_id) == after
        ):
            break
        after = (last_created_at, last_milestone_id)
    from collections import Counter

    outcome_counts = Counter(result.outcome for result in results)
    logger.info(
        "INTRO_COMPLETION_SPECIAL_OFFER_MILESTONE_RECONCILIATION_RUN",
        extra={
            "mode": mode,
            "evaluated_count": len(results),
            "outcome_counts": dict(outcome_counts),
        },
    )
    return results


# Retain the former dry-run name for compatibility.
reconcile_intro_transition_milestone_special_offer_eligibility_dry_run = (
    reconcile_intro_transition_milestone_special_offer_eligibility
)


async def evaluate_after_lesson_completion(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str | None = None,
    completion: Mapping[str, Any] | None = None,
    trigger_source: str,
    evaluated_at: datetime | None = None,
    conn: Any,
) -> EligibilityGenerationResult:
    mode = _normalized_mode()
    normalized_lesson_id = _lesson_id(completion, lesson_id)
    if _legacy_completion_disabled(mode):
        result = _result(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
        )
        _log_result(result)
        return result

    binding, binding_error = _configured_offer_binding()
    if binding is None:
        result = _result(
            outcome=(
                OUTCOME_SKIPPED_INVALID_OFFER_BINDING
                if binding_error == "invalid"
                else OUTCOME_SKIPPED_MISSING_OFFER_BINDING
            ),
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
        )
        _log_result(result)
        return result

    if not await repo.special_offer_exists(
        special_offer_id=binding.special_offer_id,
        conn=conn,
    ):
        result = _result(
            outcome=OUTCOME_SKIPPED_INVALID_OFFER_BINDING,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
        )
        _log_result(result)
        return result

    basis_candidate = await repo.load_intro_completion_basis_candidate(
        user_id=user_id,
        course_id=course_id,
        conn=conn,
    )
    if basis_candidate is None:
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            detail="intro_enrollment_missing",
        )
        _log_result(result)
        return result

    if (
        basis_candidate.get("required_enrollment_source") != "intro"
        or basis_candidate.get("enrollment_source") != "intro"
    ):
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            basis_candidate=basis_candidate,
        )
        _log_result(result)
        return result

    required_count = int(basis_candidate.get("required_lesson_count") or 0)
    completed_count = int(
        basis_candidate.get("completed_required_lesson_count") or 0
    )
    if required_count <= 0 or completed_count < required_count:
        result = _result(
            outcome=OUTCOME_SKIPPED_PARTIAL_COMPLETION,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            basis_candidate=basis_candidate,
            detail=f"{completed_count}/{required_count}",
        )
        _log_result(result)
        return result

    if basis_candidate.get("final_lesson_unlocked") is not True:
        result = _result(
            outcome=OUTCOME_SKIPPED_FINAL_NOT_UNLOCKED,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            basis_candidate=basis_candidate,
        )
        _log_result(result)
        return result

    evaluated_at = evaluated_at or datetime.now(timezone.utc)
    completion_basis = _json_safe_payload(
        _build_completion_basis(
            basis_candidate=basis_candidate,
            binding=binding,
            trigger_source=trigger_source,
            trigger_lesson_id=normalized_lesson_id,
            completion=completion,
            evaluated_at=evaluated_at,
        )
    )
    completion_basis_hash = _canonical_hash(completion_basis)
    idempotency_key_hash = _idempotency_hash(
        basis_candidate=basis_candidate,
        binding=binding,
    )
    existing = await repo.get_eligibility_by_replay_identity(
        idempotency_key_hash=idempotency_key_hash,
        user_id=str(basis_candidate["user_id"]),
        intro_enrollment_id=str(basis_candidate["intro_enrollment_id"]),
        offer_config_id=binding.offer_config_id,
        conn=conn,
    )
    if existing is not None:
        if mode == MODE_WRITE:
            await repo.record_eligibility_event(
                eligibility_id=str(existing["id"]),
                event_type="generation_replayed",
                previous_state=str(existing["state"]),
                next_state=str(existing["state"]),
                idempotency_key_hash=idempotency_key_hash,
                event_metadata=_event_metadata(
                    mode=mode,
                    trigger_source=trigger_source,
                    basis_candidate=basis_candidate,
                    binding=binding,
                    completion_basis_hash=completion_basis_hash,
                    idempotency_key_hash=idempotency_key_hash,
                ),
                conn=conn,
            )
        result = _result(
            outcome=OUTCOME_SKIPPED_EXISTING_ELIGIBILITY,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            basis_candidate=basis_candidate,
            eligibility_id=str(existing["id"]),
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            existing_eligibility_id=str(existing["id"]),
        )
        _log_result(result)
        return result

    if mode == MODE_WRITE:
        eligibility_id = _eligibility_source_id(idempotency_key_hash)
        eligibility_started_at = evaluated_at
        eligibility_ends_at = eligibility_started_at + _ELIGIBILITY_WINDOW
        persisted, created = await repo.create_eligibility_if_absent(
            eligibility_id=eligibility_id,
            user_id=str(basis_candidate["user_id"]),
            intro_enrollment_id=str(basis_candidate["intro_enrollment_id"]),
            intro_course_id=str(basis_candidate["intro_course_id"]),
            special_offer_id=binding.special_offer_id,
            package_id=binding.package_id,
            offer_config_id=binding.offer_config_id,
            campaign_id=binding.campaign_id,
            completion_basis=completion_basis,
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            eligibility_started_at=eligibility_started_at,
            eligibility_ends_at=eligibility_ends_at,
            event_metadata=_event_metadata(
                mode=mode,
                trigger_source=trigger_source,
                basis_candidate=basis_candidate,
                binding=binding,
                completion_basis_hash=completion_basis_hash,
                idempotency_key_hash=idempotency_key_hash,
            ),
            conn=conn,
        )
        result = _result(
            outcome=(
                OUTCOME_ELIGIBILITY_CREATED
                if created
                else OUTCOME_SKIPPED_EXISTING_ELIGIBILITY
            ),
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            binding=binding,
            basis_candidate=basis_candidate,
            eligibility_id=str(persisted["id"]),
            completion_basis_hash=completion_basis_hash,
            idempotency_key_hash=idempotency_key_hash,
            existing_eligibility_id=(None if created else str(persisted["id"])),
        )
        _log_result(result)
        return result

    result = _result(
        outcome=OUTCOME_ELIGIBLE_DRY_RUN,
        mode=mode,
        trigger_source=trigger_source,
        user_id=user_id,
        course_id=course_id,
        lesson_id=normalized_lesson_id,
        completion=completion,
        binding=binding,
        basis_candidate=basis_candidate,
        completion_basis_hash=completion_basis_hash,
        idempotency_key_hash=idempotency_key_hash,
    )
    _log_result(result)
    return result


async def evaluate_after_lesson_completion_safely(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str | None = None,
    completion: Mapping[str, Any] | None = None,
    trigger_source: str,
    evaluated_at: datetime | None = None,
    conn: Any,
) -> EligibilityGenerationResult:
    mode = _normalized_mode()
    normalized_lesson_id = _lesson_id(completion, lesson_id)
    if _legacy_completion_disabled(mode):
        result = _result(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
        )
        _log_result(result)
        return result

    try:
        async with conn.transaction():  # type: ignore[attr-defined]
            return await evaluate_after_lesson_completion(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                completion=completion,
                trigger_source=trigger_source,
                evaluated_at=evaluated_at,
                conn=conn,
            )
    except Exception as exc:
        result = _result(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            user_id=user_id,
            course_id=course_id,
            lesson_id=normalized_lesson_id,
            completion=completion,
            detail=exc.__class__.__name__,
        )
        logger.exception(
            "INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_GENERATION_ERROR",
            extra=result.log_extra(),
        )
        return result


__all__ = [
    "EligibilityGenerationResult",
    "MILESTONE_ELIGIBILITY_ACCEPTED_SOURCE_QUALITIES",
    "MODE_DISABLED",
    "MODE_DRY_RUN",
    "MODE_MILESTONE_WRITE",
    "MODE_WRITE",
    "OUTCOME_ELIGIBLE_DRY_RUN",
    "OUTCOME_ELIGIBILITY_CREATED",
    "OUTCOME_GENERATOR_ERROR",
    "OUTCOME_SKIPPED_DISABLED",
    "OUTCOME_SKIPPED_EXISTING_ELIGIBILITY",
    "OUTCOME_SKIPPED_FAMILY_BINDING_DISABLED",
    "OUTCOME_SKIPPED_FAMILY_BINDING_INTRO_COURSE_IN_PACKAGE",
    "OUTCOME_SKIPPED_FAMILY_BINDING_NOT_WRITE_ENABLED",
    "OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_ARCHIVED",
    "OUTCOME_SKIPPED_FAMILY_BINDING_OFFER_NOT_READY",
    "OUTCOME_SKIPPED_FAMILY_BINDING_PROVIDER_MISSING",
    "OUTCOME_SKIPPED_FAMILY_BINDING_WRONG_FAMILY",
    "OUTCOME_SKIPPED_FINAL_NOT_UNLOCKED",
    "OUTCOME_SKIPPED_INVALID_OFFER_BINDING",
    "OUTCOME_SKIPPED_INVALID_INTRO_ALIGNMENT",
    "OUTCOME_SKIPPED_INVALID_TRANSITION_WINDOW",
    "OUTCOME_SKIPPED_MISSING_BASIS_REFERENCE",
    "OUTCOME_SKIPPED_MISSING_FAMILY_OFFER_BINDING",
    "OUTCOME_SKIPPED_MISSING_OFFER_BINDING",
    "OUTCOME_SKIPPED_NON_INTRO",
    "OUTCOME_SKIPPED_PARTIAL_COMPLETION",
    "OUTCOME_SKIPPED_UNACCEPTED_SOURCE_QUALITY",
    "OfferBinding",
    "configured_offer_binding",
    "evaluate_after_intro_transition_milestone",
    "evaluate_after_intro_transition_milestone_safely",
    "evaluate_after_lesson_completion",
    "evaluate_after_lesson_completion_safely",
    "reconcile_intro_transition_milestone_special_offer_eligibility",
    "reconcile_intro_transition_milestone_special_offer_eligibility_dry_run",
]
