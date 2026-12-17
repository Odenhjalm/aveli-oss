from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class InvitationDeliverabilityMembershipGrantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    duration_unit: str | None = None
    duration_value: int | None = None


class InvitationDeliverabilityCourseGrantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = 0
    course_ids: list[UUID] = Field(default_factory=list)


class InvitationDeliverabilityProposedMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_state: str | None = None
    delivery_state_reason: str | None = None
    event_type: str | None = None


class InvitationDeliverabilityEvidenceProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["invitation_deliverability_evidence_projection_v1"] = (
        "invitation_deliverability_evidence_projection_v1"
    )
    authority_note: Literal["read_only_operator_observability_no_execution"] = (
        "read_only_operator_observability_no_execution"
    )
    invitation_id: UUID
    recipient_email: str | None = None
    status: str | None = None
    delivery_state: str | None = None
    delivery_state_reason: str | None = None
    redeemed: bool = False
    redeemed_at: datetime | None = None
    expires_at: datetime | None = None
    teacher_id: UUID | None = None
    membership_grant_summary: InvitationDeliverabilityMembershipGrantSummary
    course_grant_summary: InvitationDeliverabilityCourseGrantSummary
    dry_run_classification: Literal["would_mutate", "no_op", "refused"]
    mutated: bool = False
    would_mutate: bool = False
    no_op: bool = False
    previous_status: str | None = None
    resulting_status: str | None = None
    previous_delivery_state: str | None = None
    resulting_delivery_state: str | None = None
    proposed_mutation: InvitationDeliverabilityProposedMutation
    safe_operator_evidence: dict[str, Any]
    refusal_code: str | None = None
    refusal_message: str | None = None
    refusal_details: dict[str, Any] | None = None


class InvitationDeliverabilityAuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    timestamp: datetime
    event_type: str
    previous_delivery_state: str | None = None
    new_delivery_state: str | None = None
    repair_reason: str | None = None
    operator_path: str | None = None


class InvitationDeliverabilityAuditProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["invitation_deliverability_audit_projection_v1"] = (
        "invitation_deliverability_audit_projection_v1"
    )
    authority_note: Literal[
        "read_only_invitation_lifecycle_observability_no_execution"
    ] = "read_only_invitation_lifecycle_observability_no_execution"
    invitation_id: UUID
    audit_event_type: Literal["operator_invitation_marked_undeliverable"] = (
        "operator_invitation_marked_undeliverable"
    )
    lifecycle_events: list[InvitationDeliverabilityAuditEntry]


__all__ = [
    "InvitationDeliverabilityAuditEntry",
    "InvitationDeliverabilityAuditProjection",
    "InvitationDeliverabilityCourseGrantSummary",
    "InvitationDeliverabilityEvidenceProjection",
    "InvitationDeliverabilityMembershipGrantSummary",
    "InvitationDeliverabilityProposedMutation",
]
