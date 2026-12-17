from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..auth import get_current_user, oauth2_scheme
from ..config import settings
from ..permissions import AdminEntryUser, require_admin
from ..schemas.account_deletion import (
    AccountDeletionDryRunResponse,
    AccountDeletionExecuteRequest,
    AccountDeletionExecuteResponse,
    AccountDeletionLifecycleProjection,
    AccountDeletionOperatorMarkRecoveredRequest,
    AccountDeletionOperatorStuckResponse,
)
from ..schemas.operator_membership_repair import (
    InvitationMembershipRetirementAuditProjection,
    InvitationMembershipRetirementEvidenceProjection,
)
from ..schemas.operator_invitation_deliverability import (
    InvitationDeliverabilityAuditProjection,
    InvitationDeliverabilityEvidenceProjection,
)
from ..schemas.operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferCommerceInventoryProjection,
)
from ..schemas.operator_canonical_family_offer_preparation_plan import (
    CanonicalFamilyOfferPreparationExecuteRequest,
    CanonicalFamilyOfferPreparationExecuteResponse,
    CanonicalFamilyOfferPreparationPlanProjection,
)
from ..schemas.operator_canonical_family_offer_ratification import (
    CanonicalFamilyOfferRatificationProjection,
)
from ..schemas.premium_offer_family_binding_rollout import (
    PremiumOfferFamilyBindingRolloutRequest,
    PremiumOfferFamilyBindingRolloutResponse,
)
from ..schemas.storekit_product_matrix import (
    AppleStoreKitProductMatrixProjection,
    AppleStoreKitProviderEnvironment,
)
from ..services import (
    account_deletion_service,
    operator_canonical_family_offer_inventory_service,
    operator_canonical_family_offer_preparation_plan_service,
    operator_canonical_family_offer_ratification_service,
    operator_invitation_deliverability_service,
    operator_membership_repair_service,
    premium_offer_family_binding_rollout_service,
    storekit_product_matrix,
)

router = APIRouter(prefix="/operator", tags=["operator"])


@router.get(
    "/storekit/apple-product-matrix",
    response_model=AppleStoreKitProductMatrixProjection,
    response_model_exclude_none=False,
)
async def apple_storekit_product_matrix(
    current: AdminEntryUser,
    provider_environment: AppleStoreKitProviderEnvironment = Query(default="sandbox"),
) -> AppleStoreKitProductMatrixProjection:
    del current
    return await storekit_product_matrix.build_apple_storekit_product_matrix(
        provider_environment=provider_environment,
    )


@router.get(
    "/commerce/family-offers/inventory",
    response_model=CanonicalFamilyOfferCommerceInventoryProjection,
    response_model_exclude_none=False,
)
async def canonical_family_offer_commerce_inventory(
    current: AdminEntryUser,
) -> CanonicalFamilyOfferCommerceInventoryProjection:
    del current
    return (
        await operator_canonical_family_offer_inventory_service.build_canonical_family_offer_commerce_inventory()
    )


@router.get(
    "/commerce/family-offers/ratification",
    response_model=CanonicalFamilyOfferRatificationProjection,
    response_model_exclude_none=False,
)
async def canonical_family_offer_ratification(
    current: AdminEntryUser,
) -> CanonicalFamilyOfferRatificationProjection:
    del current
    return (
        await operator_canonical_family_offer_ratification_service.build_canonical_family_offer_ratification()
    )


@router.get(
    "/commerce/family-offers/preparation-plan",
    response_model=CanonicalFamilyOfferPreparationPlanProjection,
    response_model_exclude_none=False,
)
async def canonical_family_offer_preparation_plan(
    current: AdminEntryUser,
) -> CanonicalFamilyOfferPreparationPlanProjection:
    del current
    return (
        await operator_canonical_family_offer_preparation_plan_service.build_canonical_family_offer_preparation_plan()
    )


@router.post(
    "/commerce/family-offers/preparation-plan/execute",
    response_model=CanonicalFamilyOfferPreparationExecuteResponse,
    response_model_exclude_none=False,
)
async def execute_canonical_family_offer_preparation_plan(
    payload: CanonicalFamilyOfferPreparationExecuteRequest,
    current: AdminEntryUser,
) -> CanonicalFamilyOfferPreparationExecuteResponse:
    try:
        execute_plan = (
            operator_canonical_family_offer_preparation_plan_service.execute_canonical_family_offer_preparation_plan
        )
        return await execute_plan(
            plan_digest=payload.plan_digest,
            confirmation_phrase=payload.confirmation_phrase,
            action_ids=payload.action_ids,
            expected_action_count=payload.expected_action_count,
            expected_course_group_ids=payload.expected_course_group_ids,
            operator_reason=payload.operator_reason,
            operator_subject_id=str(current["id"]),
        )
    except operator_canonical_family_offer_preparation_plan_service.CanonicalFamilyOfferPreparationExecuteError as exc:
        detail = {"error_code": exc.code}
        if exc.details:
            detail["details"] = exc.details
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc


