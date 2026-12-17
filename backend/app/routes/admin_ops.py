from __future__ import annotations

from collections.abc import Mapping
import os
from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from .. import schemas
from ..config import settings
from ..permissions import AdminEntryUser, AdminOpsEntryUser
from ..services import e2e_trace_operator_service, e2e_trace_service

router = APIRouter(prefix="/admin/ops", tags=["admin-ops"])

_PRODUCTION_ENV_VALUES = {"prod", "production", "live"}


def _ops_authority(current: Mapping[str, object]) -> Mapping[str, object]:
    authority = current.get("_admin_ops_authority")
    if isinstance(authority, Mapping):
        return authority
    return {"kind": "admin"}


def _app_env_lower() -> str:
    return (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    ).strip().lower()


def _require_local_sandbox_acceptance_runtime(environment: str | None = None) -> None:
    if (
        settings.cloud_runtime
        or settings.mcp_production_mode
        or _app_env_lower() in _PRODUCTION_ENV_VALUES
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="local_sandbox_acceptance_only",
        )
    if environment is not None and environment != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="local_sandbox_trace_environment_required",
        )


async def _local_sandbox_trace_actor_user_id(trace_id: UUID) -> str:
    try:
        trace = await e2e_trace_service.read_trace_status(trace_id)
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    _require_local_sandbox_acceptance_runtime(str(trace.get("environment") or ""))
    actor_user_id = str(trace.get("requested_by_user_id") or "").strip()
    if not actor_user_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="trace_cleanup_owner_missing",
        )
    return actor_user_id


async def _cleanup_local_sandbox_operator(
    operator_result: Mapping[str, object] | None,
    *,
    actor_user_id: str | None,
    reason: str,
) -> None:
    if not operator_result:
        return
    authority = operator_result.get("authority")
    if not isinstance(authority, Mapping):
        return
    authority_id = str(authority.get("id") or "").strip()
    if not authority_id:
        return
    cleanup_actor = actor_user_id or str(authority.get("user_id") or "").strip()
    if not cleanup_actor:
        return
    revoked = await e2e_trace_operator_service.revoke_operator_authority(
        authority_id=authority_id,
        actor_user_id=cleanup_actor,
        reason=reason,
    )
    if revoked is not None:
        await e2e_trace_operator_service.cleanup_synthetic_operator_app_entry(
            revoked,
            reason=reason,
        )


async def _require_operator_trace_scope(
    trace_id: UUID,
    current: Mapping[str, object],
) -> None:
    authority = _ops_authority(current)
    if authority.get("kind") == "admin":
        return
    authority_id = str(authority.get("authority_id") or "").strip()
    has_trace_scope = bool(authority_id) and (
        await e2e_trace_operator_service.operator_authority_can_access_trace(
            authority_id=authority_id,
            trace_run_id=trace_id,
        )
    )
    if not has_trace_scope:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="trace_operator_scope_required",
        )


@router.post(
    "/e2e-trace-operators",
    response_model=schemas.E2ETraceOperatorCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_e2e_trace_operator(
    payload: schemas.E2ETraceOperatorCreateRequest,
    current: AdminEntryUser,
):
    try:
        result = await e2e_trace_operator_service.create_temporary_trace_operator(
            trace_owner=payload.trace_owner,
            environment=payload.environment,
            granted_by_user_id=str(current["id"]),
            synthetic_email=payload.synthetic_email,
            expires_at=payload.expires_at,
        )
    except e2e_trace_operator_service.TraceOperatorAuthorityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="trace_operator_authority_not_created",
        ) from exc
    return schemas.E2ETraceOperatorCreateResponse.model_validate(result)


