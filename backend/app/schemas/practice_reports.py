"""Closed, input-hiding C3 practice report and recipient commands."""

from typing import Annotated, Literal, Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr, Field, TypeAdapter


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ConfirmationWrite(Closed):
    command_id: UUID
    held_as_booked: StrictBool
    recommends_provider: StrictBool
    not_family_attestation: StrictBool
    note: StrictStr | None


class PracticeApprovalWrite(Closed):
    """DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1: the family teacher approves a learner's practice."""

    command_id: UUID


class CorrectionBase(Closed):
    command_id: UUID
    expected_response_ref: UUID


class Replace(CorrectionBase):
    kind: Literal["replace"]
    held_as_booked: StrictBool
    recommends_provider: StrictBool
    not_family_attestation: StrictBool
    note: StrictStr | None
    expected_note_revision_ref: UUID | None


class Withdraw(CorrectionBase):
    kind: Literal["withdraw"]


class NoteRevision(CorrectionBase):
    kind: Literal["note_revision"]
    expected_note_revision_ref: UUID | None
    note: StrictStr | None


ConfirmationCorrection = TypeAdapter(
    Annotated[Replace | Withdraw | NoteRevision, Field(discriminator="kind")]
)


class ReflectionWriteV1(Closed):
    command_id: UUID
    expected_revision: UUID | None
    template_ref: StrictStr
    # Exact value types are checked after scoped current field policy. C3 gives
    # an identified closed field precedence over generic value-type rejection.
    answers: dict[StrictStr, Any]


class ReflectionWriteV2(ReflectionWriteV1):
    variant_id: StrictStr | None


# Presence, including null, is meaningful. The selected pinned schema is also
# checked by the service, so a V2 request cannot downgrade to a V1 request.
ReflectionWrite = TypeAdapter(ReflectionWriteV2 | ReflectionWriteV1)
