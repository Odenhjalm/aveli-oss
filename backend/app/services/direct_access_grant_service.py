from __future__ import annotations

from typing import Any
from uuid import UUID

from ..repositories.direct_access_grants import (
    DIRECT_ACCESS_AMBIGUOUS_USER,
    DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED,
    DIRECT_ACCESS_DELETED_USER,
    DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT,
    DIRECT_ACCESS_EMPTY_GRANT,
    DIRECT_ACCESS_GRANT_FAILED,
    DIRECT_ACCESS_INACTIVE_USER,
    DIRECT_ACCESS_INVALID_COURSE,
    DIRECT_ACCESS_INVALID_COURSE_FAMILY,
    DIRECT_ACCESS_INVALID_REQUEST,
    DIRECT_ACCESS_INVALID_TARGET_SELECTOR,
    DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER,
    DIRECT_ACCESS_OWNERSHIP_VIOLATION,
    DIRECT_ACCESS_UNKNOWN_USER,
    DirectAccessGrantRepository,
    DirectAccessGrantRepositoryError,
)


class DirectAccessGrantServiceError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _normalize_uuid(value: Any) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise DirectAccessGrantServiceError(DIRECT_ACCESS_INVALID_REQUEST) from exc


def _normalize_uuid_list(values: list[Any]) -> list[str]:
    return sorted({_normalize_uuid(value) for value in values})


def _normalize_email(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    if "@" not in normalized or " " in normalized:
        raise DirectAccessGrantServiceError(DIRECT_ACCESS_INVALID_REQUEST)
    return normalized


def _normalize_required_text(value: str) -> str:
    normalized = " ".join(str(value or "").split()).strip()
    if not normalized:
        raise DirectAccessGrantServiceError(DIRECT_ACCESS_INVALID_REQUEST)
    return normalized


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = " ".join(str(value or "").split()).strip()
    return normalized or None


class DirectAccessGrantService:
    def __init__(
        self,
        repository: DirectAccessGrantRepository | None = None,
    ) -> None:
        self.repository = repository or DirectAccessGrantRepository()

    async def create_direct_access_grant(
        self,
        *,
        teacher_id: str,
        payload: Any,
    ) -> dict[str, Any]:
        normalized_teacher_id = _normalize_uuid(teacher_id)
        request_id = _normalize_uuid(payload.client_request_id)
        email = _normalize_email(payload.email)
        user_id = _normalize_uuid(payload.user_id) if payload.user_id is not None else None

        if (email is None and user_id is None) or (
            email is not None and user_id is not None
        ):
            raise DirectAccessGrantServiceError(
                DIRECT_ACCESS_INVALID_TARGET_SELECTOR
            )

        course_ids = _normalize_uuid_list(list(payload.course_ids or []))
        course_family_ids = _normalize_uuid_list(
            list(payload.course_family_ids or [])
        )
        duration_days = payload.membership_duration_days
        if duration_days is not None and (
            type(duration_days) is not int or duration_days < 1
        ):
            raise DirectAccessGrantServiceError(DIRECT_ACCESS_INVALID_REQUEST)

        reason = _normalize_required_text(payload.reason)
        note = _normalize_optional_text(payload.note)

        if duration_days is None and not course_ids and not course_family_ids:
            raise DirectAccessGrantServiceError(DIRECT_ACCESS_EMPTY_GRANT)

        try:
            return await self.repository.create_direct_access_grant_atomic(
                teacher_id=normalized_teacher_id,
                request_id=request_id,
                email=email,
                user_id=user_id,
                course_ids=course_ids,
                course_family_ids=course_family_ids,
                membership_duration_days=duration_days,
                reason=reason,
                note=note,
            )
        except DirectAccessGrantRepositoryError as exc:
            raise DirectAccessGrantServiceError(exc.code) from exc


direct_access_grant_service = DirectAccessGrantService()

__all__ = [
    "DIRECT_ACCESS_AMBIGUOUS_USER",
    "DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED",
    "DIRECT_ACCESS_DELETED_USER",
    "DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT",
    "DIRECT_ACCESS_EMPTY_GRANT",
    "DIRECT_ACCESS_GRANT_FAILED",
    "DIRECT_ACCESS_INACTIVE_USER",
    "DIRECT_ACCESS_INVALID_COURSE",
    "DIRECT_ACCESS_INVALID_COURSE_FAMILY",
    "DIRECT_ACCESS_INVALID_REQUEST",
    "DIRECT_ACCESS_INVALID_TARGET_SELECTOR",
    "DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER",
    "DIRECT_ACCESS_OWNERSHIP_VIOLATION",
    "DIRECT_ACCESS_UNKNOWN_USER",
    "DirectAccessGrantService",
    "DirectAccessGrantServiceError",
    "direct_access_grant_service",
]
