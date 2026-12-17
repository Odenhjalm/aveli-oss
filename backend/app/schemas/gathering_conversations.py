
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


GatheringConversationState = Literal["empty", "active"]
GatheringConversationReasonCode = Literal[
    "gathering_conversation_empty",
    "gathering_conversation_active",
]

GatheringConversationMessageVisibility = Literal[
    "accepted",
    "restored",
    "hidden",
    "redacted",
    "deleted",
]


class GatheringConversationSummaryProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: GatheringConversationState
    reason_code: GatheringConversationReasonCode
    conversation_id: UUID
    gathering_id: UUID
    unread_count: int = Field(ge=0)
    latest_message_sequence: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_summary_state(self) -> "GatheringConversationSummaryProjection":
        if self.state == "empty":
            if (
                self.reason_code != "gathering_conversation_empty"
                or self.unread_count != 0
                or self.latest_message_sequence is not None
            ):
                raise ValueError(
                    "empty Gathering Conversation summary must not expose activity"
                )
            return self

        if self.reason_code != "gathering_conversation_active":
            raise ValueError("active Gathering Conversation summary reason mismatch")
        if self.latest_message_sequence is None:
            raise ValueError(
                "active Gathering Conversation summary requires latest message"
            )
        return self


class GatheringConversationAuthorDisplayProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1)
    avatar_url: str | None = None

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("author display name is required")
        return normalized


class GatheringConversationMessageProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: UUID
    message_sequence: int = Field(ge=1)
    author_subject_id: UUID | None = None
    author_state: Literal["active", "tombstoned"] = "active"
    author_display: GatheringConversationAuthorDisplayProjection
    visibility_state: GatheringConversationMessageVisibility
    message_body: str | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def _validate_message_projection(self) -> "GatheringConversationMessageProjection":
        # A tombstoned author is a deleted account, and a projection is one of
        # the places their identity could leak back out. The anchor is already
        # dropped upstream; this states the same thing as a shape, so no author
        # display carrying an avatar can be constructed for one at all.
        if self.author_state == "tombstoned":
            if self.author_subject_id is not None:
                raise ValueError("tombstoned Gathering authors expose no subject")
            if self.author_display.avatar_url is not None:
                raise ValueError("tombstoned Gathering authors expose no avatar")

        if self.visibility_state in {"accepted", "restored", "hidden"}:
            if self.message_body is None or not self.message_body.strip():
                raise ValueError("content-bearing Gathering messages require a body")
            return self

        if self.message_body is not None:
            raise ValueError("removed Gathering messages must not expose a body")
        return self


class GatheringConversationProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: GatheringConversationSummaryProjection
    messages: list[GatheringConversationMessageProjection]

    @model_validator(mode="after")
    def _validate_projection(self) -> "GatheringConversationProjection":
        if self.summary.state == "empty" and self.messages:
            raise ValueError("empty Gathering Conversation must not expose messages")
        sequences = [message.message_sequence for message in self.messages]
        if sequences != sorted(sequences):
            raise ValueError("Gathering Conversation projection must preserve order")
        if len(set(sequences)) != len(sequences):
            raise ValueError("Gathering Conversation order admits no duplicate position")
        return self


class GatheringConversationAcceptMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_body: str = Field(min_length=1, max_length=4000)

    @field_validator("message_body")
    @classmethod
    def _validate_message_body(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message_body is required")
        return normalized


class GatheringConversationMessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation: GatheringConversationProjection
    message: GatheringConversationMessageProjection


class GatheringConversationModerationRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


class GatheringConversationReadStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    through_message_id: UUID | None = None


class GatheringConversationReadStateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation: GatheringConversationProjection
    last_read_message_sequence: int = Field(ge=0)
