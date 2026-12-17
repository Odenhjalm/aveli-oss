
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ProAnswerSource = Literal["diploma_view"]  # DPP-PRO-ORDER-AMENDMENT-v1 rule 2
ProReasonCode = Literal["conduct_promises_results", "conduct_health_care", "conduct_diploma_as_title"]
_REVISION = Field(pattern=r"^[0-9]{1,18}$")
_SHA256 = Field(pattern=r"^[0-9a-f]{64}$")


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DiplomaAnchor(_Closed):
    kind: Literal["diploma"]
    attempt_id: UUID


class ProPresentationWrite(_Closed):
    command_id: UUID
    anchor: DiplomaAnchor
    source: ProAnswerSource


class ProAnswerWrite(_Closed):
    command_id: UUID
    answer: Literal["yes", "no"]
    source: ProAnswerSource
    presentation_ref: str | None = Field(default=None, min_length=1, max_length=128)


class ProApplicationSubmit(_Closed):
    command_id: UUID
    source: ProAnswerSource
    terms_version_ref: str = Field(min_length=1, max_length=200)
    document_sha256: str = _SHA256
    terms_accepted: bool


class ProReviewDecisionWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION
    outcome: Literal["approve", "reject"]
    reason_code: ProReasonCode | None = None


class ProSuspensionWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION
    reason_code: ProReasonCode | None = None


class ProReinstatementDecisionWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION
    outcome: Literal["reinstate", "keep_suspended"]
