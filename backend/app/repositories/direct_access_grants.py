from __future__ import annotations

from datetime import datetime
import hashlib
from typing import Any
from uuid import uuid4

from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from . import course_achievements

DIRECT_ACCESS_INVALID_REQUEST = "invalid_request"
DIRECT_ACCESS_INVALID_TARGET_SELECTOR = "invalid_target_selector"
DIRECT_ACCESS_UNKNOWN_USER = "unknown_user"
DIRECT_ACCESS_AMBIGUOUS_USER = "ambiguous_user"
DIRECT_ACCESS_DELETED_USER = "deleted_user"
DIRECT_ACCESS_INACTIVE_USER = "inactive_user"
DIRECT_ACCESS_EMPTY_GRANT = "empty_grant"
DIRECT_ACCESS_INVALID_COURSE = "invalid_course"
DIRECT_ACCESS_INVALID_COURSE_FAMILY = "invalid_course_family"
DIRECT_ACCESS_OWNERSHIP_VIOLATION = "ownership_violation"
DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED = "course_not_purchase_classified"
DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER = "membership_blocked_provider"
DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT = "duplicate_request_conflict"
DIRECT_ACCESS_GRANT_FAILED = "grant_failed"

_PROVIDER_FIELDS = (
    "provider",
    "provider_customer_id",
    "provider_subscription_id",
)


class DirectAccessGrantRepositoryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _advisory_lock_key(request_id: str) -> int:
    digest = hashlib.sha256(request_id.encode("utf-8")).digest()
    unsigned = int.from_bytes(digest[:8], byteorder="big", signed=False)
    if unsigned >= 2**63:
        return unsigned - 2**64
    return unsigned


def _uuid_text(value: Any) -> str:
    return str(value or "").strip()


def _text_array(value: Any) -> list[str]:
    if value is None:
        return []
    return [_uuid_text(item) for item in value]


