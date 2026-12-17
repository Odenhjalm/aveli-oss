from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Mapping
from typing import Any, Literal
from uuid import UUID

from ..db import pool
from ..repositories import membership_support as membership_support_repo
from ..repositories import memberships as memberships_repo

RetirementMode = Literal["dry-run", "execute"]

_EXPECTED_INVITATION_SOURCE = "invitation"
_ACTIVE_STATUS = "active"
_EXPIRED_STATUS = "expired"
_AUDIT_STEP = "operator_invitation_membership_retired"


class OperatorMembershipRepairError(ValueError):
    def __init__(
        self, code: str, message: str, *, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class InvitationMembershipRetirementResult:
    mode: RetirementMode
    user_id: str
    membership_id: str
    expected_source: str
    repair_reason: str
    mutated: bool
    would_mutate: bool
    no_op: bool
    previous_status: str | None
    resulting_status: str | None
    source: str | None
    effective_at: datetime | None
    previous_expires_at: datetime | None
    retired_at: datetime | None
    audit_step: str | None
    membership: dict[str, Any] | None

    def to_safe_payload(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "user_id": self.user_id,
            "membership_id": self.membership_id,
            "expected_source": self.expected_source,
            "repair_reason": self.repair_reason,
            "mutated": self.mutated,
            "would_mutate": self.would_mutate,
            "no_op": self.no_op,
            "previous_status": self.previous_status,
            "resulting_status": self.resulting_status,
            "source": self.source,
            "effective_at": _isoformat(self.effective_at),
            "previous_expires_at": _isoformat(self.previous_expires_at),
            "retired_at": _isoformat(self.retired_at),
            "audit_step": self.audit_step,
            "membership": _safe_membership_payload(self.membership),
        }


async def retire_active_invitation_membership(
    *,
    user_id: str,
    membership_id: str,
    expected_source: str,
    repair_reason: str,
    mode: RetirementMode,
    now: datetime | None = None,
) -> InvitationMembershipRetirementResult:
    normalized_user_id = _normalize_uuid(user_id, code="invalid_user_id")
    normalized_membership_id = _normalize_uuid(
        membership_id,
        code="invalid_membership_id",
    )
    normalized_source = str(expected_source or "").strip().lower()
    if normalized_source != _EXPECTED_INVITATION_SOURCE:
        raise OperatorMembershipRepairError(
            "expected_source_must_be_invitation",
            "operator repair path only supports invitation memberships",
            details={"expected_source": normalized_source},
        )
    normalized_reason = str(repair_reason or "").strip()
    if not normalized_reason:
        raise OperatorMembershipRepairError(
            "repair_reason_required",
            "repair reason is required for operator membership retirement",
        )
    if mode not in ("dry-run", "execute"):
        raise OperatorMembershipRepairError(
            "invalid_mode",
            "mode must be dry-run or execute",
            details={"mode": str(mode)},
        )

    retired_at = _normalize_now(now)
    if mode == "dry-run":
        membership = await memberships_repo.get_membership(normalized_user_id)
        return _build_dry_run_result(
            membership=membership,
            user_id=normalized_user_id,
            membership_id=normalized_membership_id,
            expected_source=normalized_source,
            repair_reason=normalized_reason,
            retired_at=retired_at,
        )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            membership = await memberships_repo.get_membership_for_update(
                normalized_user_id,
                conn=conn,
            )
            _validate_active_invitation_membership(
                membership=membership,
                user_id=normalized_user_id,
                membership_id=normalized_membership_id,
                expected_source=normalized_source,
                allow_inactive_no_op=False,
            )
            assert membership is not None
            # Honor an explicit revocation by the operator.
            updated = await memberships_repo.upsert_membership_record(
                normalized_user_id,
                allow_downgrade=True,
                status=_EXPIRED_STATUS,
                effective_at=membership.get("effective_at"),
                expires_at=retired_at,
                canceled_at=retired_at,
                ended_at=retired_at,
                source=normalized_source,
                provider=membership.get("provider"),
                provider_customer_id=membership.get("provider_customer_id"),
                provider_subscription_id=membership.get("provider_subscription_id"),
                conn=conn,
            )
            await membership_support_repo.insert_billing_log(
                user_id=normalized_user_id,
                step=_AUDIT_STEP,
                info=_audit_info(
                    membership=membership,
                    repair_reason=normalized_reason,
                    expected_source=normalized_source,
                    retired_at=retired_at,
                ),
                conn=conn,
            )

    return InvitationMembershipRetirementResult(
        mode="execute",
        user_id=normalized_user_id,
        membership_id=normalized_membership_id,
        expected_source=normalized_source,
        repair_reason=normalized_reason,
        mutated=True,
        would_mutate=False,
        no_op=False,
        previous_status=_normalized_text(membership.get("status")),
        resulting_status=_normalized_text(updated.get("status")),
        source=_normalized_text(updated.get("source")),
        effective_at=_datetime_or_none(updated.get("effective_at")),
        previous_expires_at=_datetime_or_none(membership.get("expires_at")),
        retired_at=retired_at,
        audit_step=_AUDIT_STEP,
        membership=updated,
    )


async def build_invitation_membership_retirement_evidence_projection(
    *,
    user_id: str,
    membership_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized_user_id = _normalize_uuid(user_id, code="invalid_user_id")
    normalized_membership_id = _normalize_uuid(
        membership_id,
        code="invalid_membership_id",
    )
    membership = await memberships_repo.get_membership(normalized_user_id)
    safe_membership = _safe_membership_payload(membership) or {}
    base_payload: dict[str, Any] = {
        "schema_version": "invitation_membership_retirement_evidence_projection_v1",
        "authority_note": "read_only_operator_observability_no_execution",
        "user_id": normalized_user_id,
        "membership_id": normalized_membership_id,
        "expected_source": _EXPECTED_INVITATION_SOURCE,
        "source": safe_membership.get("source"),
        "status": safe_membership.get("status"),
        "effective_at": safe_membership.get("effective_at"),
        "expires_at": safe_membership.get("expires_at"),
        "canceled_at": safe_membership.get("canceled_at"),
        "ended_at": safe_membership.get("ended_at"),
        "provider": safe_membership.get("provider"),
        "has_provider_customer_id": bool(
            safe_membership.get("has_provider_customer_id")
        ),
        "has_provider_subscription_id": bool(
            safe_membership.get("has_provider_subscription_id")
        ),
    }

    try:
        result = _build_dry_run_result(
            membership=membership,
            user_id=normalized_user_id,
            membership_id=normalized_membership_id,
            expected_source=_EXPECTED_INVITATION_SOURCE,
            repair_reason="observatory_read_only_projection",
            retired_at=_normalize_now(now),
        )
    except OperatorMembershipRepairError as exc:
        return {
            **base_payload,
            "dry_run_classification": "refused",
            "mutated": False,
            "would_mutate": False,
            "no_op": False,
            "previous_status": _normalized_text((membership or {}).get("status")),
            "resulting_status": None,
            "proposed_mutation": {
                "status": None,
                "expires_at": None,
                "canceled_at": None,
                "ended_at": None,
                "audit_step": None,
            },
            "safe_operator_evidence": {
                "status": "refused",
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": dict(exc.details),
                },
                "membership": safe_membership or None,
            },
            "refusal_code": exc.code,
            "refusal_message": exc.message,
            "refusal_details": dict(exc.details),
        }

    proposed_timestamp = _isoformat(result.retired_at) if result.would_mutate else None
    return {
        **base_payload,
        "dry_run_classification": "would_mutate" if result.would_mutate else "no_op",
        "mutated": result.mutated,
        "would_mutate": result.would_mutate,
        "no_op": result.no_op,
        "previous_status": result.previous_status,
        "resulting_status": result.resulting_status,
        "proposed_mutation": {
            "status": result.resulting_status if result.would_mutate else None,
            "expires_at": proposed_timestamp,
            "canceled_at": proposed_timestamp,
            "ended_at": proposed_timestamp,
            "audit_step": result.audit_step,
        },
        "safe_operator_evidence": result.to_safe_payload(),
        "refusal_code": None,
        "refusal_message": None,
        "refusal_details": None,
    }


async def build_invitation_membership_retirement_audit_projection(
    *,
    user_id: str,
    membership_id: str,
    limit: int = 50,
) -> dict[str, Any]:
    normalized_user_id = _normalize_uuid(user_id, code="invalid_user_id")
    normalized_membership_id = _normalize_uuid(
        membership_id,
        code="invalid_membership_id",
    )
    rows = await membership_support_repo.list_invitation_membership_retirement_billing_logs(
        user_id=normalized_user_id,
        membership_id=normalized_membership_id,
        limit=limit,
    )
    return {
        "schema_version": "invitation_membership_retirement_audit_projection_v1",
        "authority_note": "read_only_billing_log_observability_no_execution",
        "user_id": normalized_user_id,
        "membership_id": normalized_membership_id,
        "audit_step": _AUDIT_STEP,
        "billing_logs": [
            _safe_retirement_audit_entry(
                row,
                user_id=normalized_user_id,
                membership_id=normalized_membership_id,
            )
            for row in rows
        ],
    }


def _build_dry_run_result(
    *,
    membership: dict[str, Any] | None,
    user_id: str,
    membership_id: str,
    expected_source: str,
    repair_reason: str,
    retired_at: datetime,
) -> InvitationMembershipRetirementResult:
    inactive_no_op = _validate_active_invitation_membership(
        membership=membership,
        user_id=user_id,
        membership_id=membership_id,
        expected_source=expected_source,
        allow_inactive_no_op=True,
    )
    previous_status = _normalized_text((membership or {}).get("status"))
    return InvitationMembershipRetirementResult(
        mode="dry-run",
        user_id=user_id,
        membership_id=membership_id,
        expected_source=expected_source,
        repair_reason=repair_reason,
        mutated=False,
        would_mutate=not inactive_no_op,
        no_op=inactive_no_op,
        previous_status=previous_status,
        resulting_status=previous_status if inactive_no_op else _EXPIRED_STATUS,
        source=_normalized_text((membership or {}).get("source")),
        effective_at=_datetime_or_none((membership or {}).get("effective_at")),
        previous_expires_at=_datetime_or_none((membership or {}).get("expires_at")),
        retired_at=None if inactive_no_op else retired_at,
        audit_step=None if inactive_no_op else _AUDIT_STEP,
        membership=membership,
    )


def _validate_active_invitation_membership(
    *,
    membership: dict[str, Any] | None,
    user_id: str,
    membership_id: str,
    expected_source: str,
    allow_inactive_no_op: bool,
) -> bool:
    if membership is None:
        raise OperatorMembershipRepairError(
            "membership_not_found_for_user",
            "membership row was not found for the requested user",
            details={"user_id": user_id, "membership_id": membership_id},
        )
    existing_membership_id = str(membership.get("membership_id") or "").strip()
    if existing_membership_id != membership_id:
        raise OperatorMembershipRepairError(
            "membership_id_mismatch",
            "membership id does not match the requested user membership",
            details={
                "user_id": user_id,
                "expected_membership_id": membership_id,
                "actual_membership_id": existing_membership_id,
            },
        )
    actual_source = _normalized_text(membership.get("source"))
    if actual_source == "purchase":
        raise OperatorMembershipRepairError(
            "purchase_backed_membership_refused",
            "purchase-backed memberships must not be retired by this invitation path",
            details={"user_id": user_id, "membership_id": membership_id},
        )
    if actual_source != expected_source:
        raise OperatorMembershipRepairError(
            "membership_source_mismatch",
            "membership source does not match expected invitation source",
            details={
                "user_id": user_id,
                "membership_id": membership_id,
                "expected_source": expected_source,
                "actual_source": actual_source,
            },
        )
    actual_status = _normalized_text(membership.get("status"))
    if actual_status == _ACTIVE_STATUS:
        return False
    if allow_inactive_no_op:
        return True
    raise OperatorMembershipRepairError(
        "membership_not_active",
        "membership is not active and cannot be executed by this repair path",
        details={
            "user_id": user_id,
            "membership_id": membership_id,
            "status": actual_status,
        },
    )


def membership_retirement_audit_info(
    *,
    membership: Mapping[str, Any],
    repair_reason: str,
    expected_source: str,
    retired_at: datetime,
    operator_path: str = "retire_active_invitation_membership",
    **extra: Any,
) -> dict[str, Any]:
    info = {
        "operator_path": operator_path,
        "repair_reason": repair_reason,
        "membership_id": str(membership.get("membership_id") or ""),
        "expected_source": expected_source,
        "source": _normalized_text(membership.get("source")),
        "previous_status": _normalized_text(membership.get("status")),
        "new_status": _EXPIRED_STATUS,
        "effective_at": _isoformat(_datetime_or_none(membership.get("effective_at"))),
        "previous_expires_at": _isoformat(
            _datetime_or_none(membership.get("expires_at"))
        ),
        "expired_at": _isoformat(retired_at),
        "ended_at": _isoformat(retired_at),
        "canceled_at": _isoformat(retired_at),
    }
    info.update({key: value for key, value in extra.items() if key not in info})
    return info


def _audit_info(
    *,
    membership: dict[str, Any],
    repair_reason: str,
    expected_source: str,
    retired_at: datetime,
) -> dict[str, Any]:
    return membership_retirement_audit_info(
        membership=membership,
        repair_reason=repair_reason,
        expected_source=expected_source,
        retired_at=retired_at,
    )


def _normalize_uuid(value: str, *, code: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise OperatorMembershipRepairError(code, "UUID value is required")
    if "*" in raw:
        raise OperatorMembershipRepairError(
            "wildcard_refused",
            "wildcards are forbidden for operator membership repair",
        )
    try:
        return str(UUID(raw))
    except ValueError as exc:
        raise OperatorMembershipRepairError(code, f"invalid UUID: {raw}") from exc


def _normalize_now(value: datetime | None) -> datetime:
    active = value or datetime.now(timezone.utc)
    if active.tzinfo is None:
        return active.replace(tzinfo=timezone.utc)
    return active.astimezone(timezone.utc)


def _normalized_text(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    return normalized or None


def _datetime_or_none(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = _normalize_now(value)
    return normalized.isoformat()


def _safe_membership_payload(
    membership: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if membership is None:
        return None
    return {
        "membership_id": str(membership.get("membership_id") or ""),
        "user_id": str(membership.get("user_id") or ""),
        "status": _normalized_text(membership.get("status")),
        "source": _normalized_text(membership.get("source")),
        "effective_at": _isoformat(_datetime_or_none(membership.get("effective_at"))),
        "expires_at": _isoformat(_datetime_or_none(membership.get("expires_at"))),
        "canceled_at": _isoformat(_datetime_or_none(membership.get("canceled_at"))),
        "ended_at": _isoformat(_datetime_or_none(membership.get("ended_at"))),
        "created_at": _isoformat(_datetime_or_none(membership.get("created_at"))),
        "updated_at": _isoformat(_datetime_or_none(membership.get("updated_at"))),
        "provider": membership.get("provider"),
        "has_provider_customer_id": bool(membership.get("provider_customer_id")),
        "has_provider_subscription_id": bool(
            membership.get("provider_subscription_id")
        ),
    }


def _safe_retirement_audit_entry(
    row: dict[str, Any],
    *,
    user_id: str,
    membership_id: str,
) -> dict[str, Any]:
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    return {
        "id": str(row.get("id") or ""),
        "timestamp": row.get("created_at"),
        "user_id": str(row.get("user_id") or user_id),
        "membership_id": str(info.get("membership_id") or membership_id),
        "repair_reason": _normalized_optional_display_text(info.get("repair_reason")),
        "previous_status": _normalized_text(info.get("previous_status")),
        "new_status": _normalized_text(info.get("new_status")),
        "operator_path": _normalized_optional_display_text(info.get("operator_path")),
    }


def _normalized_optional_display_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


__all__ = [
    "build_invitation_membership_retirement_audit_projection",
    "build_invitation_membership_retirement_evidence_projection",
    "InvitationMembershipRetirementResult",
    "membership_retirement_audit_info",
    "OperatorMembershipRepairError",
    "retire_active_invitation_membership",
]
