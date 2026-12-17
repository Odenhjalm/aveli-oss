"""Closed projection types for C3-S02w/x. Private field bodies have no representation."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictBool


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Body(Closed):
    body: str


class Presentation(Body):
    title: str


class SessionTime(Closed):
    starts_at: datetime
    ends_at: datetime
    schedule_display: str


class QualityRead(Closed):
    quality_ref: UUID
    credential_ref: UUID
    booking_refs: list[UUID]
    actor_refs: list[UUID]
    session_times: list[SessionTime]
    own_teacher_recipient: StrictBool
    mutual_confirmation: StrictBool
    relationship_presentations: list[Body]
    correction_refs: list[UUID]
    warning_state: Literal["none", "correction_after_issue"]
    presentation: Presentation
    actions: list = Field(max_length=0)


class ListPresentation(Closed):
    more_label: str


class QualityList(Closed):
    items: list[QualityRead]
    next_cursor: str | None
    list_presentation: ListPresentation | None
    presentation: Presentation
