from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from ..db import pool
from ..repositories.invitations import (
    INVITATION_DELIVERY_REASON_PLAINTEXT_NOT_PERSISTED,
    INVITATION_DELIVERY_UNDELIVERABLE,
    InvitationRepository,
)
from ..services.invitation_service import normalize_invitation_email

InvitationDeliverabilityMode = Literal["dry-run", "execute"]

_ACTIVE_STATUS = "active"
_REDEEMED_STATUS = "redeemed"
_TERMINAL_NO_OP_STATUSES = {"expired", "revoked", "delivery_failed"}
_EXPECTED_STATUS = _ACTIVE_STATUS
_AUDIT_EVENT_TYPE = "operator_invitation_marked_undeliverable"
_OBSERVATORY_REPAIR_REASON = "observatory_read_only_projection"


class OperatorInvitationDeliverabilityError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class InvitationDeliverabilityTransitionResult:
    mode: InvitationDeliverabilityMode
    invitation_id: str
    expected_recipient_email: str
    expected_status: str
    repair_reason: str
    mutated: bool
    would_mutate: bool
    no_op: bool
    previous_status: str | None
    resulting_status: str | None
    previous_delivery_state: str | None
    resulting_delivery_state: str | None
    previous_delivery_state_reason: str | None
    resulting_delivery_state_reason: str | None
    event_type: str | None
    transitioned_at: datetime | None
    invitation: dict[str, Any] | None

    def to_safe_payload(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "invitation_id": self.invitation_id,
            "expected_recipient_email": self.expected_recipient_email,
            "expected_status": self.expected_status,
            "repair_reason": self.repair_reason,
            "mutated": self.mutated,
            "would_mutate": self.would_mutate,
            "no_op": self.no_op,
            "previous_status": self.previous_status,
            "resulting_status": self.resulting_status,
            "previous_delivery_state": self.previous_delivery_state,
            "resulting_delivery_state": self.resulting_delivery_state,
            "previous_delivery_state_reason": self.previous_delivery_state_reason,
            "resulting_delivery_state_reason": self.resulting_delivery_state_reason,
            "event_type": self.event_type,
            "transitioned_at": _isoformat(self.transitioned_at),
            "invitation": _safe_invitation_payload(self.invitation),
        }


async def mark_active_invitation_undeliverable(
    *,
    invitation_id: str,
    expected_recipient_email: str,
    expected_status: str,
    repair_reason: str,
    mode: InvitationDeliverabilityMode,
    repository: InvitationRepository | None = None,
    now: datetime | None = None,
) -> InvitationDeliverabilityTransitionResult:
    normalized_invitation_id = _normalize_uuid(
        invitation_id,
        code="invalid_invitation_id",
    )
    normalized_expected_email = normalize_invitation_email(expected_recipient_email)
    if not normalized_expected_email:
        raise OperatorInvitationDeliverabilityError(
            "expected_recipient_email_required",
            "expected recipient email is required",
        )
    normalized_status = _normalized_text(expected_status)
    if normalized_status != _EXPECTED_STATUS:
        raise OperatorInvitationDeliverabilityError(
            "expected_status_must_be_active",
            "operator path only supports expected_status=active",
            details={"expected_status": normalized_status},
        )
    normalized_reason = str(repair_reason or "").strip()
    if not normalized_reason:
        raise OperatorInvitationDeliverabilityError(
            "repair_reason_required",
            "repair reason is required for invitation deliverability repair",
        )
    if mode not in ("dry-run", "execute"):
        raise OperatorInvitationDeliverabilityError(
            "invalid_mode",
            "mode must be dry-run or execute",
            details={"mode": str(mode)},
        )

    repo = repository or InvitationRepository()
    transitioned_at = _normalize_now(now)
    if mode == "dry-run":
        invitation = await repo.read_invitation_by_id(
            invitation_id=normalized_invitation_id,
        )
        return _build_dry_run_result(
            invitation=invitation,
            invitation_id=normalized_invitation_id,
            expected_recipient_email=normalized_expected_email,
            repair_reason=normalized_reason,
            transitioned_at=transitioned_at,
        )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            invitation = await repo.read_invitation_by_id(
                invitation_id=normalized_invitation_id,
                conn=conn,
                for_update=True,
            )
            _validate_invitation_transition_candidate(
                invitation=invitation,
                invitation_id=normalized_invitation_id,
                expected_recipient_email=normalized_expected_email,
                allow_no_op=False,
            )
            assert invitation is not None
            updated = await repo.transition_invitation_delivery_state(
                invitation_id=normalized_invitation_id,
                next_delivery_state=INVITATION_DELIVERY_UNDELIVERABLE,
                reason=normalized_reason,
                event_type=_AUDIT_EVENT_TYPE,
                actor_kind="operator",
                metadata={
                    "operator_path": "mark_active_invitation_undeliverable",
                    "previous_delivery_state": _normalized_text(
                        invitation.get("delivery_state")
                    ),
                    "previous_delivery_state_reason": _normalized_text(
                        invitation.get("delivery_state_reason")
                    ),
                },
                conn=conn,
            )

    merged_invitation = {**invitation, **updated}
    return InvitationDeliverabilityTransitionResult(
        mode="execute",
        invitation_id=normalized_invitation_id,
        expected_recipient_email=normalized_expected_email,
        expected_status=_EXPECTED_STATUS,
        repair_reason=normalized_reason,
        mutated=True,
        would_mutate=False,
        no_op=False,
        previous_status=_normalized_text(invitation.get("status")),
        resulting_status=_normalized_text(updated.get("status")),
        previous_delivery_state=_normalized_text(invitation.get("delivery_state")),
        resulting_delivery_state=_normalized_text(updated.get("delivery_state")),
        previous_delivery_state_reason=_normalized_text(
            invitation.get("delivery_state_reason")
        ),
        resulting_delivery_state_reason=_normalized_text(
            updated.get("delivery_state_reason")
        ),
        event_type=_AUDIT_EVENT_TYPE,
        transitioned_at=transitioned_at,
        invitation=merged_invitation,
    )