@router.post(
    "/local-sandbox/e2e-traces",
    response_model=schemas.E2ETraceCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_local_sandbox_e2e_trace(payload: schemas.E2ETraceCreateRequest):
    _require_local_sandbox_acceptance_runtime(payload.environment)
    operator_result: Mapping[str, object] | None = None
    operator_user_id: str | None = None
    try:
        operator_result = await e2e_trace_operator_service.create_temporary_trace_operator(
            trace_owner=payload.trace_owner,
            environment=payload.environment,
            granted_by_user_id=None,
            allow_self_granted_authority=True,
        )
        authority = operator_result["authority"]
        if not isinstance(authority, Mapping):
            raise e2e_trace_operator_service.TraceOperatorAuthorityError(
                "local sandbox trace operator authority missing"
            )
        operator_user_id = str(authority.get("user_id") or "").strip()
        operator_authority_id = str(authority.get("id") or "").strip()
        if not operator_user_id or not operator_authority_id:
            raise e2e_trace_operator_service.TraceOperatorAuthorityError(
                "local sandbox trace operator authority incomplete"
            )
        result = await e2e_trace_service.create_trace_context(
            payload,
            actor_user_id=operator_user_id,
            operator_authority_id=operator_authority_id,
        )
    except e2e_trace_service.TraceConflictError as exc:
        await _cleanup_local_sandbox_operator(
            operator_result,
            actor_user_id=operator_user_id,
            reason="local_sandbox_trace_conflict",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="trace_key_already_exists",
        ) from exc
    except e2e_trace_operator_service.TraceOperatorAuthorityError as exc:
        await _cleanup_local_sandbox_operator(
            operator_result,
            actor_user_id=operator_user_id,
            reason="local_sandbox_trace_operator_failed",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="local_sandbox_trace_operator_not_created",
        ) from exc
    except Exception:
        await _cleanup_local_sandbox_operator(
            operator_result,
            actor_user_id=operator_user_id,
            reason="local_sandbox_trace_create_failed",
        )
        raise
    return schemas.E2ETraceCreateResponse.model_validate(result)


@router.post(
    "/e2e-trace-operators/{authority_id}/revoke",
    response_model=schemas.E2ETraceOperatorRevokeResponse,
)
async def revoke_e2e_trace_operator(authority_id: UUID, current: AdminEntryUser):
    authority = await e2e_trace_operator_service.revoke_operator_authority(
        authority_id=authority_id,
        actor_user_id=str(current["id"]),
        reason="admin_ops_revoke",
    )
    if authority is None:
        raise HTTPException(status_code=404, detail="trace_operator_not_found")
    app_entry_cleanup = (
        await e2e_trace_operator_service.cleanup_synthetic_operator_app_entry(
            authority,
            reason="admin_ops_revoke",
        )
    )
    return schemas.E2ETraceOperatorRevokeResponse.model_validate(
        {
            "authority": authority,
            "app_entry_cleanup": app_entry_cleanup,
        }
    )


@router.post(
    "/local-sandbox/e2e-traces/{trace_id}/cleanup",
    response_model=schemas.E2ETraceRunResponse,
)
async def cleanup_local_sandbox_e2e_trace(trace_id: UUID):
    _require_local_sandbox_acceptance_runtime()
    actor_user_id = await _local_sandbox_trace_actor_user_id(trace_id)
    try:
        result = await e2e_trace_service.cleanup_trace_context(
            trace_id,
            actor_user_id=actor_user_id,
        )
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    return schemas.E2ETraceRunResponse.model_validate(result)


@router.post(
    "/local-sandbox/e2e-traces/{trace_id}/verify-cleanup",
    response_model=schemas.E2ETraceRunResponse,
)
async def verify_local_sandbox_e2e_trace_cleanup(trace_id: UUID):
    _require_local_sandbox_acceptance_runtime()
    await _local_sandbox_trace_actor_user_id(trace_id)
    try:
        result = await e2e_trace_service.verify_cleanup(trace_id)
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    return schemas.E2ETraceRunResponse.model_validate(result)


@router.post(
    "/e2e-traces",
    response_model=schemas.E2ETraceCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_e2e_trace(
    payload: schemas.E2ETraceCreateRequest,
    current: AdminOpsEntryUser,
):
    try:
        authority = _ops_authority(current)
        operator_authority_id = (
            str(authority.get("authority_id") or "")
            if authority.get("kind") == "e2e_trace_operator"
            else None
        )
        result = await e2e_trace_service.create_trace_context(
            payload,
            actor_user_id=str(current["id"]),
            operator_authority_id=operator_authority_id,
        )
    except e2e_trace_service.TraceConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="trace_key_already_exists",
        ) from exc
    except e2e_trace_operator_service.TraceOperatorAuthorityInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="trace_operator_scope_required",
        ) from exc
    return schemas.E2ETraceCreateResponse.model_validate(result)


@router.get(
    "/e2e-traces/{trace_id}",
    response_model=schemas.E2ETraceRunResponse,
)
async def get_e2e_trace(trace_id: UUID, current: AdminOpsEntryUser):
    await _require_operator_trace_scope(trace_id, current)
    try:
        result = await e2e_trace_service.read_trace_status(trace_id)
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    return schemas.E2ETraceRunResponse.model_validate(result)


@router.post(
    "/e2e-traces/{trace_id}/cleanup",
    response_model=schemas.E2ETraceRunResponse,
)
async def cleanup_e2e_trace(trace_id: UUID, current: AdminOpsEntryUser):
    await _require_operator_trace_scope(trace_id, current)
    try:
        result = await e2e_trace_service.cleanup_trace_context(
            trace_id,
            actor_user_id=str(current["id"]),
        )
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    return schemas.E2ETraceRunResponse.model_validate(result)


@router.post(
    "/e2e-traces/{trace_id}/verify-cleanup",
    response_model=schemas.E2ETraceRunResponse,
)
async def verify_e2e_trace_cleanup(trace_id: UUID, current: AdminOpsEntryUser):
    await _require_operator_trace_scope(trace_id, current)
    try:
        result = await e2e_trace_service.verify_cleanup(trace_id)
    except e2e_trace_service.TraceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="trace_not_found") from exc
    return schemas.E2ETraceRunResponse.model_validate(result)
