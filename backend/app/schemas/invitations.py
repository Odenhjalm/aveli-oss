from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreateInvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    course_ids: list[str]
    free_days: int | None = Field(default=None, ge=1)
    free_months: int | None = Field(default=None, ge=1)


class RedeemInvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str


class InvitationActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
    password: str | None = None


class InvitationEntryResponse(BaseModel):
    valid: bool
    expired: bool
    redeemed: bool
    requires_auth: bool
    email: str
    teacher_display_name: str
    has_membership: bool
    has_course_access: bool
    next_action: Literal[
        "create_password",
        "authenticate",
        "continue",
        "account_mismatch",
        "expired",
        "unavailable",
    ] = "unavailable"
    password_reset_allowed: bool = False


class InvitationResponse(BaseModel):
    id: str
    status: str
    email: str
    course_ids: list[str]
    membership_duration: dict[str, Any] | None = None
    token: str


class PendingInvitationCourse(BaseModel):
    id: UUID
    title: str


class PendingInvitationMembershipDuration(BaseModel):
    unit: Literal["days", "months"]
    value: int = Field(ge=1)


class PendingInvitation(BaseModel):
    invitation_id: UUID
    teacher_display_name: str
    has_membership: bool
    membership_duration: PendingInvitationMembershipDuration | None = None
    courses: list[PendingInvitationCourse]
    expires_at: datetime


class PendingInvitationsResponse(BaseModel):
    invitations: list[PendingInvitation]


class RedeemResponse(BaseModel):
    status: str
    granted_courses: list[str]
    membership_status: str | None = None