async def build_invitation_deliverability_evidence_projection(
    *,
    invitation_id: str,
    repository: InvitationRepository | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized_invitation_id = _normalize_uuid(
        invitation_id,
        code="invalid_invitation_id",
    )
    repo = repository or InvitationRepository()
    invitation = await repo.read_invitation_by_id(
        invitation_id=normalized_invitation_id,
    )
    course_grants = (
        await repo.get_invitation_grants(invitation_id=normalized_invitation_id)
        if invitation is not None
        else []
    )
    safe_invitation = _safe_invitation_payload(invitation) or {}
    base_payload = _invitation_deliverability_base_payload(
        invitation_id=normalized_invitation_id,
        safe_invitation=safe_invitation,
        course_grants=course_grants,
    )

    try:
        result = _build_dry_run_result(
            invitation=invitation,
            invitation_id=normalized_invitation_id,
            expected_recipient_email=str(
                safe_invitation.get("recipient_email_normalized") or ""
            ),
            repair_reason=_OBSERVATORY_REPAIR_REASON,
            transitioned_at=_normalize_now(now),
        )
    except OperatorInvitationDeliverabilityError as exc:
        return {
            **base_payload,
            "dry_run_classification": "refused",
            "mutated": False,
            "would_mutate": False,
            "no_op": False,
            "previous_status": _normalized_text((invitation or {}).get("status")),
            "resulting_status": None,
            "previous_delivery_state": _normalized_text(
                (invitation or {}).get("delivery_state")
            ),
            "resulting_delivery_state": None,
            "proposed_mutation": {
                "delivery_state": None,
                "delivery_state_reason": None,
                "event_type": None,
            },
            "safe_operator_evidence": {
                "status": "refused",
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": dict(exc.details),
                },
                "invitation": safe_invitation or None,
            },
            "refusal_code": exc.code,
            "refusal_message": exc.message,
            "refusal_details": dict(exc.details),
        }

    return {
        **base_payload,
        "dry_run_classification": "would_mutate" if result.would_mutate else "no_op",
        "mutated": result.mutated,
        "would_mutate": result.would_mutate,
        "no_op": result.no_op,
        "previous_status": result.previous_status,
        "resulting_status": result.resulting_status,
        "previous_delivery_state": result.previous_delivery_state,
        "resulting_delivery_state": result.resulting_delivery_state,
        "proposed_mutation": {
            "delivery_state": result.resulting_delivery_state
            if result.would_mutate
            else None,
            "delivery_state_reason": result.resulting_delivery_state_reason
            if result.would_mutate
            else None,
            "event_type": result.event_type if result.would_mutate else None,
        },
        "safe_operator_evidence": result.to_safe_payload(),
        "refusal_code": None,
        "refusal_message": None,
        "refusal_details": None,
    }


