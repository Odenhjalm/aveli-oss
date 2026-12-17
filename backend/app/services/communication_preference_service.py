from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_preferences as preference_repo
from ..schemas.communication_preferences import (
    CommunicationPreferenceCapabilityClassification,
    CommunicationPreferenceLifecycleTransitionRequest,
    CommunicationPreferenceMutationResponse,
    CommunicationPreferenceResponse,
    CommunicationPreferenceSetRequest,
    CommunicationPreferenceSummary,
)
from . import communication_governance_service


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.6"
AUTHORITY_OWNER = "backend_delivery_preferences_authority"


class CommunicationPreferenceError(RuntimeError):
    pass


class CommunicationPreferenceNotFoundError(CommunicationPreferenceError):
    pass


class CommunicationPreferenceConflictError(CommunicationPreferenceError):
    pass


class CommunicationPreferenceValidationError(
    CommunicationPreferenceError,
    ValueError,
):
    pass


_TERMINAL_STATUSES = {"revoked", "historical"}
_ALLOWED_TRANSITIONS = {
    "active": {"changed", "revoked", "inherited", "overridden_by_policy", "historical"},
    "changed": {"active", "revoked", "overridden_by_policy", "historical"},
    "inherited": {"active", "changed", "revoked", "overridden_by_policy", "historical"},
    "overridden_by_policy": {"active", "changed", "revoked", "historical"},
    "revoked": {"historical"},
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    return value


def _sha256_canonical(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _jsonable(dict(value)),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _id_set(records: tuple[Any, ...]) -> set[str]:
    return {str(record.id) for record in records}


def _preference_key(payload: CommunicationPreferenceSetRequest) -> str:
    if payload.preference_key:
        return payload.preference_key
    if payload.preference_scope == "communication_category":
        return f"communication_category:{payload.communication_category}"
    if payload.preference_scope == "channel":
        return f"channel:{payload.channel_ref}"
    if payload.preference_scope == "priority":
        return "priority:default"
    if payload.preference_scope == "channel_category":
        return "channel_category:default"
    if payload.preference_scope == "future_user_choice":
        return "future_user_choice:default"
    return "global"


def _request_fingerprint(payload: CommunicationPreferenceSetRequest) -> str:
    return _sha256_canonical(
        {
            "action": "set_communication_preference",
            "subject_id": payload.subject_id,
            "preference_scope": payload.preference_scope,
            "preference_key": _preference_key(payload),
            "communication_category": payload.communication_category,
            "channel_ref": payload.channel_ref,
            "allowed_channels": payload.allowed_channels,
            "disabled_channels": payload.disabled_channels,
            "priority_overrides": payload.priority_overrides,
            "delivery_windows": payload.delivery_windows,
            "quiet_hours": payload.quiet_hours,
            "digest_participation": payload.digest_participation,
            "policy_override_ref": payload.policy_override_ref,
            "source_kind": payload.source_kind,
        }
    )


def _transition_request_fingerprint(
    payload: CommunicationPreferenceLifecycleTransitionRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "communication_preference_lifecycle_transition",
            "next_preference_status": payload.next_preference_status,
            "reason_code": payload.reason_code,
        }
    )


def _validate_governance(payload: CommunicationPreferenceSetRequest) -> None:
    catalog = communication_governance_service.read_governance_catalog()
    categories = _id_set(catalog.communication_categories)
    channels = _id_set(catalog.channels)
    delivery_policies = _id_set(catalog.delivery_policy_references)

    if (
        payload.communication_category is not None
        and payload.communication_category not in categories
    ):
        raise CommunicationPreferenceValidationError(
            f"ungoverned communication category: {payload.communication_category}"
        )
    channel_refs = set(payload.allowed_channels) | set(payload.disabled_channels)
    if payload.channel_ref is not None:
        channel_refs.add(payload.channel_ref)
    missing_channels = sorted(channel_refs - channels)
    if missing_channels:
        raise CommunicationPreferenceValidationError(
            f"ungoverned communication channels: {missing_channels}"
        )
    if (
        payload.policy_override_ref is not None
        and payload.policy_override_ref not in delivery_policies
    ):
        raise CommunicationPreferenceValidationError(
            f"ungoverned delivery policy reference: {payload.policy_override_ref}"
        )


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "delivery_preferences": True,
        "preference_constraints_output": True,
        "communication_intent_truth": False,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _preference_summary(row: Mapping[str, Any]) -> CommunicationPreferenceSummary:
    return CommunicationPreferenceSummary(
        communication_preference_id=str(row["communication_preference_id"]),
        subject_id=str(row["subject_id"]),
        preference_scope=str(row["preference_scope"]),
        preference_key=str(row["preference_key"]),
        communication_category=row.get("communication_category"),
        channel_ref=row.get("channel_ref"),
        allowed_channels=tuple(row.get("allowed_channels") or ()),
        disabled_channels=tuple(row.get("disabled_channels") or ()),
        priority_overrides=dict(row.get("priority_overrides") or {}),
        delivery_windows=tuple(dict(item) for item in (row.get("delivery_windows") or ())),
        quiet_hours=tuple(dict(item) for item in (row.get("quiet_hours") or ())),
        digest_participation=str(row["digest_participation"]),
        preference_status=str(row["preference_status"]),
        policy_override_ref=row.get("policy_override_ref"),
        source_kind=str(row["source_kind"]),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        preference_metadata=dict(row.get("preference_metadata") or {}),
        created_by_subject_id=row.get("created_by_subject_id"),
        updated_by_subject_id=row.get("updated_by_subject_id"),
        revoked_at=row.get("revoked_at"),
        changed_at=row.get("changed_at"),
        inherited_at=row.get("inherited_at"),
        overridden_at=row.get("overridden_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _emit_preference_event(
    *,
    event_type: str,
    result: str,
    communication_preference_id: str | None = None,
    subject_id: str | None = None,
    preference_status: str | None = None,
) -> None:
    logger.info(
        "communication_preference_%s",
        event_type,
        extra={
            "communication_preference": {
                "event_type": event_type,
                "result": result,
                "communication_preference_id": communication_preference_id,
                "subject_id": subject_id,
                "preference_status": preference_status,
                "authority_phase": AUTHORITY_PHASE,
                "channel_routing": False,
                "delivery": False,
                "delivery_evidence": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _ensure_transition_allowed(previous: str, next_status: str) -> None:
    if previous == next_status:
        return
    if previous in _TERMINAL_STATUSES:
        raise CommunicationPreferenceValidationError("communication_preference_terminal")
    if next_status not in _ALLOWED_TRANSITIONS.get(previous, set()):
        raise CommunicationPreferenceValidationError(
            f"communication_preference_transition_not_allowed:{previous}->{next_status}"
        )


def _initial_status(payload: CommunicationPreferenceSetRequest) -> str:
    if payload.source_kind == "policy_override":
        return "overridden_by_policy"
    if payload.source_kind == "system_default":
        return "inherited"
    return "active"


def _event_type_for_set(existing: Mapping[str, Any] | None, status: str) -> str:
    if status == "inherited":
        return "preference_inherited"
    if status == "overridden_by_policy":
        return "preference_overridden_by_policy"
    if existing is None:
        return "preference_created"
    return "preference_changed"


async def set_communication_preference_in_transaction(
    payload: CommunicationPreferenceSetRequest,
    *,
    conn: Any,
) -> CommunicationPreferenceMutationResponse:
    _validate_governance(payload)
    preference_key = _preference_key(payload)
    request_fingerprint = _request_fingerprint(payload)
    existing = await preference_repo.get_preference_by_subject_key_for_update(
        subject_id=payload.subject_id,
        preference_key=preference_key,
        conn=conn,
    )
    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        return CommunicationPreferenceMutationResponse(
            preference=_preference_summary(existing)
        )

    status = _initial_status(payload)
    previous_status = str(existing["preference_status"]) if existing else None
    preference = await preference_repo.upsert_preference(
        subject_id=payload.subject_id,
        preference_scope=payload.preference_scope,
        preference_key=preference_key,
        communication_category=payload.communication_category,
        channel_ref=payload.channel_ref,
        allowed_channels=payload.allowed_channels,
        disabled_channels=payload.disabled_channels,
        priority_overrides=_jsonable(payload.priority_overrides),
        delivery_windows=tuple(_jsonable(item) for item in payload.delivery_windows),
        quiet_hours=tuple(_jsonable(item) for item in payload.quiet_hours),
        digest_participation=payload.digest_participation,
        preference_status=status,
        policy_override_ref=payload.policy_override_ref,
        source_kind=payload.source_kind,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        preference_metadata={
            **_jsonable(payload.preference_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "governance_version": communication_governance_service.read_governance_catalog().version,
            "channel_routing": False,
            "delivery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        created_or_updated_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    await preference_repo.append_preference_event(
        communication_preference_id=str(preference["communication_preference_id"]),
        subject_id=payload.subject_id,
        event_type=_event_type_for_set(existing, status),
        previous_preference_status=previous_status,
        next_preference_status=status,
        actor_subject_id=payload.actor_subject_id,
        reason_code="communication_preference.set",
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationPreferenceMutationResponse(
        preference=_preference_summary(preference)
    )


async def set_communication_preference(
    payload: CommunicationPreferenceSetRequest,
) -> CommunicationPreferenceMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await set_communication_preference_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_preference_event(
        event_type="set",
        result="accepted",
        communication_preference_id=response.preference.communication_preference_id,
        subject_id=response.preference.subject_id,
        preference_status=response.preference.preference_status,
    )
    return response


async def read_communication_preference(
    communication_preference_id: str,
) -> CommunicationPreferenceResponse:
    preference = await preference_repo.get_preference_by_id(
        communication_preference_id=communication_preference_id
    )
    if preference is None:
        raise CommunicationPreferenceNotFoundError("communication_preference_not_found")
    return CommunicationPreferenceResponse(preference=_preference_summary(preference))


async def transition_communication_preference_in_transaction(
    communication_preference_id: str,
    payload: CommunicationPreferenceLifecycleTransitionRequest,
    *,
    conn: Any,
) -> CommunicationPreferenceMutationResponse:
    request_fingerprint = _transition_request_fingerprint(payload)
    preference = await preference_repo.get_preference_by_id_for_update(
        communication_preference_id=communication_preference_id,
        conn=conn,
    )
    if preference is None:
        raise CommunicationPreferenceNotFoundError("communication_preference_not_found")

    existing_event = await preference_repo.get_preference_event_by_request_id(
        communication_preference_id=communication_preference_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationPreferenceConflictError(
                "communication_preference_request_conflict"
            )
        return CommunicationPreferenceMutationResponse(
            preference=_preference_summary(preference)
        )

    previous_status = str(preference["preference_status"])
    next_status = str(payload.next_preference_status)
    _ensure_transition_allowed(previous_status, next_status)
    if previous_status == next_status:
        return CommunicationPreferenceMutationResponse(
            preference=_preference_summary(preference)
        )

    updated = await preference_repo.update_preference_status(
        communication_preference_id=communication_preference_id,
        next_preference_status=next_status,
        updated_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    if updated is None:
        raise CommunicationPreferenceNotFoundError("communication_preference_not_found")

    await preference_repo.append_preference_event(
        communication_preference_id=communication_preference_id,
        subject_id=str(updated["subject_id"]),
        event_type=(
            "preference_revoked"
            if next_status == "revoked"
            else "preference_overridden_by_policy"
            if next_status == "overridden_by_policy"
            else "preference_inherited"
            if next_status == "inherited"
            else "preference_changed"
        ),
        previous_preference_status=previous_status,
        next_preference_status=next_status,
        actor_subject_id=payload.actor_subject_id,
        reason_code=payload.reason_code,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationPreferenceMutationResponse(
        preference=_preference_summary(updated)
    )


async def transition_communication_preference(
    communication_preference_id: str,
    payload: CommunicationPreferenceLifecycleTransitionRequest,
) -> CommunicationPreferenceMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await transition_communication_preference_in_transaction(
                communication_preference_id,
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_preference_event(
        event_type="lifecycle_changed",
        result="accepted",
        communication_preference_id=response.preference.communication_preference_id,
        subject_id=response.preference.subject_id,
        preference_status=response.preference.preference_status,
    )
    return response


def read_communication_preference_capabilities() -> (
    CommunicationPreferenceCapabilityClassification
):
    return CommunicationPreferenceCapabilityClassification()
