from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TeacherMembershipRecoveryRequest(BaseModel):
    """Internal operator-approved intent. Provider evidence cannot be submitted here."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: UUID
    teacher_id: UUID
    user_id: UUID
    evidence_id: UUID
    reason: str = Field(min_length=1, max_length=2000)


class TeacherMembershipRecoveryResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["recovered"]
    request_id: UUID
    evidence_id: UUID
    user_id: UUID
    membership_id: UUID
    source: Literal["teacher_manual_grant"]
    effective_at: datetime
    expires_at: datetime
    duration_months: Literal[12]