async def build_invitation_deliverability_audit_projection(
    *,
    invitation_id: str,
    limit: int = 50,
    repository: InvitationRepository | None = None,
) -> dict[str, Any]:
    normalized_invitation_id = _normalize_uuid(
        invitation_id,
        code="invalid_invitation_id",
    )
    repo = repository or InvitationRepository()
    rows = await repo.list_invitation_lifecycle_events(
        invitation_id=normalized_invitation_id,
        limit=limit,
    )
    return {
        "schema_version": "invitation_deliverability_audit_projection_v1",
        "authority_note": "read_only_invitation_lifecycle_observability_no_execution",
        "invitation_id": normalized_invitation_id,
        "audit_event_type": _AUDIT_EVENT_TYPE,
        "lifecycle_events": [_safe_lifecycle_event(row) for row in rows],
    }


def _build_dry_run_result(
    *,
    invitation: dict[str, Any] | None,
    invitation_id: str,
    expected_recipient_email: str,
    repair_reason: str,
    transitioned_at: datetime,
) -> InvitationDeliverabilityTransitionResult:
    no_op = _validate_invitation_transition_candidate(
        invitation=invitation,
        invitation_id=invitation_id,
        expected_recipient_email=expected_recipient_email,
        allow_no_op=True,
    )
    previous_status = _normalized_text((invitation or {}).get("status"))
    previous_delivery_state = _normalized_text((invitation or {}).get("delivery_state"))
    previous_reason = _normalized_text((invitation or {}).get("delivery_state_reason"))
    return InvitationDeliverabilityTransitionResult(
        mode="dry-run",
        invitation_id=invitation_id,
        expected_recipient_email=expected_recipient_email,
        expected_status=_EXPECTED_STATUS,
        repair_reason=repair_reason,
        mutated=False,
        would_mutate=not no_op,
        no_op=no_op,
        previous_status=previous_status,
        resulting_status=previous_status,
        previous_delivery_state=previous_delivery_state,
        resulting_delivery_state=(
            previous_delivery_state if no_op else INVITATION_DELIVERY_UNDELIVERABLE
        ),
        previous_delivery_state_reason=previous_reason,
        resulting_delivery_state_reason=(
            previous_reason if no_op else repair_reason
        ),
        event_type=None if no_op else _AUDIT_EVENT_TYPE,
        transitioned_at=None if no_op else transitioned_at,
        invitation=invitation,
    )


def _validate_invitation_transition_candidate(
    *,
    invitation: dict[str, Any] | None,
    invitation_id: str,
    expected_recipient_email: str,
    allow_no_op: bool,
) -> bool:
    if invitation is None:
        raise OperatorInvitationDeliverabilityError(
            "invitation_not_found",
            "invitation row was not found",
            details={"invitation_id": invitation_id},
        )
    actual_email = normalize_invitation_email(
        str(invitation.get("recipient_email_normalized") or "")
    )
    if actual_email != expected_recipient_email:
        raise OperatorInvitationDeliverabilityError(
            "recipient_email_mismatch",
            "recipient email does not match the expected invitation",
            details={
                "invitation_id": invitation_id,
                "expected_recipient_email": expected_recipient_email,
                "actual_recipient_email": actual_email,
            },
        )
    status = _normalized_text(invitation.get("status"))
    if (
        status == _REDEEMED_STATUS
        or invitation.get("redeemed_by_user_id") is not None
        or invitation.get("redeemed_at") is not None
    ):
        raise OperatorInvitationDeliverabilityError(
            "redeemed_invitation_refused",
            "redeemed invitations cannot be marked undeliverable",
            details={"invitation_id": invitation_id, "status": status},
        )
    if status != _EXPECTED_STATUS:
        if allow_no_op and status in _TERMINAL_NO_OP_STATUSES:
            return True
        raise OperatorInvitationDeliverabilityError(
            "invitation_not_active",
            "invitation is not active and cannot be executed by this repair path",
            details={"invitation_id": invitation_id, "status": status},
        )
    delivery_state = _normalized_text(invitation.get("delivery_state"))
    if delivery_state == INVITATION_DELIVERY_UNDELIVERABLE:
        if allow_no_op:
            return True
        raise OperatorInvitationDeliverabilityError(
            "invitation_already_undeliverable",
            "invitation is already undeliverable",
            details={"invitation_id": invitation_id},
        )
    return False


