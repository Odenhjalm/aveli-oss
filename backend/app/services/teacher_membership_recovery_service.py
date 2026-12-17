from __future__ import annotations

from typing import Any

from ..repositories import teacher_membership_recovery as recovery_repo
from ..schemas.teacher_membership_recovery import (
    TeacherMembershipRecoveryRequest,
    TeacherMembershipRecoveryResult,
)


async def recover_expired_teacher_membership(
    request: TeacherMembershipRecoveryRequest,
    *,
    conn: Any | None = None,
) -> TeacherMembershipRecoveryResult:
    """Apply a trusted, already verified recovery to the existing identity.

    There is intentionally no provider-verification fallback: an absent, stale
    or mismatched evidence record fails closed in the canonical writer. No API
    route exposes the operator-only evidence registration function.
    """
    result = await recovery_repo.recover_expired_teacher_membership(request, conn=conn)
    return TeacherMembershipRecoveryResult.model_validate(result)
