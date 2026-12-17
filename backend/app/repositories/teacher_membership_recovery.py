from __future__ import annotations

from typing import Any

from psycopg import errors

from ..db import pool
from ..schemas.teacher_membership_recovery import TeacherMembershipRecoveryRequest


class TeacherMembershipRecoveryError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_REFUSAL_CODES = frozenset({
    "teacher_membership_recovery_invalid_request",
    "teacher_membership_recovery_request_conflict",
    "teacher_membership_recovery_provider_unverified",
    "teacher_membership_recovery_invalid_actor",
    "teacher_membership_recovery_membership_changed",
    "teacher_membership_recovery_evidence_stale",
    "teacher_membership_recovery_evidence_used",
    "teacher_membership_recovery_checkout_changed",
})


async def recover_expired_teacher_membership(
    request: TeacherMembershipRecoveryRequest,
    *,
    conn: Any | None = None,
) -> dict[str, Any]:
    async def execute(active_conn: Any) -> dict[str, Any]:
        try:
            async with active_conn.cursor() as cur:
                await cur.execute(
                    """select app.canonical_recover_teacher_grant_membership(
                      %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s
                    )""",
                    (request.request_id, request.teacher_id, request.user_id,
                     request.evidence_id, request.reason),
                )
                row = await cur.fetchone()
        except errors.RaiseException as exc:
            message = str(exc.diag.message_primary or "")
            code = message if message in _REFUSAL_CODES else "teacher_membership_recovery_failed"
            raise TeacherMembershipRecoveryError(code) from exc
        if not row or not isinstance(row[0], dict):
            raise TeacherMembershipRecoveryError("teacher_membership_recovery_failed")
        return row[0]

    if conn is not None:
        return await execute(conn)
    async with pool.connection() as active_conn:
        async with active_conn.transaction():
            return await execute(active_conn)
