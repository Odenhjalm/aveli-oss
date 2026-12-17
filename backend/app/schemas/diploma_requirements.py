
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1)]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LegacyPolicy(Closed):
    kind: Literal["legacy_recipient_count_v1"]
    minimum_unique_recipients: Annotated[int, Field(strict=True, gt=0)]


class QualifiedPolicy(Closed):
    kind: Literal["qualified_recipients_or_teacher_v1"]


class TeacherSetPolicy(Closed):
    """DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1: the course teacher sets the number."""

    kind: Literal["teacher_set_recipient_count_v1"]
    required_recipient_count: Annotated[int, Field(strict=True, ge=1, le=10)]


class Subtests(Closed):
    requirement_type: Literal["subtests"]


class FinalExam(Closed):
    requirement_type: Literal["final_exam"]


class Practice(Closed):
    requirement_type: Literal["practice"]
    qualification_policy: Annotated[
        LegacyPolicy | QualifiedPolicy | TeacherSetPolicy, Field(discriminator="kind")
    ]
    required_duration_minutes: Annotated[
        int, Field(strict=True, ge=15, le=180, multiple_of=5)
    ]
    method_text: NonEmpty
    pdf_template_refs: list[NonEmpty]
    reflection_template_ref: NonEmpty

    @model_validator(mode="after")
    def content(self):
        if not self.method_text.strip() or not self.reflection_template_ref.strip():
            raise ValueError("empty requirement content")
        if len(self.pdf_template_refs) != len(set(self.pdf_template_refs)):
            raise ValueError("duplicate material reference")
        return self


class DraftPut(Closed):
    command_id: UUID
    expected_draft_revision: NonEmpty | None
    requirements: tuple[Subtests, FinalExam, Practice]


class Publish(Closed):
    command_id: UUID
    expected_draft_revision: NonEmpty


class PdfUploadCreate(Closed):
    command_id: UUID
    media_type: Literal["document"]
    filename: NonEmpty
    mime_type: Literal["application/pdf"]
    size_bytes: Annotated[int, Field(strict=True, gt=0)]


class PdfRevisionRegister(Closed):
    command_id: UUID
    media_asset_id: UUID
    label: NonEmpty

    @model_validator(mode="after")
    def nonblank(self):
        if not self.label.strip():
            raise ValueError("empty label")
        return self


class PdfUploadComplete(Closed):
    pass
