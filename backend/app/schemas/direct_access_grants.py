from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DirectAccessGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    email: str | None = None
    user_id: UUID | None = None
    course_ids: list[UUID] = Field(default_factory=list)
    course_family_ids: list[UUID] = Field(default_factory=list)
    membership_duration_days: int | None = Field(default=None, ge=1)
    reason: str
    note: str | None = None


class DirectAccessGrantMembershipResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["not_requested", "created", "noop_active", "reactivated"]
    membership_id: UUID | None = None
    source: str | None = None
    expires_at: datetime | None = None


class DirectAccessGrantCreatedEnrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    enrollment_id: UUID


class DirectAccessGrantExistingEnrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    enrollment_id: UUID
    source: str


class DirectAccessGrantResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["succeeded", "idempotent_replay"]
    request_id: UUID
    audit_event_id: UUID
    target_user_id: UUID
    target_email: str | None = None
    membership_result: DirectAccessGrantMembershipResult
    requested_courses: list[UUID]
    requested_families: list[UUID]
    expanded_courses: list[UUID]
    created_enrollments: list[DirectAccessGrantCreatedEnrollment]
    existing_enrollments: list[DirectAccessGrantExistingEnrollment]