@router.post(
    "/commerce/family-offers/bindings/{binding_id}/rollout",
    response_model=PremiumOfferFamilyBindingRolloutResponse,
    response_model_exclude_none=False,
)
async def set_premium_offer_family_binding_rollout(
    binding_id: UUID,
    payload: PremiumOfferFamilyBindingRolloutRequest,
    current: AdminEntryUser,
) -> PremiumOfferFamilyBindingRolloutResponse:
    try:
        return await premium_offer_family_binding_rollout_service.set_binding_rollout_state(
            binding_id=str(binding_id),
            next_rollout_state=payload.next_rollout_state,
            expected_special_offer_id=str(payload.expected_special_offer_id),
            operator_reason=payload.operator_reason,
            operator_subject_id=str(current["id"]),
        )
    except premium_offer_family_binding_rollout_service.PremiumOfferFamilyBindingRolloutError as exc:
        detail = {"error_code": exc.code}
        if exc.details:
            detail["details"] = exc.details
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc


@router.get(
    "/invitations/{invitation_id}/deliverability/evidence",
    response_model=InvitationDeliverabilityEvidenceProjection,
    response_model_exclude_none=False,
)
async def invitation_deliverability_evidence(
    invitation_id: UUID,
    current: AdminEntryUser,
) -> InvitationDeliverabilityEvidenceProjection:
    del current
    result = await operator_invitation_deliverability_service.build_invitation_deliverability_evidence_projection(
        invitation_id=str(invitation_id),
    )
    return InvitationDeliverabilityEvidenceProjection.model_validate(result)


@router.get(
    "/invitations/{invitation_id}/deliverability/audit-log",
    response_model=InvitationDeliverabilityAuditProjection,
    response_model_exclude_none=False,
)
async def invitation_deliverability_audit_log(
    invitation_id: UUID,
    current: AdminEntryUser,
    limit: int = Query(default=50, ge=1, le=100),
) -> InvitationDeliverabilityAuditProjection:
    del current
    result = await operator_invitation_deliverability_service.build_invitation_deliverability_audit_projection(
        invitation_id=str(invitation_id),
        limit=limit,
    )
    return InvitationDeliverabilityAuditProjection.model_validate(result)


@router.get(
    "/users/{user_id}/invitation-memberships/{membership_id}/retirement/evidence",
    response_model=InvitationMembershipRetirementEvidenceProjection,
    response_model_exclude_none=False,
)
async def invitation_membership_retirement_evidence(
    user_id: UUID,
    membership_id: UUID,
    current: AdminEntryUser,
) -> InvitationMembershipRetirementEvidenceProjection:
    del current
    result = await operator_membership_repair_service.build_invitation_membership_retirement_evidence_projection(
        user_id=str(user_id),
        membership_id=str(membership_id),
    )
    return InvitationMembershipRetirementEvidenceProjection.model_validate(result)


@router.get(
    "/users/{user_id}/invitation-memberships/{membership_id}/retirement/audit-log",
    response_model=InvitationMembershipRetirementAuditProjection,
    response_model_exclude_none=False,
)
async def invitation_membership_retirement_audit_log(
    user_id: UUID,
    membership_id: UUID,
    current: AdminEntryUser,
    limit: int = Query(default=50, ge=1, le=100),
) -> InvitationMembershipRetirementAuditProjection:
    del current
    result = await operator_membership_repair_service.build_invitation_membership_retirement_audit_projection(
        user_id=str(user_id),
        membership_id=str(membership_id),
        limit=limit,
    )
    return InvitationMembershipRetirementAuditProjection.model_validate(result)


@router.get(
    "/account-deletion/requests/stuck",
    response_model=AccountDeletionOperatorStuckResponse,
)
async def account_deletion_stuck_requests(
    current: AdminEntryUser,
    min_age_seconds: int = 900,
    limit: int = 50,
):
    result = await account_deletion_service.list_stuck_account_deletion_requests(
        min_age_seconds=min_age_seconds,
        limit=limit,
    )
    return AccountDeletionOperatorStuckResponse.model_validate(result)


