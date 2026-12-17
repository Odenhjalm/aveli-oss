from __future__ import annotations

from typing import Literal
from urllib.parse import quote
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CourseEntrySummaryCover(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)
    alt: str | None = None


class CourseEntrySummaryCTAAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["open_course_entry"] = "open_course_entry"
    route: str = Field(min_length=1)
    course_id: UUID
    course_slug: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_course_entry_route(self) -> "CourseEntrySummaryCTAAction":
        expected = f"/course/{quote(self.course_slug, safe='')}"
        if self.route != expected:
            raise ValueError("Course Entry summary CTA must target the course entry")
        return self


class CourseEntrySummaryCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["open_course_entry"] = "open_course_entry"
    label: str = Field(min_length=1)
    enabled: Literal[True] = True
    reason_code: str | None = None
    reason_text: str | None = None
    action: CourseEntrySummaryCTAAction


class CourseEntrySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cover: CourseEntrySummaryCover | None = None
    lesson_title: str = Field(min_length=1)
    lesson_label: str = Field(min_length=1)
    cta: CourseEntrySummaryCTA
