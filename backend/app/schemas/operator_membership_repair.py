from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class InvitationMembershipRetirementProposedMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str | None = None
    expires_at: datetime | None = None
    canceled_at: datetime | None = None
    ended_at: datetime | None = None
    audit_step: str | None = None


class InvitationMembershipRetirementEvidenceProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "invitation_membership_retirement_evidence_projection_v1"
    ] = "invitation_membership_retirement_evidence_projection_v1"
    authority_note: Literal["read_only_operator_observability_no_execution"] = (
        "read_only_operator_observability_no_execution"
    )
    user_id: UUID
    membership_id: UUID
    expected_source: Literal["invitation"] = "invitation"
    source: str | None = None
    status: str | None = None
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    canceled_at: datetime | None = None
    ended_at: datetime | None = None
    provider: str | None = None
    has_provider_customer_id: bool = False
    has_provider_subscription_id: bool = False
    dry_run_classification: Literal["would_mutate", "no_op", "refused"]
    mutated: bool = False
    would_mutate: bool = False
    no_op: bool = False
    previous_status: str | None = None
    resulting_status: str | None = None
    proposed_mutation: InvitationMembershipRetirementProposedMutation
    safe_operator_evidence: dict[str, Any]
    refusal_code: str | None = None
    refusal_message: str | None = None
    refusal_details: dict[str, Any] | None = None


class InvitationMembershipRetirementAuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    timestamp: datetime
    user_id: UUID
    membership_id: UUID
    repair_reason: str | None = None
    previous_status: str | None = None
    new_status: str | None = None
    operator_path: str | None = None


class InvitationMembershipRetirementAuditProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["invitation_membership_retirement_audit_projection_v1"] = (
        "invitation_membership_retirement_audit_projection_v1"
    )
    authority_note: Literal["read_only_billing_log_observability_no_execution"] = (
        "read_only_billing_log_observability_no_execution"
    )
    user_id: UUID
    membership_id: UUID
    audit_step: Literal["operator_invitation_membership_retired"] = (
        "operator_invitation_membership_retired"
    )
    billing_logs: list[InvitationMembershipRetirementAuditEntry]


__all__ = [
    "InvitationMembershipRetirementAuditEntry",
    "InvitationMembershipRetirementAuditProjection",
    "InvitationMembershipRetirementEvidenceProjection",
    "InvitationMembershipRetirementProposedMutation",
]
