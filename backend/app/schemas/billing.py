from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from .marketing import MarketingConversionSignal


class SubscriptionInterval(str, Enum):
    month = "month"
    year = "year"


class SubscriptionSessionRequest(BaseModel):
    interval: SubscriptionInterval = Field(...)
    acquisition_intent_id: str | None = Field(default=None, min_length=1)
    acquisition_intent_token: str | None = Field(default=None, min_length=16)
    # Present only when the learner has granted marketing consent (MPI-F);
    # stored on the order so the Stripe webhook can send the Purchase twin.
    marketing_signal: MarketingConversionSignal | None = None


class SubscriptionCheckoutResponse(BaseModel):
    client_secret: str
    session_id: str
    order_id: str


class BillingPortalSessionResponse(BaseModel):
    """Return a short-lived Stripe customer portal link for the signed-in customer."""

    url: str


class OnboardingCheckoutRecoveryAction(str, Enum):
    none = "none"
    resume_checkout = "resume_checkout"
    restart_checkout = "restart_checkout"
    wait_for_settlement = "wait_for_settlement"
    contact_support = "contact_support"


class OnboardingCheckoutLaunchData(BaseModel):
    client_secret: str
    session_id: str
    order_id: str


class OnboardingCheckoutStateResponse(BaseModel):
    action: OnboardingCheckoutRecoveryAction
    reason: str | None = None
    launch: OnboardingCheckoutLaunchData | None = None
    retry_after_ms: int | None = None
    entry_state_refresh_required: bool | None = None


class MembershipReactivationRequest(BaseModel):
    pass


class ResolveCheckoutSessionRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    order_id: str | None = None


class ResolveCheckoutSessionResponse(BaseModel):
    resolution_status: Literal[
        "resolved",
        "already_resolved",
        "expired",
        "canceled",
        "pending",
    ]
    session_id: str
    order_id: str
    entry_state_refresh_required: bool | None = None
    retry_after_ms: int | None = None
    # Use the Stripe session total in the currency's minor units.
    amount_total: int | None = None
    # Lower-case ISO currency code ("sek"), paired with amount_total.
    currency: str | None = None


class SubscriptionCancelRequest(BaseModel):
    subscription_id: str | None = None


class SubscriptionCancelIntentResponse(BaseModel):
    ok: bool
    provider: str
    message: str
    subscription_id: str | None = None
    cancel_at_period_end: bool | None = None
    current_period_end: datetime | None = None
    no_op: bool | None = None
    no_op_reason: str | None = None
    requires_external_management: bool | None = None
    provider_mutation_performed: bool | None = None
