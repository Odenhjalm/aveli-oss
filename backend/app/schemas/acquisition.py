from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AcquisitionIntentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offer_id: UUID | None = None
    campaign_id: str | None = Field(default=None, max_length=128)
    package_id: UUID | None = None
    referrer_user_id: UUID | None = None
    offer_link_token: str | None = Field(default=None, min_length=16, max_length=256)
    originating_path: str | None = Field(default=None, max_length=512)
    destination_path: str | None = Field(default=None, max_length=512)


class AcquisitionIntentCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acquisition_intent_id: UUID
    acquisition_intent_token: str = Field(min_length=16)
    status: str
    destination_path: str
    expires_at: datetime


class AcquisitionIntentBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acquisition_intent_token: str | None = Field(default=None, min_length=16)


class AcquisitionIntentBindResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acquisition_intent_id: UUID
    status: str
    destination_path: str


class AcquisitionContinuationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination_path: str | None = None
    status: str
    reason_code: str | None = None