@router.get(
    "/account-deletion/requests/{request_id}/lifecycle",
    response_model=AccountDeletionLifecycleProjection,
)
async def account_deletion_lifecycle_by_request(
    request_id: UUID,
    current: AdminEntryUser,
):
    try:
        result = (
            await account_deletion_service.build_account_deletion_lifecycle_projection(
                request_id=request_id,
            )
        )
    except account_deletion_service.AccountDeletionLifecycleNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.code,
        ) from exc
    return AccountDeletionLifecycleProjection.model_validate(result)


@router.get(
    "/users/{user_id}/deletion/lifecycle",
    response_model=AccountDeletionLifecycleProjection,
)
async def account_deletion_lifecycle_by_user(
    user_id: UUID,
    current: AdminEntryUser,
):
    try:
        result = (
            await account_deletion_service.build_account_deletion_lifecycle_projection(
                user_id=user_id,
            )
        )
    except account_deletion_service.AccountDeletionLifecycleNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.code,
        ) from exc
    return AccountDeletionLifecycleProjection.model_validate(result)


@router.post(
    "/account-deletion/requests/{request_id}/retry-provider-auth-disable",
    response_model=AccountDeletionLifecycleProjection,
)
async def account_deletion_retry_provider_auth_disable(
    request_id: UUID,
    current: AdminEntryUser,
):
    try:
        result = await account_deletion_service.retry_provider_auth_disable(
            request_id=request_id,
            actor_user_id=str(current["id"]),
        )
    except account_deletion_service.AccountDeletionLifecycleNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc
    return AccountDeletionLifecycleProjection.model_validate(result)


@router.post(
    "/account-deletion/requests/{request_id}/retry-verification",
    response_model=AccountDeletionLifecycleProjection,
)
async def account_deletion_retry_verification(
    request_id: UUID,
    current: AdminEntryUser,
):
    try:
        result = await account_deletion_service.retry_account_deletion_verification(
            request_id=request_id,
            actor_user_id=str(current["id"]),
        )
    except account_deletion_service.AccountDeletionLifecycleNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc
    return AccountDeletionLifecycleProjection.model_validate(result)


@router.post(
    "/account-deletion/requests/{request_id}/mark-recovered",
    response_model=AccountDeletionLifecycleProjection,
)
async def account_deletion_mark_recovered(
    request_id: UUID,
    body: AccountDeletionOperatorMarkRecoveredRequest,
    current: AdminEntryUser,
):
    try:
        result = (
            await account_deletion_service.mark_account_deletion_operator_recovered(
                request_id=request_id,
                actor_user_id=str(current["id"]),
                recovery_note=body.recovery_note,
            )
        )
    except account_deletion_service.AccountDeletionLifecycleNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc
    return AccountDeletionLifecycleProjection.model_validate(result)


@router.post(
    "/users/{user_id}/deletion/dry-run",
    response_model=AccountDeletionDryRunResponse,
)
async def account_deletion_dry_run(user_id: UUID, current: AdminEntryUser):
    result = await account_deletion_service.build_account_deletion_dry_run(
        user_id=user_id,
        actor_user_id=str(current["id"]),
    )
    return AccountDeletionDryRunResponse.model_validate(result)


@router.post(
    "/users/{user_id}/deletion/execute",
    response_model=AccountDeletionExecuteResponse,
)
async def account_deletion_execute(
    request: Request,
    user_id: UUID,
    body: AccountDeletionExecuteRequest,
    token: Annotated[str, Depends(oauth2_scheme)],
):
    if not settings.account_deletion_executor_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="account_deletion_executor_disabled",
        )
    current_user = await get_current_user(request, token)
    current = await require_admin(current_user)
    if str(current["id"]) == str(user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="account_deletion_self_deletion_forbidden",
        )

    try:
        result = await account_deletion_service.execute_account_deletion(
            user_id=user_id,
            actor_user_id=str(current["id"]),
            dry_run_digest=body.dry_run_digest,
            request_reason=body.request_reason,
            provider_auth_missing_confirmed=body.provider_auth_missing_confirmed,
        )
    except account_deletion_service.AccountDeletionExecutionDisabled as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionVerificationFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc
    except account_deletion_service.AccountDeletionExecutionBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc

    return AccountDeletionExecuteResponse.model_validate(result)
