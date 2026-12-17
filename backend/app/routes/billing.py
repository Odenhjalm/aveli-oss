from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from ..auth import CurrentUser
from ..beta_route_dependencies import BetaCurrentUserRoute
from ..schemas.billing import (
    BillingPortalSessionResponse,
    OnboardingCheckoutStateResponse,
    ResolveCheckoutSessionRequest,
    ResolveCheckoutSessionResponse,
    SubscriptionCancelIntentResponse,
    SubscriptionCancelRequest,
    SubscriptionCheckoutResponse,
    SubscriptionInterval,
    SubscriptionSessionRequest,
)
from ..services import meta_capi_service
from ..services import subscription_service
from ..services import membership_offer_service
from ..services import stripe_portal_session_service

router = APIRouter(prefix="/api/billing", tags=["billing"])


def _canonical_subscription_error(
    exc: subscription_service.SubscriptionError,
) -> JSONResponse | None:
    """Return coded errors in the format expected by the app's message handler."""
    error_code = getattr(exc, "error_code", None)
    if not error_code:
        return None
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": "error", "error_code": error_code, "message": exc.detail},
    )


@router.get("/membership-offers")
async def membership_offers_endpoint(current: CurrentUser) -> dict:
    try:
        return {"offers": await membership_offer_service.read_membership_offers()}
    except Exception as exc:
        # Provider diagnostics must not become price or account information.
        raise HTTPException(
            status_code=503,
            detail="Medlemskapets pris kunde inte hämtas. Försök igen.",
        ) from exc


@router.post(
    "/create-subscription",
    response_model=SubscriptionCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription_endpoint(
    payload: SubscriptionSessionRequest,
    request: Request,
    current: CurrentUser,
    _beta_policy: BetaCurrentUserRoute,
) -> SubscriptionCheckoutResponse | JSONResponse:
    del _beta_policy
    try:
        acquisition_kwargs: dict[str, str | None] = {}
        if payload.acquisition_intent_id:
            acquisition_kwargs["acquisition_intent_id"] = payload.acquisition_intent_id
            acquisition_kwargs["acquisition_intent_token"] = (
                payload.acquisition_intent_token
            )
        launch = await subscription_service.create_subscription_checkout(
            current,
            payload.interval,
            **acquisition_kwargs,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except subscription_service.SubscriptionConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except subscription_service.SubscriptionError as exc:
        canonical = _canonical_subscription_error(exc)
        if canonical is not None:
            return canonical
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    # MPI-F: the learner's own request is the only moment the server sees the
    # browser's Meta cookies and IP; stored on the order for the webhook twin.
    # Absent signal = no consent = nothing stored. Never fails the checkout.
    # A present one is still refused when the account's consent ledger says
    # no (a withdrawal made on another device); the service checks and clears.
    if payload.marketing_signal is not None:
        await meta_capi_service.attach_signal_to_order(
            order_id=launch.order_id,
            user_id=str(current.get("id") or ""),
            signal=meta_capi_service.capture_signal(
                payload.marketing_signal.model_dump(), request
            ),
        )
    else:
        await meta_capi_service.clear_signal_on_order(launch.order_id)
    return launch


@router.post(
    "/reactivate-membership",
    response_model=SubscriptionCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def reactivate_membership_endpoint(
    current: CurrentUser,
    _beta_policy: BetaCurrentUserRoute,
) -> SubscriptionCheckoutResponse:
    del _beta_policy
    try:
        return await subscription_service.create_membership_reactivation_checkout(
            current
        )
    except subscription_service.SubscriptionConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except subscription_service.SubscriptionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get(
    "/onboarding-checkout-state",
    response_model=OnboardingCheckoutStateResponse,
    response_model_exclude_none=True,
)
async def onboarding_checkout_state_endpoint(
    current: CurrentUser,
    interval: SubscriptionInterval = SubscriptionInterval.month,
) -> OnboardingCheckoutStateResponse | JSONResponse:
    try:
        return await subscription_service.get_onboarding_checkout_state(
            current,
            interval,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except subscription_service.SubscriptionConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except subscription_service.SubscriptionError as exc:
        canonical = _canonical_subscription_error(exc)
        if canonical is not None:
            return canonical
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.post(
    "/resolve-checkout-session",
    response_model=ResolveCheckoutSessionResponse,
    response_model_exclude_none=True,
)
async def resolve_checkout_session_endpoint(
    payload: ResolveCheckoutSessionRequest,
    current: CurrentUser,
    response: Response,
) -> ResolveCheckoutSessionResponse:
    try:
        result = await subscription_service.resolve_checkout_session(
            current,
            session_id=payload.session_id,
            order_id=payload.order_id,
        )
    except subscription_service.SubscriptionConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except subscription_service.SubscriptionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    if result.resolution_status == "pending":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post(
    "/cancel-subscription-intent",
    response_model=SubscriptionCancelIntentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def cancel_subscription_intent(
    payload: SubscriptionCancelRequest, current: CurrentUser
) -> SubscriptionCancelIntentResponse:
    try:
        result = await subscription_service.cancel_subscription_intent(
            current, subscription_id=payload.subscription_id
        )
    except subscription_service.SubscriptionConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except subscription_service.SubscriptionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return SubscriptionCancelIntentResponse.model_validate(result)


@router.post(
    "/portal-session",
    response_model=BillingPortalSessionResponse,
)
async def billing_portal_session_endpoint(
    current: CurrentUser,
) -> BillingPortalSessionResponse | JSONResponse:
    """Create a Stripe billing portal link for authenticated users, including those who lost access to their membership."""
    try:
        url = await stripe_portal_session_service.create_portal_session(current)
    except stripe_portal_session_service.PortalSessionError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "status": "error",
                "error_code": exc.error_code,
                "message": exc.message,
            },
        )
    return BillingPortalSessionResponse(url=url)


@router.post(
    "/apple/cancel-subscription-intent",
    response_model=SubscriptionCancelIntentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def apple_cancel_subscription_intent(
    current: CurrentUser,
) -> SubscriptionCancelIntentResponse:
    try:
        result = (
            await subscription_service.external_provider_cancel_subscription_intent(
                current,
                provider="apple_iap",
            )
        )
    except subscription_service.SubscriptionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return SubscriptionCancelIntentResponse.model_validate(result)


@router.post(
    "/google/cancel-subscription-intent",
    response_model=SubscriptionCancelIntentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def google_cancel_subscription_intent(
    current: CurrentUser,
) -> SubscriptionCancelIntentResponse:
    try:
        result = (
            await subscription_service.external_provider_cancel_subscription_intent(
                current,
                provider="google_play_billing",
            )
        )
    except subscription_service.SubscriptionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return SubscriptionCancelIntentResponse.model_validate(result)
