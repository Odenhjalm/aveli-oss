from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from ..permissions import AdminEntryUser
from ..services.canonical_observability_registry import (
    CanonicalAdminView,
    OperatorWorkloadRegistry,
    build_canonical_admin_view_async,
    build_operator_workload_registry,
    normalize_flow_id,
)

router = APIRouter(prefix="/admin/observatory", tags=["admin-observatory"])


@router.get(
    "/operators",
    response_model=OperatorWorkloadRegistry,
    response_model_exclude_none=False,
)
async def operator_workload_registry(
    current: AdminEntryUser,
) -> OperatorWorkloadRegistry:
    del current
    return build_operator_workload_registry()


@router.get(
    "/{flow_id}",
    response_model=CanonicalAdminView,
    response_model_exclude_none=False,
)
async def canonical_admin_view(
    flow_id: str,
    current: AdminEntryUser,
) -> CanonicalAdminView:
    del current
    try:
        normalized_flow_id = normalize_flow_id(flow_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return await build_canonical_admin_view_async(normalized_flow_id)
