
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


ClosureWindowState = Literal[
    # The lesson has closed, removal has not run, and this teacher owns the
    # Gathering. Items may be empty and the window is still offered.
    "offered",
    "already_removed",
    # Nobody wrote in this lesson, so there is no conversation to offer over.
    "no_conversation",
    # This subject does not own the Gathering. No learner ever reaches this
    # surface (`LLCA` §5); a non-owning teacher reaches it and is told nothing
    # about the conversation.
    "not_offered",
]


class ClosureWindowItem(BaseModel):

    model_config = ConfigDict(extra="forbid")

    message_id: UUID
    message_sequence: int
    author_display_name: str | None = None
    author_state: Literal["active", "tombstoned"]
    message_body: str | None = None
    created_at: datetime | None = None

    # Whether this item can actually be saved. `False` only for the tombstoned
    # author case: `LLCA` §4 makes the erasure anchor constitutive of a promoted
    # message, and there is none to attach.
    promotable: bool = True


class ClosureWindowResponse(BaseModel):
    """The window's projection. Render this; compute nothing from it."""

    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    state: ClosureWindowState
    items: list[ClosureWindowItem] = Field(default_factory=list)

    target_classroom_id: UUID | None = None

    # The window's copy, from the backend text catalog.
    # `system_text_authority_contract.md` §1: *"The frontend is never a valid
    # authority for user-facing product text"* and §2's only allowed chain runs
    # contract text ID -> backend catalog -> typed API response -> frontend
    # render model -> UI. This field is that third link. It fails closed: a
    # window whose texts could not be composed carries none, and the surface
    # renders nothing rather than inventing a fallback (§1, §8).
    text_bundles: list[dict[str, Any]] = Field(default_factory=list)


class ClosureWindowSaveRequest(BaseModel):
    """Intent only: which messages to save. `C2` §4.

    No target. No ordering. No visibility. An empty list is a legitimate
    submission and is exactly equivalent to dismissing the window — `LLCA` §3.5
    makes preserving nothing the default, not an error.
    """

    model_config = ConfigDict(extra="forbid")

    saved_message_ids: list[UUID] = Field(default_factory=list)


class ClosureWindowSaveResponse(BaseModel):
    """Report the items saved to the permanent record at closure."""

    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    saved_count: int = 0
    refused_message_ids: list[UUID] = Field(default_factory=list)
    target_classroom_id: UUID | None = None
    # The contents are gone once this is true, which it always is after a run
    # that reached removal. Reported so the surface can move to its final state
    # without a second read.
    contents_removed: bool = False