def _normalize_uuid(value: str, *, code: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise OperatorInvitationDeliverabilityError(code, "UUID value is required")
    if "*" in raw:
        raise OperatorInvitationDeliverabilityError(
            "wildcard_refused",
            "wildcards are forbidden for invitation deliverability repair",
        )
    try:
        return str(UUID(raw))
    except ValueError as exc:
        raise OperatorInvitationDeliverabilityError(code, f"invalid UUID: {raw}") from exc


def _normalize_now(value: datetime | None) -> datetime:
    active = value or datetime.now(timezone.utc)
    if active.tzinfo is None:
        return active.replace(tzinfo=timezone.utc)
    return active.astimezone(timezone.utc)


def _normalized_text(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    return normalized or None


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _normalize_now(value).isoformat()


def _safe_invitation_payload(invitation: dict[str, Any] | None) -> dict[str, Any] | None:
    if invitation is None:
        return None
    return {
        "id": str(invitation.get("id") or ""),
        "issuing_teacher_id": str(invitation.get("issuing_teacher_id") or ""),
        "recipient_email_normalized": str(
            invitation.get("recipient_email_normalized") or ""
        ),
        "status": _normalized_text(invitation.get("status")),
        "delivery_state": _normalized_text(invitation.get("delivery_state")),
        "delivery_state_reason": _normalized_text(
            invitation.get("delivery_state_reason")
        ),
        "delivery_state_updated_at": _isoformat(
            _datetime_or_none(invitation.get("delivery_state_updated_at"))
        ),
        "membership_grant_enabled": bool(invitation.get("membership_grant_enabled")),
        "membership_duration_unit": _normalized_text(
            invitation.get("membership_duration_unit")
        ),
        "membership_duration_value": invitation.get("membership_duration_value"),
        "token_expires_at": _isoformat(
            _datetime_or_none(invitation.get("token_expires_at"))
        ),
        "redeemed_by_user_id": invitation.get("redeemed_by_user_id"),
        "redeemed_at": _isoformat(_datetime_or_none(invitation.get("redeemed_at"))),
        "created_at": _isoformat(_datetime_or_none(invitation.get("created_at"))),
        "updated_at": _isoformat(_datetime_or_none(invitation.get("updated_at"))),
        "has_token_hash": bool(invitation.get("token_hash")),
    }


def _invitation_deliverability_base_payload(
    *,
    invitation_id: str,
    safe_invitation: dict[str, Any],
    course_grants: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": "invitation_deliverability_evidence_projection_v1",
        "authority_note": "read_only_operator_observability_no_execution",
        "invitation_id": invitation_id,
        "recipient_email": _empty_to_none(
            safe_invitation.get("recipient_email_normalized")
        ),
        "status": safe_invitation.get("status"),
        "delivery_state": safe_invitation.get("delivery_state"),
        "delivery_state_reason": safe_invitation.get("delivery_state_reason"),
        "redeemed": bool(
            safe_invitation.get("redeemed_by_user_id")
            or safe_invitation.get("redeemed_at")
        ),
        "redeemed_at": safe_invitation.get("redeemed_at"),
        "expires_at": safe_invitation.get("token_expires_at"),
        "teacher_id": _empty_to_none(safe_invitation.get("issuing_teacher_id")),
        "membership_grant_summary": {
            "enabled": bool(safe_invitation.get("membership_grant_enabled")),
            "duration_unit": safe_invitation.get("membership_duration_unit"),
            "duration_value": safe_invitation.get("membership_duration_value"),
        },
        "course_grant_summary": _course_grant_summary(course_grants),
    }


def _course_grant_summary(course_grants: list[dict[str, Any]]) -> dict[str, Any]:
    course_ids = [
        str(row.get("course_id") or "").strip()
        for row in course_grants
        if str(row.get("course_id") or "").strip()
    ]
    return {
        "count": len(course_ids),
        "course_ids": course_ids,
    }


def _safe_lifecycle_event(row: dict[str, Any]) -> dict[str, Any]:
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return {
        "id": str(row.get("id") or ""),
        "timestamp": row.get("created_at"),
        "event_type": _display_text(row.get("event_type")) or "",
        "previous_delivery_state": _normalized_text(
            row.get("previous_delivery_state")
        ),
        "new_delivery_state": _normalized_text(row.get("next_delivery_state")),
        "repair_reason": _display_text(row.get("reason")),
        "operator_path": _display_text(metadata.get("operator_path")),
    }


def _display_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _empty_to_none(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _datetime_or_none(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


__all__ = [
    "build_invitation_deliverability_audit_projection",
    "build_invitation_deliverability_evidence_projection",
    "INVITATION_DELIVERY_REASON_PLAINTEXT_NOT_PERSISTED",
    "InvitationDeliverabilityTransitionResult",
    "OperatorInvitationDeliverabilityError",
    "mark_active_invitation_undeliverable",
]