def _normalize_email(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    return normalized or None


def _iso_datetime(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _membership_is_active(row: dict[str, Any] | None, *, at: datetime) -> bool:
    if row is None:
        return False
    status = str(row.get("status") or "").strip().lower()
    expires_at = row.get("expires_at")
    if status == "active" and expires_at is None:
        return True
    return bool(status in {"active", "canceled"} and expires_at is not None and expires_at > at)


def _membership_is_provider_backed(row: dict[str, Any] | None) -> bool:
    if row is None:
        return False
    return any(str(row.get(field) or "").strip() for field in _PROVIDER_FIELDS)


def _dedupe_preserving_order(values: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped


class DirectAccessGrantRepository:
    async def create_direct_access_grant_atomic(
        self,
        *,
        teacher_id: str,
        request_id: str,
        email: str | None,
        user_id: str | None,
        course_ids: list[str],
        course_family_ids: list[str],
        membership_duration_days: int | None,
        reason: str,
        note: str | None,
    ) -> dict[str, Any]:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                await course_achievements.lock_protocol(conn=conn)
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    await cur.execute(
                        "select pg_advisory_xact_lock(%s)",
                        (_advisory_lock_key(request_id),),
                    )

                    existing_audit = await self._read_audit(cur, request_id=request_id)
                    if existing_audit is not None:
                        self._assert_audit_matches_intent(
                            existing_audit,
                            teacher_id=teacher_id,
                            email=email,
                            user_id=user_id,
                            course_ids=course_ids,
                            course_family_ids=course_family_ids,
                            membership_duration_days=membership_duration_days,
                            reason=reason,
                            note=note,
                        )
                        await conn.commit()
                        return self._response_from_audit(existing_audit)

                    target = await self._resolve_target(
                        cur,
                        email=email,
                        user_id=user_id,
                    )
                    discovered_course_ids = await self._expand_and_validate_courses(
                        cur, teacher_id=teacher_id, course_ids=course_ids,
                        course_family_ids=course_family_ids, lock=False,
                    )
                    prepared = await course_achievements.prepare_mutation(
                        conn=conn, subject_ids=[teacher_id, target["user_id"]],
                        course_ids=discovered_course_ids,
                        family_ids=course_family_ids,
                    )
                    # Active CRED preparation already holds UPDATE for this
                    # complete identity set. Passive grants retain their
                    # established NO KEY UPDATE reservation.
                    await cur.execute(
                        """
                        select user_id
                          from app.auth_subjects
                         where user_id = any(%s::uuid[])
                         order by user_id
                         for no key update
                        """,
                        ([teacher_id, target["user_id"]],),
                    )
                    await cur.fetchall()
                    locked_target = await self._resolve_target(
                        cur,
                        email=email,
                        user_id=user_id,
                    )
                    if locked_target["user_id"] != target["user_id"]:
                        # The selector changed while identities were being locked.
                        # Do not acquire another identity outside the sorted set.
                        raise DirectAccessGrantRepositoryError(
                            DIRECT_ACCESS_INVALID_TARGET_SELECTOR
                        )
                    target = locked_target

                    final_course_ids = await self._expand_and_validate_courses(
                        cur,
                        teacher_id=teacher_id,
                        course_ids=course_ids,
                        course_family_ids=course_family_ids,
                        lock=prepared is None,
                    )
                    if prepared is not None and set(final_course_ids) != set(discovered_course_ids):
                        # Never acquire an extra course after the prepared family
                        # set. The whole command must be retried on new discovery.
                        raise psycopg_errors.SerializationFailure(
                            "direct grant course scope changed; retry transaction"
                        )
                    if membership_duration_days is None and not final_course_ids:
                        raise DirectAccessGrantRepositoryError(
                            DIRECT_ACCESS_EMPTY_GRANT
                        )

                    await cur.execute("select clock_timestamp() as granted_at")
                    stamp = await cur.fetchone()
                    if stamp is None:
                        raise DirectAccessGrantRepositoryError(
                            DIRECT_ACCESS_GRANT_FAILED
                        )
                    granted_at = stamp["granted_at"]

                    membership_result = await self._create_membership(
                        cur,
                        teacher_id=teacher_id,
                        target_user_id=target["user_id"],
                        duration_days=membership_duration_days,
                        granted_at=granted_at,
                    )
                    course_result = await self._create_course_enrollments(
                        cur,
                        teacher_id=teacher_id,
                        target_user_id=target["user_id"],
                        course_ids=final_course_ids,
                        granted_at=granted_at,
                    )
                    audit_event_id = await self._insert_success_audit(
                        cur,
                        request_id=request_id,
                        teacher_id=teacher_id,
                        target_user_id=target["user_id"],
                        requested_email=email,
                        requested_course_ids=course_ids,
                        requested_course_family_ids=course_family_ids,
                        expanded_course_ids=final_course_ids,
                        membership_duration_days=membership_duration_days,
                        reason=reason,
                        note=note,
                        membership_result=membership_result,
                        course_result=course_result,
                    )

                await conn.commit()
                return {
                    "status": "succeeded",
                    "request_id": request_id,
                    "audit_event_id": audit_event_id,
                    "target_user_id": target["user_id"],
                    "target_email": email,
                    "membership_result": membership_result,
                    "requested_courses": course_ids,
                    "requested_families": course_family_ids,
                    "expanded_courses": final_course_ids,
                    "created_enrollments": course_result["created_enrollments"],
                    "existing_enrollments": course_result["existing_enrollments"],
                }
            except DirectAccessGrantRepositoryError:
                await conn.rollback()
                raise
            except psycopg_errors.UniqueViolation as exc:
                await conn.rollback()
                raise DirectAccessGrantRepositoryError(
                    DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
                ) from exc
            except Exception as exc:
                await conn.rollback()
                raise DirectAccessGrantRepositoryError(
                    self._map_database_error(exc)
                ) from exc

    async def _read_audit(self, cur: Any, *, request_id: str) -> dict[str, Any] | None:
        await cur.execute(
            """
            select
              ae.event_id::text as event_id,
              ae.request_id::text as request_id,
              ae.actor_teacher_user_id::text as actor_teacher_user_id,
              ae.target_user_id::text as target_user_id,
              ae.requested_email,
              array(
                select item::text
                  from unnest(ae.requested_course_ids) as item
              ) as requested_course_ids,
              array(
                select item::text
                  from unnest(ae.requested_course_family_ids) as item
              ) as requested_course_family_ids,
              array(
                select item::text
                  from unnest(ae.expanded_course_ids) as item
              ) as expanded_course_ids,
              ae.membership_duration_days,
              ae.reason,
              ae.note,
              ae.membership_result,
              ae.course_result
            from app.direct_access_grant_audit_events as ae
            where ae.request_id = %s::uuid
            """,
            (request_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row is not None else None

    def _assert_audit_matches_intent(
        self,
        row: dict[str, Any],
        *,
        teacher_id: str,
        email: str | None,
        user_id: str | None,
        course_ids: list[str],
        course_family_ids: list[str],
        membership_duration_days: int | None,
        reason: str,
        note: str | None,
    ) -> None:
        if _uuid_text(row.get("actor_teacher_user_id")) != teacher_id:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        stored_requested_email = _normalize_email(row.get("requested_email"))
        if email is not None and stored_requested_email != email:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if email is None and stored_requested_email is not None:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if user_id is not None and _uuid_text(row.get("target_user_id")) != user_id:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if _text_array(row.get("requested_course_ids")) != course_ids:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if _text_array(row.get("requested_course_family_ids")) != course_family_ids:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if row.get("membership_duration_days") != membership_duration_days:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if str(row.get("reason") or "") != reason:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )
        if (row.get("note") or None) != note:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
            )

    def _response_from_audit(self, row: dict[str, Any]) -> dict[str, Any]:
        course_result = dict(row.get("course_result") or {})
        return {
            "status": "idempotent_replay",
            "request_id": _uuid_text(row.get("request_id")),
            "audit_event_id": _uuid_text(row.get("event_id")),
            "target_user_id": _uuid_text(row.get("target_user_id")),
            "target_email": row.get("requested_email"),
            "membership_result": dict(row.get("membership_result") or {}),
            "requested_courses": _text_array(row.get("requested_course_ids")),
            "requested_families": _text_array(row.get("requested_course_family_ids")),
            "expanded_courses": _text_array(row.get("expanded_course_ids")),
            "created_enrollments": list(
                course_result.get("created_enrollments") or []
            ),
            "existing_enrollments": list(
                course_result.get("existing_enrollments") or []
            ),
        }

    async def _resolve_target(
        self,
        cur: Any,
        *,
        email: str | None,
        user_id: str | None,
    ) -> dict[str, Any]:
        if email is not None:
            await cur.execute(
                """
                select user_id::text as user_id,
                       email,
                       deletion_state::text as deletion_state
                  from app.auth_subjects
                 where lower(email) = lower(%s)
                 order by user_id
                """,
                (email,),
            )
            rows = [dict(row) for row in await cur.fetchall()]
            if not rows:
                raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_UNKNOWN_USER)
            if len(rows) > 1:
                raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_AMBIGUOUS_USER)
            row = rows[0]
        elif user_id is not None:
            await cur.execute(
                """
                select user_id::text as user_id,
                       email,
                       deletion_state::text as deletion_state
                  from app.auth_subjects
                 where user_id = %s::uuid
                """,
                (user_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_UNKNOWN_USER)
            row = dict(row)
        else:
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_INVALID_TARGET_SELECTOR
            )

        deletion_state = str(row.get("deletion_state") or "active").strip().lower()
        if deletion_state in {"tombstoned", "anonymized"}:
            raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_DELETED_USER)
        if deletion_state != "active":
            raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_INACTIVE_USER)
        return {
            "user_id": _uuid_text(row.get("user_id")),
            "email": _normalize_email(row.get("email")),
        }

    async def _expand_and_validate_courses(
        self,
        cur: Any,
        *,
        teacher_id: str,
        course_ids: list[str],
        course_family_ids: list[str],
        lock: bool = True,
    ) -> list[str]:
        expanded_course_ids: list[str] = []
        if course_family_ids:
            await cur.execute(
                """
                select id::text as family_id,
                       teacher_id::text as teacher_id
                  from app.course_families
                 where id = any(%s::uuid[])
                """ + (" for share" if lock else ""),
                (course_family_ids,),
            )
            family_rows = [dict(row) for row in await cur.fetchall()]
            families_by_id = {
                _uuid_text(row.get("family_id")): row for row in family_rows
            }
            if set(families_by_id) != set(course_family_ids):
                raise DirectAccessGrantRepositoryError(
                    DIRECT_ACCESS_INVALID_COURSE_FAMILY
                )
            for family_id in course_family_ids:
                row = families_by_id[family_id]
                if _uuid_text(row.get("teacher_id")) != teacher_id:
                    raise DirectAccessGrantRepositoryError(
                        DIRECT_ACCESS_OWNERSHIP_VIOLATION
                    )

            await cur.execute(
                """
                select id::text as course_id
                  from app.courses
                 where course_group_id = any(%s::uuid[])
                 order by course_group_id, group_position, id
                """ + (" for share" if lock else ""),
                (course_family_ids,),
            )
            expanded_course_ids = [
                _uuid_text(row["course_id"]) for row in await cur.fetchall()
            ]

        final_course_ids = _dedupe_preserving_order([*course_ids, *expanded_course_ids])
        if not final_course_ids:
            return []

        await cur.execute(
            """
            select id::text as course_id,
                   teacher_id::text as teacher_id,
                   required_enrollment_source::text as required_enrollment_source
              from app.courses
             where id = any(%s::uuid[])
            """ + (" for share" if lock else ""),
            (final_course_ids,),
        )
        course_rows = [dict(row) for row in await cur.fetchall()]
        courses_by_id = {_uuid_text(row.get("course_id")): row for row in course_rows}
        if set(courses_by_id) != set(final_course_ids):
            raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_INVALID_COURSE)

        for course_id in final_course_ids:
            row = courses_by_id[course_id]
            if _uuid_text(row.get("teacher_id")) != teacher_id:
                raise DirectAccessGrantRepositoryError(
                    DIRECT_ACCESS_OWNERSHIP_VIOLATION
                )
            if str(row.get("required_enrollment_source") or "") != "purchase":
                raise DirectAccessGrantRepositoryError(
                    DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED
                )
        return final_course_ids

    async def _create_membership(
        self,
        cur: Any,
        *,
        teacher_id: str,
        target_user_id: str,
        duration_days: int | None,
        granted_at: datetime,
    ) -> dict[str, Any]:
        if duration_days is None:
            return {
                "status": "not_requested",
                "membership_id": None,
                "source": None,
                "expires_at": None,
            }

        await cur.execute(
            """
            select membership_id::text as membership_id,
                   status::text as status,
                   source::text as source,
                   expires_at,
                   provider,
                   provider_customer_id,
                   provider_subscription_id
              from app.memberships
             where user_id = %s::uuid
             for update
            """,
            (target_user_id,),
        )
        existing = await cur.fetchone()
        existing_row = dict(existing) if existing is not None else None

        if _membership_is_active(existing_row, at=granted_at):
            expected_status = "noop_active"
        elif existing_row is not None and _membership_is_provider_backed(existing_row):
            raise DirectAccessGrantRepositoryError(
                DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER
            )
        elif existing_row is not None:
            expected_status = "reactivated"
        else:
            expected_status = "created"

        await cur.execute(
            """
            select membership.membership_id::text as membership_id,
                   membership.source::text as source,
                   membership.expires_at
              from app.canonical_create_teacher_grant_membership(
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s,
                %s::timestamptz
              ) as membership
            """,
            (
                str(uuid4()),
                teacher_id,
                target_user_id,
                duration_days,
                granted_at,
            ),
        )
        membership = await cur.fetchone()
        if membership is None:
            raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_GRANT_FAILED)
        return {
            "status": expected_status,
            "membership_id": _uuid_text(membership.get("membership_id")),
            "source": str(membership.get("source") or ""),
            "expires_at": _iso_datetime(membership.get("expires_at")),
        }

    async def _create_course_enrollments(
        self,
        cur: Any,
        *,
        teacher_id: str,
        target_user_id: str,
        course_ids: list[str],
        granted_at: datetime,
    ) -> dict[str, list[dict[str, str]]]:
        created: list[dict[str, str]] = []
        existing: list[dict[str, str]] = []

        for course_id in course_ids:
            await cur.execute(
                """
                select id::text as enrollment_id,
                       source::text as source
                  from app.course_enrollments
                 where user_id = %s::uuid
                   and course_id = %s::uuid
                 for update
                """,
                (target_user_id, course_id),
            )
            preexisting = await cur.fetchone()

            await cur.execute(
                """
                select enrollment.id::text as enrollment_id,
                       enrollment.course_id::text as course_id,
                       enrollment.source::text as source
                  from app.canonical_create_teacher_grant_course_enrollment(
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    %s::timestamptz
                  ) as enrollment
                """,
                (
                    str(uuid4()),
                    teacher_id,
                    target_user_id,
                    course_id,
                    granted_at,
                ),
            )
            enrollment = await cur.fetchone()
            if enrollment is None:
                raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_GRANT_FAILED)
            enrollment_row = dict(enrollment)
            if preexisting is None:
                created.append(
                    {
                        "course_id": course_id,
                        "enrollment_id": _uuid_text(
                            enrollment_row.get("enrollment_id")
                        ),
                    }
                )
            else:
                existing.append(
                    {
                        "course_id": course_id,
                        "enrollment_id": _uuid_text(
                            enrollment_row.get("enrollment_id")
                        ),
                        "source": str(enrollment_row.get("source") or ""),
                    }
                )

        return {
            "created_enrollments": created,
            "existing_enrollments": existing,
        }

    async def _insert_success_audit(
        self,
        cur: Any,
        *,
        request_id: str,
        teacher_id: str,
        target_user_id: str,
        requested_email: str | None,
        requested_course_ids: list[str],
        requested_course_family_ids: list[str],
        expanded_course_ids: list[str],
        membership_duration_days: int | None,
        reason: str,
        note: str | None,
        membership_result: dict[str, Any],
        course_result: dict[str, list[dict[str, str]]],
    ) -> str:
        await cur.execute(
            """
            insert into app.direct_access_grant_audit_events (
              request_id,
              actor_teacher_user_id,
              target_user_id,
              requested_email,
              requested_course_ids,
              requested_course_family_ids,
              expanded_course_ids,
              membership_duration_days,
              reason,
              note,
              membership_result,
              course_result,
              outcome
            )
            values (
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s,
              %s::uuid[],
              %s::uuid[],
              %s::uuid[],
              %s,
              %s,
              %s,
              %s::jsonb,
              %s::jsonb,
              'succeeded'
            )
            returning event_id::text as event_id
            """,
            (
                request_id,
                teacher_id,
                target_user_id,
                requested_email,
                requested_course_ids,
                requested_course_family_ids,
                expanded_course_ids,
                membership_duration_days,
                reason,
                note,
                Jsonb(membership_result),
                Jsonb(course_result),
            ),
        )
        row = await cur.fetchone()
        if row is None:
            raise DirectAccessGrantRepositoryError(DIRECT_ACCESS_GRANT_FAILED)
        return _uuid_text(row.get("event_id"))

    def _map_database_error(self, exc: BaseException) -> str:
        message = str(exc).lower()
        if "expired provider-backed membership" in message:
            return DIRECT_ACCESS_MEMBERSHIP_BLOCKED_PROVIDER
        if "teacher grant membership creation requires existing target user" in message:
            return DIRECT_ACCESS_UNKNOWN_USER
        if "teacher grant course enrollment creation requires existing target user" in message:
            return DIRECT_ACCESS_UNKNOWN_USER
        if "course" in message and "does not exist" in message:
            return DIRECT_ACCESS_INVALID_COURSE
        if "teacher-owned course" in message:
            return DIRECT_ACCESS_OWNERSHIP_VIOLATION
        if "purchase-classified courses" in message:
            return DIRECT_ACCESS_COURSE_NOT_PURCHASE_CLASSIFIED
        if "teacher actor" in message:
            return DIRECT_ACCESS_OWNERSHIP_VIOLATION
        return DIRECT_ACCESS_GRANT_FAILED
