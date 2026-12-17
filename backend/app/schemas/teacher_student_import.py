from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TeacherImportRecipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_id: UUID
    # Same email shape as the existing login/signup/reset forms. This is
    # syntactic validation; delivery is verified separately by the importer.
    email: str = Field(
        strict=True,
        min_length=3,
        max_length=320,
        pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    )
    premium_course_ids: list[UUID]
    allow_concurrent_intro: bool
    send_welcome_email: bool

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("email must be a string")
        return value.strip().lower()

    @field_validator("premium_course_ids")
    @classmethod
    def unique_courses(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate premium course")
        return sorted(value, key=str)


class TeacherImportPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: UUID
    teacher_id: UUID
    intro_course_id: UUID
    approved_by: Literal["person:owner"]
    reason: str = Field(min_length=1, max_length=2000)
    recipients: list[TeacherImportRecipient] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def unique_recipients(self) -> "TeacherImportPlan":
        if len({r.email for r in self.recipients}) != len(self.recipients):
            raise ValueError("duplicate normalized recipient email")
        if len({r.recipient_id for r in self.recipients}) != len(self.recipients):
            raise ValueError("duplicate recipient id")
        if not self.reason.strip():
            raise ValueError("reason is required")
        self.recipients.sort(key=lambda r: str(r.recipient_id))
        return self
