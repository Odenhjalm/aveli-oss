import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from . import models
from .auth import AppEntryUser
from .services import (
    teacher_course_family_operational_index_observability,
    teacher_operations_observability,
)


logger = logging.getLogger(__name__)


async def require_teacher(request: Request, current: AppEntryUser):
    observe_teacher_operations = (
        teacher_operations_observability.is_teacher_operations_request(request)
    )
    observe_operational_index = (
        teacher_course_family_operational_index_observability
        .is_operational_index_request(request)
    )
    started_at = None
    operational_index_started_at = None
    if observe_teacher_operations:
        started_at = teacher_operations_observability.start_boundary(
            "teacher_resolution_started",
            "teacher_resolution",
            request=request,
        )
    if observe_operational_index:
        operational_index_started_at = (
            teacher_course_family_operational_index_observability.start_boundary(
                "teacher_authorization_started",
                "teacher_authorization",
                request=request,
            )
        )
    try:
        allowed = await models.is_teacher_user(current["id"])
        if not allowed:
            if observe_operational_index:
                logger.warning("Permission denied: teacher_required")
            else:
                logger.warning(
                    "Permission denied: teacher_required user_id=%s",
                    current.get("id"),
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="forbidden",
            )
    except Exception as exc:
        if observe_teacher_operations:
            teacher_operations_observability.complete_boundary(
                "teacher_resolution_completed",
                "teacher_resolution",
                "failed",
                started_at=started_at,
                failure_class=teacher_operations_observability.failure_class(exc),
                request=request,
            )
        if observe_operational_index:
            failure_class = (
                "teacher_authorization_denied"
                if isinstance(exc, HTTPException) and exc.status_code == 403
                else teacher_course_family_operational_index_observability.safe_exception_class(
                    exc
                )
            )
            teacher_course_family_operational_index_observability.complete_boundary(
                "teacher_authorization_completed",
                "teacher_authorization",
                "failed",
                started_at=operational_index_started_at,
                failure_class=failure_class,
                request=request,
            )
        raise
    if observe_teacher_operations:
        teacher_operations_observability.complete_boundary(
            "teacher_resolution_completed",
            "teacher_resolution",
            "completed",
            started_at=started_at,
            request=request,
        )
    if observe_operational_index:
        teacher_course_family_operational_index_observability.complete_boundary(
            "teacher_authorization_completed",
            "teacher_authorization",
            "completed",
            started_at=operational_index_started_at,
            request=request,
        )
    return current


async def require_admin(current: AppEntryUser):
    allowed = await models.user_has_admin_role(current["id"])
    if not allowed:
        logger.warning(
            "Permission denied: admin_required user_id=%s",
            current.get("id"),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin_required",
        )
    return current


async def require_admin_ops(current: AppEntryUser):
    if await models.user_has_admin_role(current["id"]):
        return {
            **current,
            "_admin_ops_authority": {"kind": "admin"},
        }

    from .services import e2e_trace_operator_service

    authority = await e2e_trace_operator_service.get_active_trace_operator_authority(
        current["id"],
    )
    if authority is None:
        logger.warning(
            "Permission denied: admin_ops_required user_id=%s",
            current.get("id"),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin_ops_required",
        )
    return {
        **current,
        "_admin_ops_authority": {
            "kind": "e2e_trace_operator",
            "authority_id": str(authority["id"]),
        },
    }


TeacherEntryUser = Annotated[dict, Depends(require_teacher)]
AdminEntryUser = Annotated[dict, Depends(require_admin)]
AdminOpsEntryUser = Annotated[dict, Depends(require_admin_ops)]

TeacherUser = TeacherEntryUser
AdminUser = AdminEntryUser
