
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ConnectContext = Literal["final_exam_result", "requirements_view", "diploma_view", "teacher_settings"]
_REVISION = Field(pattern=r"^[0-9]{1,18}$")


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ConnectAccountRequestWrite(_Closed):
    """The seller's own request: a teacher's in the settings, a Pro member's at the diploma."""

    command_id: UUID
    context: Literal["teacher_settings", "diploma_view"]
    context_ref: UUID


class ConnectOnboardingLinkWrite(_Closed):
    command_id: UUID
    context: ConnectContext
    context_ref: UUID


class ConnectStatusRefreshWrite(_Closed):
    command_id: UUID
    context: ConnectContext
    context_ref: UUID


class ConnectClosureRequestWrite(_Closed):
    command_id: UUID
    context: ConnectContext
    context_ref: UUID


class ConnectClosureRequestWithdrawalWrite(_Closed):
    command_id: UUID
    context: ConnectContext
    context_ref: UUID


class ConnectCreationResumptionWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION


class ConnectReviewWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION
    outcome: Literal["retain", "close"]


class ConnectClosureDecisionWrite(_Closed):
    command_id: UUID
    expected_revision: str = _REVISION
    outcome: Literal["close", "retain"]
