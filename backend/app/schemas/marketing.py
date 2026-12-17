from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MarketingConversionSignal(BaseModel):

    model_config = ConfigDict(extra="forbid")

    fbp: str = Field(..., min_length=8, max_length=96)
    fbc: str | None = Field(default=None, min_length=8, max_length=560)
    consent_version: int = Field(..., ge=1, le=1000)


class ConversionSignalRequest(BaseModel):
    """`POST /api/marketing/conversion-signal` — the server-side twin of a
    pixel event the browser has just fired. Only CompleteRegistration is
    accepted here; Purchase is settled by the Stripe webhook, never by a
    client claim."""

    model_config = ConfigDict(extra="forbid")

    event_name: Literal["CompleteRegistration"]
    event_id: str = Field(..., min_length=8, max_length=64, pattern=r"^[0-9A-Za-z_-]+$")
    marketing_signal: MarketingConversionSignal
    # First-party bearer capability only; never passed to the CAPI builder.
    attribution_token: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ConversionSignalResponse(BaseModel):
    status: Literal["accepted", "dropped", "disabled"]


class ConversionSignalRevokeResponse(BaseModel):
    status: Literal["revoked", "disabled"]
    revoked: int


class ConsentDecisionRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    choice: Literal["granted", "declined"]
    consent_version: int = Field(..., ge=1, le=1000)
    expected_user_id: UUID | None = None
    decided_at: datetime | None = None


class ConsentDecisionResponse(BaseModel):
    status: Literal["recorded", "ignored"]


class ConsentLedgerDay(BaseModel):

    model_config = ConfigDict(extra="forbid")

    day: str
    decisions: int
    granted: int
    declined: int
    subjects: int


class ConsentLedgerTotals(BaseModel):
    """Sum counts across the window. Omit subjects because the same account can appear on multiple days."""

    model_config = ConfigDict(extra="forbid")

    decisions: int
    granted: int
    declined: int


class ConsentLedgerSummaryResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    ledger: Literal["app.marketing_consent_decisions"]
    population: Literal["authenticated_accounts_including_migrated_refusals"]
    population_note: str
    since: str
    days: list[ConsentLedgerDay]
    totals: ConsentLedgerTotals
