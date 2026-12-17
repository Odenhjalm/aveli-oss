from __future__ import annotations

import json
import re
from typing import Any
from uuid import uuid4

from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row

from ..db import pool
from . import course_achievements

INVITATION_INVALID_INPUT = "INVITATION_INVALID_INPUT"
INVITATION_NOT_FOUND = "INVITATION_NOT_FOUND"
INVITATION_EXPIRED = "INVITATION_EXPIRED"
INVITATION_REVOKED = "INVITATION_REVOKED"
INVITATION_EMAIL_MISMATCH = "INVITATION_EMAIL_MISMATCH"
INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER = (
    "INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER"
)
INVITATION_NO_ENTITLEMENT = "INVITATION_NO_ENTITLEMENT"
INVITATION_ATOMIC_REDEMPTION_FAILED = "INVITATION_ATOMIC_REDEMPTION_FAILED"
INVITATION_INVALID_MEMBERSHIP_DURATION = "INVITATION_INVALID_MEMBERSHIP_DURATION"
INVITATION_COURSE_NOT_ALLOWED = "INVITATION_COURSE_NOT_ALLOWED"
INVITATION_MEMBERSHIP_REQUIRED = "INVITATION_MEMBERSHIP_REQUIRED"
INVITATION_EXISTING_MEMBERSHIP_CONFLICT = "INVITATION_EXISTING_MEMBERSHIP_CONFLICT"
INVITATION_CHECKOUT_RECONCILIATION_REQUIRED = "INVITATION_CHECKOUT_RECONCILIATION_REQUIRED"
INVITATION_UNDELIVERABLE = "INVITATION_UNDELIVERABLE"

INVITATION_DELIVERY_DELIVERABLE = "deliverable"
INVITATION_DELIVERY_UNDELIVERABLE = "undeliverable"
INVITATION_DELIVERY_REASON_EMAIL_PENDING = "email_delivery_pending"
INVITATION_DELIVERY_REASON_EMAIL_SUCCEEDED = "email_delivery_succeeded"
INVITATION_DELIVERY_REASON_EMAIL_FAILED = "email_delivery_failed"
INVITATION_DELIVERY_REASON_PLAINTEXT_NOT_PERSISTED = "plaintext_token_not_persisted"
_INVITATION_TOKEN_TTL_DAYS = 30
_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class InvitationRepositoryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def _uuid_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_delivery_state(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in {
        INVITATION_DELIVERY_DELIVERABLE,
        INVITATION_DELIVERY_UNDELIVERABLE,
    }:
        raise InvitationRepositoryError(INVITATION_INVALID_INPUT)
    return normalized


def _normalize_delivery_state_reason(
    *,
    delivery_state: str,
    reason: str | None,
) -> str | None:
    normalized_reason = str(reason or "").strip().lower() or None
    if delivery_state == INVITATION_DELIVERY_UNDELIVERABLE and not normalized_reason:
        raise InvitationRepositoryError(INVITATION_INVALID_INPUT)
    return normalized_reason


def _normalize_event_text(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized or "\x00" in normalized:
        raise InvitationRepositoryError(INVITATION_INVALID_INPUT)
    return normalized


def business_active_invitation_sql(
    alias: str = "i",
    *,
    now_expression: str = "clock_timestamp()",
) -> str:
    """Return the canonical business-active invitation predicate."""

    normalized_alias = str(alias or "").strip()
    if not _SQL_IDENTIFIER_RE.fullmatch(normalized_alias):
        raise ValueError("invalid SQL alias for invitation business-active predicate")
    now_sql = str(now_expression or "").strip()
    if not now_sql:
        raise ValueError("now_expression is required")
    return f"""(
        {normalized_alias}.status::text = 'active'
        and {normalized_alias}.delivery_state::text = 'deliverable'
        and {normalized_alias}.token_expires_at > {now_sql}
        and {normalized_alias}.redeemed_by_user_id is null
        and {normalized_alias}.redeemed_at is null
    )"""


def invitation_row_is_business_active(row: dict[str, Any]) -> bool:
    status = str(row.get("status") or "").strip().lower()
    delivery_state = str(row.get("delivery_state") or "").strip().lower()
    return (
        status == "active"
        and delivery_state == INVITATION_DELIVERY_DELIVERABLE
        and not bool(row.get("token_expired"))
        and row.get("redeemed_by_user_id") is None
        and row.get("redeemed_at") is None
    )


class InvitationRepository:
    async def create_invitation(
        self,
        *,
        teacher_id: str,
        email: str,
        course_ids: list[str],
        free_days: int | None = None,
        free_months: int | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def validate_invitation_course_authority(
        self,
        *,
        teacher_id: str,
        course_ids: list[str],
    ) -> None:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await self._validate_invitation_course_authority(
                    cur,
                    teacher_id=teacher_id,
                    course_ids=course_ids,
                )

    async def create_invitation_atomic(
        self,
        *,
        teacher_id: str,
        email_normalized: str,
        token_hash: str,
        course_ids: list[str],
        membership_duration: dict[str, Any] | None,
        delivery_state: str = INVITATION_DELIVERY_DELIVERABLE,
        delivery_state_reason: str | None = None,
    ) -> str:
        normalized_teacher_id = _uuid_text(teacher_id)
        normalized_course_ids = [_uuid_text(course_id) for course_id in course_ids]
        membership_enabled = membership_duration is not None
        if not normalized_course_ids and not membership_enabled:
            raise InvitationRepositoryError(INVITATION_NO_ENTITLEMENT)
        normalized_delivery_state = _normalize_delivery_state(delivery_state)
        normalized_delivery_reason = _normalize_delivery_state_reason(
            delivery_state=normalized_delivery_state,
            reason=delivery_state_reason,
        )

        membership_unit = (
            str((membership_duration or {}).get("unit") or "").strip().lower()
            or None
        )
        membership_value = (membership_duration or {}).get("value")

        async with pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    await self._validate_invitation_course_authority(
                        cur,
                        teacher_id=normalized_teacher_id,
                        course_ids=normalized_course_ids,
                    )
                    await cur.execute(
                        """
                        WITH stamp AS (
                            SELECT clock_timestamp() AS now
                        )
                        INSERT INTO app.invitations (
                            token_hash,
                            issuing_teacher_id,
                            recipient_email_normalized,
                            status,
                            membership_grant_enabled,
                            membership_duration_unit,
                            membership_duration_value,
                            token_expires_at,
                            delivery_state,
                            delivery_state_reason,
                            delivery_state_updated_at,
                            created_at,
                            updated_at
                        )
                        SELECT
                            %s,
                            %s::uuid,
                            %s,
                            'active'::app.invitation_status,
                            %s,
                            %s::app.invitation_membership_duration_unit,
                            %s,
                            stamp.now + make_interval(days => %s),
                            %s::app.invitation_delivery_state,
                            %s,
                            stamp.now,
                            stamp.now,
                            stamp.now
                        FROM stamp
                        RETURNING id::text AS id
                        """,
                        (
                            token_hash,
                            normalized_teacher_id,
                            email_normalized,
                            membership_enabled,
                            membership_unit,
                            membership_value,
                            _INVITATION_TOKEN_TTL_DAYS,
                            normalized_delivery_state,
                            normalized_delivery_reason,
                        ),
                    )
                    invitation = await cur.fetchone()
                    if invitation is None:
                        raise InvitationRepositoryError(INVITATION_INVALID_INPUT)
                    invitation_id = str(invitation["id"])

                    for course_id in normalized_course_ids:
                        await cur.execute(
                            """
                            INSERT INTO app.invitation_course_grants (
                                invitation_id,
                                course_id,
                                grant_kind,
                                created_at
                            )
                            VALUES (
                                %s::uuid,
                                %s::uuid,
                                'purchased_equivalent_access'::app.invitation_course_grant_kind,
                                clock_timestamp()
                            )
                            """,
                            (invitation_id, course_id),
                        )

                    await cur.execute(
                        """
                        INSERT INTO app.invitation_lifecycle_events (
                            invitation_id,
                            event_type,
                            previous_status,
                            next_status,
                            previous_delivery_state,
                            next_delivery_state,
                            reason,
                            actor_kind,
                            metadata,
                            created_at
                        )
                        VALUES (
                            %s::uuid,
                            'invitation_created',
                            NULL,
                            'active',
                            NULL,
                            %s::app.invitation_delivery_state,
                            %s,
                            'service',
                            jsonb_build_object(
                                'course_grant_count',
                                %s::integer,
                                'membership_grant_enabled',
                                %s::boolean
                            ),
                            clock_timestamp()
                        )
                        """,
                        (
                            invitation_id,
                            normalized_delivery_state,
                            normalized_delivery_reason,
                            len(normalized_course_ids),
                            membership_enabled,
                        ),
                    )

                await conn.commit()
                return invitation_id
            except InvitationRepositoryError:
                await conn.rollback()
                raise
            except psycopg_errors.UniqueViolation as exc:
                await conn.rollback()
                raise InvitationRepositoryError(INVITATION_INVALID_INPUT) from exc
            except Exception as exc:
                await conn.rollback()
                raise InvitationRepositoryError(
                    self._map_creation_database_error(exc)
                ) from exc

    async def get_invitation_by_code_hash(
        self,
        *,
        code_hash: str,
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    async def read_invitation_entry_by_hash(
        self,
        *,
        token_hash: str,
    ) -> dict[str, Any] | None:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT i.status::text AS status,
                           i.delivery_state::text AS delivery_state,
                           i.delivery_state_reason,
                           i.token_expires_at,
                           i.token_expires_at <= clock_timestamp() AS token_expired,
                           i.recipient_email_normalized,
                           tp.display_name AS teacher_display_name,
                           i.membership_grant_enabled,
                           i.redeemed_by_user_id,
                           i.redeemed_at,
                           (count(icg.course_id) + CASE WHEN EXISTS (
                               SELECT 1 FROM app.teacher_student_import_recipients AS recipient
                                WHERE recipient.invitation_id = i.id
                           ) THEN 1 ELSE 0 END)::integer AS course_grants_count
                      FROM app.invitations AS i
                      LEFT JOIN app.profiles AS tp
                        ON tp.user_id = i.issuing_teacher_id
                      LEFT JOIN app.invitation_course_grants AS icg
                        ON icg.invitation_id = i.id
                     WHERE i.token_hash = %s
                     GROUP BY i.id,
                              i.status,
                              i.delivery_state,
                              i.delivery_state_reason,
                              i.token_expires_at,
                              i.recipient_email_normalized,
                              tp.display_name,
                              i.membership_grant_enabled,
                              i.redeemed_by_user_id,
                              i.redeemed_at
                    """,
                    (token_hash,),
                )
                row = await cur.fetchone()
                return dict(row) if row is not None else None

    async def get_invitation_grants(
        self,
        *,
        invitation_id: str,
    ) -> list[dict[str, Any]]:
        normalized_invitation_id = _uuid_text(invitation_id)
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT course_id::text AS course_id,
                           grant_kind::text AS grant_kind,
                           created_at
                      FROM app.invitation_course_grants
                     WHERE invitation_id = %s::uuid
                     ORDER BY created_at, course_id
                    """,
                    (normalized_invitation_id,),
                )
                return [dict(row) for row in await cur.fetchall()]

    async def list_pending_for_user(
        self, *, user_id: str, email: str
    ) -> list[dict[str, Any]]:
        active = business_active_invitation_sql("i")
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    f"""
                    SELECT i.id::text AS invitation_id,
                           COALESCE(NULLIF(trim(tp.display_name), ''), 'din lärare')
                               AS teacher_display_name,
                           i.membership_grant_enabled AS has_membership,
                           CASE WHEN i.membership_grant_enabled THEN jsonb_build_object(
                               'unit', i.membership_duration_unit::text,
                               'value', i.membership_duration_value
                           ) END AS membership_duration,
                           COALESCE(
                               jsonb_agg(jsonb_build_object('id', c.id::text, 'title', c.title)
                                   ORDER BY c.title, c.id)
                                   FILTER (WHERE c.id IS NOT NULL),
                               '[]'::jsonb
                           ) AS courses,
                           i.token_expires_at AS expires_at
                      FROM app.invitations AS i
                      JOIN app.auth_subjects AS subject
                        ON subject.user_id = %s::uuid
                       AND lower(subject.email) = lower(i.recipient_email_normalized)
                       AND subject.deletion_state::text = 'active'
                      LEFT JOIN app.profiles AS tp ON tp.user_id = i.issuing_teacher_id
                      LEFT JOIN LATERAL (
                          SELECT grants.course_id
                            FROM app.invitation_course_grants AS grants
                           WHERE grants.invitation_id = i.id
                          UNION
                          SELECT batch.intro_course_id
                            FROM app.teacher_student_import_recipients AS recipient
                            JOIN app.teacher_student_import_batches AS batch USING (batch_id)
                           WHERE recipient.invitation_id = i.id
                      ) AS entitlement_courses ON true
                      LEFT JOIN app.courses AS c ON c.id = entitlement_courses.course_id
                     WHERE lower(i.recipient_email_normalized) = lower(%s)
                       AND {active}
                       AND (i.membership_grant_enabled OR EXISTS (
                           SELECT 1 FROM app.invitation_course_grants AS entitlement
                            WHERE entitlement.invitation_id = i.id
                       ) OR EXISTS (
                           SELECT 1 FROM app.teacher_student_import_recipients AS recipient
                            WHERE recipient.invitation_id = i.id
                       ))
                     GROUP BY i.id, tp.display_name
                     ORDER BY i.created_at, i.id
                    """,
                    (_uuid_text(user_id), _normalize_email(email)),
                )
                return [dict(row) for row in await cur.fetchall()]

    async def count_pending_for_user(self, *, user_id: str, email: str) -> int:
        active = business_active_invitation_sql("i")
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    f"""
                    SELECT count(*)::integer AS invitation_count
                      FROM app.invitations AS i
                      JOIN app.auth_subjects AS subject
                        ON subject.user_id = %s::uuid
                       AND lower(subject.email) = lower(i.recipient_email_normalized)
                       AND subject.deletion_state::text = 'active'
                     WHERE lower(i.recipient_email_normalized) = lower(%s)
                       AND {active}
                       AND (i.membership_grant_enabled OR EXISTS (
                           SELECT 1 FROM app.invitation_course_grants AS entitlement
                            WHERE entitlement.invitation_id = i.id
                       ) OR EXISTS (
                           SELECT 1 FROM app.teacher_student_import_recipients AS recipient
                            WHERE recipient.invitation_id = i.id
                       ))
                    """,
                    (_uuid_text(user_id), _normalize_email(email)),
                )
                row = await cur.fetchone()
                return int(row["invitation_count"]) if row is not None else 0

    async def redeem_invitation_id_atomic(
        self, *, invitation_id: str, user_id: str, user_email: str
    ) -> dict[str, Any]:
        """Select by identity-bound intent; the canonical transaction rechecks eligibility."""
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT i.token_hash
                      FROM app.invitations AS i
                      JOIN app.auth_subjects AS subject
                        ON subject.user_id = %s::uuid
                       AND lower(subject.email) = lower(i.recipient_email_normalized)
                       AND subject.deletion_state::text = 'active'
                     WHERE i.id = %s::uuid
                       AND lower(i.recipient_email_normalized) = lower(%s)
                    """,
                    (_uuid_text(user_id), _uuid_text(invitation_id), _normalize_email(user_email)),
                )
                row = await cur.fetchone()
                if row is None:
                    raise InvitationRepositoryError(INVITATION_NOT_FOUND)
                code_hash = str(row["token_hash"])
        return await self.redeem_invitation_atomic(
            user_id=user_id, user_email=user_email, code_hash=code_hash
        )

    async def mark_redeemed(
        self,
        *,
        invitation_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def redeem_invitation_atomic(
        self,
        *,
        user_id: str,
        user_email: str,
        code_hash: str,
    ) -> dict[str, Any]:
        normalized_user_id = _uuid_text(user_id)
        normalized_email = _normalize_email(user_email)

        async with pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    active = await course_achievements.lock_protocol(conn=conn)
                    if active:
                        # The canonical SQL door reserves the learner before
                        # the invitation. Reserve the complete identity set at
                        # its strongest mode; preparation later reuses it.
                        await cur.execute(
                            "select issuing_teacher_id from app.invitations where token_hash=%s",
                            (code_hash,),
                        )
                        discovered = await cur.fetchone()
                        if discovered is not None:
                            await cur.execute(
                                "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) "
                                "order by user_id for update",
                                ([normalized_user_id, str(discovered["issuing_teacher_id"])],),
                            )
                            await cur.fetchall()
                    await cur.execute(
                        """
                        SELECT id,
                               issuing_teacher_id,
                               status::text AS status,
                               delivery_state::text AS delivery_state,
                               recipient_email_normalized,
                               membership_grant_enabled,
                               token_expires_at <= clock_timestamp() AS token_expired,
                               redeemed_by_user_id,
                               redeemed_at
                          FROM app.invitations
                         WHERE token_hash = %s
                         FOR UPDATE
                        """,
                        (code_hash,),
                    )
                    invitation = await cur.fetchone()
                    if invitation is None:
                        raise InvitationRepositoryError(INVITATION_NOT_FOUND)
                    if active and (
                        discovered is None
                        or str(discovered["issuing_teacher_id"]) != str(invitation["issuing_teacher_id"])
                    ):
                        raise psycopg_errors.SerializationFailure(
                            "invitation identity scope changed; retry transaction"
                        )

                    invitation_id = _uuid_text(invitation.get("id"))
                    status = str(invitation.get("status") or "").strip().lower()
                    delivery_state = str(
                        invitation.get("delivery_state") or ""
                    ).strip().lower()
                    redeemed_by_user_id = _uuid_text(
                        invitation.get("redeemed_by_user_id")
                    )
                    membership_enabled = bool(
                        invitation.get("membership_grant_enabled")
                    )
                    await self._lock_redemption_subjects(
                        cur, teacher_id=_uuid_text(invitation.get("issuing_teacher_id")),
                        user_id=normalized_user_id, user_email=normalized_email,
                    )
                    course_ids = await self._locked_course_grants(
                        cur,
                        invitation_id=invitation_id,
                        lock=not active,
                    )
                    import_recipient = await self._bound_import_recipient(
                        cur, invitation_id=invitation_id
                    )
                    if active:
                        if import_recipient is not None:
                            from .teacher_student_imports import prepare_import_enrollment_mutation

                            await prepare_import_enrollment_mutation(
                                conn=conn, recipient_id=str(import_recipient["recipient_id"]),
                                user_id=normalized_user_id, extra_course_ids=course_ids,
                            )
                        else:
                            await course_achievements.prepare_mutation(
                                conn=conn,
                                subject_ids=[normalized_user_id, str(invitation["issuing_teacher_id"])],
                                course_ids=course_ids,
                            )
                        locked_course_ids = await self._locked_course_grants(
                            cur, invitation_id=invitation_id,
                        )
                        if set(locked_course_ids) != set(course_ids):
                            raise psycopg_errors.SerializationFailure(
                                "invitation course scope changed; retry transaction"
                            )
                    if not membership_enabled and not course_ids and import_recipient is None:
                        raise InvitationRepositoryError(INVITATION_NO_ENTITLEMENT)

                    if status == "redeemed" and not redeemed_by_user_id:
                        raise InvitationRepositoryError(
                            INVITATION_ATOMIC_REDEMPTION_FAILED
                        )

                    if status == "redeemed" or redeemed_by_user_id:
                        if redeemed_by_user_id != normalized_user_id:
                            raise InvitationRepositoryError(
                                INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER
                            )
                        if import_recipient is not None:
                            result = await self._import_success_result(
                                cur, applied_result=import_recipient.get("applied_result"),
                                recipient_id=str(import_recipient["recipient_id"]),
                                user_id=normalized_user_id,
                            )
                        else:
                            result = await self._redeemed_success_result(
                                cur,
                                invitation_id=invitation_id,
                                membership_enabled=membership_enabled,
                                course_ids=course_ids,
                            )
                    else:
                        if status == "expired" or bool(invitation.get("token_expired")):
                            raise InvitationRepositoryError(INVITATION_EXPIRED)

                        if status != "active":
                            raise InvitationRepositoryError(INVITATION_REVOKED)

                        if delivery_state != INVITATION_DELIVERY_DELIVERABLE:
                            raise InvitationRepositoryError(INVITATION_UNDELIVERABLE)

                        if (
                            _normalize_email(
                                str(invitation.get("recipient_email_normalized") or "")
                            )
                            != normalized_email
                        ):
                            raise InvitationRepositoryError(INVITATION_EMAIL_MISMATCH)

                        await cur.execute("SELECT clock_timestamp() AS redeemed_at")
                        redeemed_time_row = await cur.fetchone()
                        redeemed_at = redeemed_time_row["redeemed_at"]

                        granted_courses: list[str]
                        membership_status: str | None
                        if import_recipient is not None:
                            await cur.execute(
                                """
                                SELECT app.canonical_apply_teacher_student_import_recipient(
                                    %s::uuid, %s::uuid, %s::uuid, NULL
                                ) AS applied_result
                                """,
                                (str(import_recipient["recipient_id"]),
                                 normalized_user_id, invitation_id),
                            )
                            applied = await cur.fetchone()
                            import_result = await self._import_success_result(
                                cur, applied_result=applied.get("applied_result") if applied else None,
                                recipient_id=str(import_recipient["recipient_id"]),
                                user_id=normalized_user_id,
                            )
                            granted_courses = import_result["granted_courses"]
                            membership_status = import_result["membership_status"]
                            from ..services import intro_enrollment_lesson_basis_service

                            await intro_enrollment_lesson_basis_service.capture_after_teacher_import_apply_safely(
                                applied_result=applied.get("applied_result") if applied else None,
                                trigger_source="teacher_student_import_invitation_redeemed",
                                conn=conn,
                            )
                        else:
                            granted_courses = []
                            for course_id in course_ids:
                                await cur.execute(
                                    """
                                    SELECT ce.course_id::text AS course_id
                                      FROM app.canonical_create_invitation_course_enrollment(
                                        %s::uuid,
                                        %s::uuid,
                                        %s::uuid,
                                        %s::uuid,
                                        %s::timestamptz
                                      ) AS ce
                                    """,
                                    (
                                        str(uuid4()),
                                        invitation_id,
                                        normalized_user_id,
                                        course_id,
                                        redeemed_at,
                                    ),
                                )
                                enrollment = await cur.fetchone()
                                if enrollment is None:
                                    raise InvitationRepositoryError(
                                        INVITATION_ATOMIC_REDEMPTION_FAILED
                                    )
                                granted_courses.append(str(enrollment["course_id"]))

                            membership_status = None
                            if membership_enabled:
                                await cur.execute(
                                    """
                                    SELECT membership.status::text AS membership_status
                                      FROM app.canonical_create_invitation_membership(
                                        %s::uuid,
                                        %s::uuid,
                                        %s::uuid,
                                        %s::timestamptz
                                      ) AS membership
                                    """,
                                    (
                                        str(uuid4()),
                                        invitation_id,
                                        normalized_user_id,
                                        redeemed_at,
                                    ),
                                )
                                membership = await cur.fetchone()
                                if membership is None:
                                    raise InvitationRepositoryError(
                                        INVITATION_ATOMIC_REDEMPTION_FAILED
                                    )
                                membership_status = str(membership["membership_status"])

                        await cur.execute(
                            """
                            UPDATE app.invitations
                               SET status = 'redeemed'::app.invitation_status,
                                   redeemed_by_user_id = %s::uuid,
                                   redeemed_at = %s::timestamptz,
                                   updated_at = clock_timestamp()
                             WHERE id = %s::uuid
                               AND status = 'active'::app.invitation_status
                               AND delivery_state = 'deliverable'::app.invitation_delivery_state
                               AND redeemed_by_user_id IS NULL
                               AND redeemed_at IS NULL
                            RETURNING id
                            """,
                            (normalized_user_id, redeemed_at, invitation_id),
                        )
                        redeemed = await cur.fetchone()
                        if redeemed is None:
                            raise InvitationRepositoryError(
                                INVITATION_ATOMIC_REDEMPTION_FAILED
                            )

                        result = {
                            "status": "redeemed",
                            "granted_courses": granted_courses,
                            "membership_status": membership_status,
                        }

                await conn.commit()
                return result
            except InvitationRepositoryError:
                await conn.rollback()
                raise
            except Exception as exc:
                await conn.rollback()
                raise InvitationRepositoryError(
                    self._map_redemption_database_error(exc)
                ) from exc

    async def _lock_redemption_subjects(
        self, cur: Any, *, teacher_id: str, user_id: str, user_email: str
    ) -> None:
        # Match import and direct grants: invitation -> sorted subjects ->
        # membership/enrollment. Acquiring subjects after an enrollment can
        # deadlock with an import targeting the same existing learner.
        await cur.execute(
            """
            SELECT user_id::text AS user_id, lower(btrim(email)) AS email,
                   deletion_state::text AS deletion_state
              FROM app.auth_subjects
             WHERE user_id = ANY(%s::uuid[])
             ORDER BY user_id
             FOR NO KEY UPDATE
            """,
            ([teacher_id, user_id],),
        )
        subjects = {str(row["user_id"]): row for row in await cur.fetchall()}
        subject = subjects.get(user_id)
        if subject is None or subject.get("deletion_state") != "active":
            raise InvitationRepositoryError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        if _normalize_email(str(subject.get("email") or "")) != user_email:
            raise InvitationRepositoryError(INVITATION_EMAIL_MISMATCH)

    async def _bound_import_recipient(
        self, cur: Any, *, invitation_id: str
    ) -> dict[str, Any] | None:
        # The invitation row is already locked. Do not lock the recipient here:
        # the canonical writer owns the subject -> recipient lock order.
        await cur.execute(
            """
            SELECT recipient_id::text AS recipient_id, applied_result
              FROM app.teacher_student_import_recipients
             WHERE invitation_id = %s::uuid
            """,
            (invitation_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _import_success_result(
        self, cur: Any, *, applied_result: Any, recipient_id: str, user_id: str
    ) -> dict[str, Any]:
        # Replay reads the committed canonical receipt, never the premium-only
        # invitation grants and never a new grant. Identity remains bound even
        # if the original link has expired since successful redemption.
        if (
            not isinstance(applied_result, dict)
            or str(applied_result.get("recipient_id")) != recipient_id
            or str(applied_result.get("user_id")) != user_id
            or not isinstance(applied_result.get("courses"), list)
            or not applied_result["courses"]
        ):
            raise InvitationRepositoryError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        courses = applied_result["courses"]
        if any(not isinstance(course, dict) or not course.get("course_id") for course in courses):
            raise InvitationRepositoryError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        await cur.execute(
            "SELECT status::text AS membership_status FROM app.memberships WHERE user_id = %s::uuid",
            (user_id,),
        )
        membership = await cur.fetchone()
        return {
            "status": "redeemed",
            "granted_courses": [str(course["course_id"]) for course in courses],
            "membership_status": str(membership["membership_status"]) if membership else None,
        }

    async def _locked_course_grants(
        self,
        cur: Any,
        *,
        invitation_id: str,
        lock: bool = True,
    ) -> list[str]:
        await cur.execute(
            """
            SELECT course_id::text AS course_id
              FROM app.invitation_course_grants
             WHERE invitation_id = %s::uuid
             ORDER BY created_at, course_id
            """ + (" FOR UPDATE" if lock else ""),
            (invitation_id,),
        )
        rows = await cur.fetchall()
        return [str(row["course_id"]) for row in rows]

    async def read_invitation_by_id(
        self,
        *,
        invitation_id: str,
        conn: Any | None = None,
        for_update: bool = False,
    ) -> dict[str, Any] | None:
        normalized_invitation_id = _uuid_text(invitation_id)

        async def _read(active_conn: Any) -> dict[str, Any] | None:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    f"""
                    SELECT id::text AS id,
                           token_hash,
                           issuing_teacher_id::text AS issuing_teacher_id,
                           recipient_email_normalized,
                           status::text AS status,
                           delivery_state::text AS delivery_state,
                           delivery_state_reason,
                           delivery_state_updated_at,
                           membership_grant_enabled,
                           membership_duration_unit::text AS membership_duration_unit,
                           membership_duration_value,
                           token_expires_at,
                           token_expires_at <= clock_timestamp() AS token_expired,
                           redeemed_by_user_id::text AS redeemed_by_user_id,
                           redeemed_at,
                           created_at,
                           updated_at
                      FROM app.invitations
                     WHERE id = %s::uuid
                     {"FOR UPDATE" if for_update else ""}
                    """,
                    (normalized_invitation_id,),
                )
                row = await cur.fetchone()
                return dict(row) if row is not None else None

        if conn is not None:
            return await _read(conn)

        async with pool.connection() as active_conn:  # type: ignore[attr-defined]
            return await _read(active_conn)

    async def transition_invitation_delivery_state(
        self,
        *,
        invitation_id: str,
        next_delivery_state: str,
        reason: str,
        event_type: str,
        actor_kind: str,
        expected_delivery_state: str | None = None,
        metadata: dict[str, Any] | None = None,
        conn: Any | None = None,
    ) -> dict[str, Any]:
        normalized_invitation_id = _uuid_text(invitation_id)
        normalized_next_state = _normalize_delivery_state(next_delivery_state)
        normalized_reason = _normalize_delivery_state_reason(
            delivery_state=normalized_next_state,
            reason=reason,
        )
        normalized_event_type = _normalize_event_text(event_type)
        normalized_actor_kind = _normalize_event_text(actor_kind)
        normalized_expected_state = (
            _normalize_delivery_state(expected_delivery_state)
            if expected_delivery_state is not None
            else None
        )
        metadata_payload = json.dumps(metadata or {}, sort_keys=True)

        async def _transition(active_conn: Any) -> dict[str, Any]:
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT id::text AS id,
                           status::text AS status,
                           delivery_state::text AS delivery_state
                      FROM app.invitations
                     WHERE id = %s::uuid
                     FOR UPDATE
                    """,
                    (normalized_invitation_id,),
                )
                existing = await cur.fetchone()
                if existing is None:
                    raise InvitationRepositoryError(INVITATION_NOT_FOUND)

                previous_delivery_state = str(existing["delivery_state"])
                if (
                    normalized_expected_state is not None
                    and previous_delivery_state != normalized_expected_state
                ):
                    raise InvitationRepositoryError(INVITATION_INVALID_INPUT)

                await cur.execute(
                    """
                    WITH stamp AS (
                        SELECT clock_timestamp() AS now
                    )
                    UPDATE app.invitations AS i
                       SET delivery_state = %s::app.invitation_delivery_state,
                           delivery_state_reason = %s,
                           delivery_state_updated_at = stamp.now,
                           updated_at = stamp.now
                      FROM stamp
                     WHERE i.id = %s::uuid
                     RETURNING i.id::text AS id,
                               i.status::text AS status,
                               i.delivery_state::text AS delivery_state,
                               i.delivery_state_reason,
                               i.delivery_state_updated_at,
                               i.updated_at
                    """,
                    (
                        normalized_next_state,
                        normalized_reason,
                        normalized_invitation_id,
                    ),
                )
                updated = await cur.fetchone()
                if updated is None:
                    raise InvitationRepositoryError(INVITATION_ATOMIC_REDEMPTION_FAILED)

                await cur.execute(
                    """
                    INSERT INTO app.invitation_lifecycle_events (
                        invitation_id,
                        event_type,
                        previous_status,
                        next_status,
                        previous_delivery_state,
                        next_delivery_state,
                        reason,
                        actor_kind,
                        metadata,
                        created_at
                    )
                    VALUES (
                        %s::uuid,
                        %s,
                        %s,
                        %s,
                        %s::app.invitation_delivery_state,
                        %s::app.invitation_delivery_state,
                        %s,
                        %s,
                        %s::jsonb,
                        clock_timestamp()
                    )
                    """,
                    (
                        normalized_invitation_id,
                        normalized_event_type,
                        str(existing["status"]),
                        str(updated["status"]),
                        previous_delivery_state,
                        normalized_next_state,
                        normalized_reason,
                        normalized_actor_kind,
                        metadata_payload,
                    ),
                )
                return dict(updated)

        if conn is not None:
            return await _transition(conn)

        async with pool.connection() as active_conn:  # type: ignore[attr-defined]
            try:
                result = await _transition(active_conn)
                await active_conn.commit()
                return result
            except Exception:
                await active_conn.rollback()
                raise

    async def list_invitation_lifecycle_events(
        self,
        *,
        invitation_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        normalized_invitation_id = _uuid_text(invitation_id)
        normalized_limit = max(1, min(int(limit or 50), 100))
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT id::text AS id,
                           invitation_id::text AS invitation_id,
                           event_type,
                           previous_status,
                           next_status,
                           previous_delivery_state::text AS previous_delivery_state,
                           next_delivery_state::text AS next_delivery_state,
                           reason,
                           actor_kind,
                           metadata,
                           created_at
                      FROM app.invitation_lifecycle_events
                     WHERE invitation_id = %s::uuid
                     ORDER BY created_at DESC, id DESC
                     LIMIT %s
                    """,
                    (normalized_invitation_id, normalized_limit),
                )
                return [dict(row) for row in await cur.fetchall()]

    async def read_deliverability_counts(self) -> dict[str, int]:
        business_active_predicate = business_active_invitation_sql("i")
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    f"""
                    SELECT
                        count(*) FILTER (
                            WHERE i.status::text = 'active'
                        )::integer AS active_total,
                        count(*) FILTER (
                            WHERE {business_active_predicate}
                        )::integer AS business_active_total,
                        count(*) FILTER (
                            WHERE i.status::text = 'active'
                              AND i.delivery_state::text = 'undeliverable'
                              AND i.redeemed_by_user_id IS NULL
                              AND i.redeemed_at IS NULL
                        )::integer AS undeliverable_active_total,
                        count(*) FILTER (
                            WHERE i.status::text = 'active'
                              AND i.delivery_state::text = 'undeliverable'
                              AND i.redeemed_by_user_id IS NULL
                              AND i.redeemed_at IS NULL
                        )::integer AS replacement_required_total,
                        count(*) FILTER (
                            WHERE i.status::text = 'active'
                              AND i.delivery_state_reason = 'email_delivery_failed'
                        )::integer AS email_delivery_failed_total,
                        count(*) FILTER (
                            WHERE i.status::text = 'active'
                              AND i.delivery_state_reason = 'plaintext_token_not_persisted'
                        )::integer AS plaintext_token_not_persisted_total
                      FROM app.invitations AS i
                    """
                )
                row = await cur.fetchone()
                return {key: int(value or 0) for key, value in dict(row or {}).items()}

    async def _redeemed_success_result(
        self,
        cur: Any,
        *,
        invitation_id: str,
        membership_enabled: bool,
        course_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if course_ids is None:
            course_ids = await self._locked_course_grants(
                cur,
                invitation_id=invitation_id,
            )
        return {
            "status": "redeemed",
            "granted_courses": course_ids,
            "membership_status": "active" if membership_enabled else None,
        }

    async def _validate_invitation_course_authority(
        self,
        cur: Any,
        *,
        teacher_id: str,
        course_ids: list[str],
    ) -> None:
        if not course_ids:
            return

        await cur.execute(
            """
            SELECT c.id::text AS course_id,
                   c.teacher_id::text AS teacher_id,
                   c.required_enrollment_source::text AS required_enrollment_source
              FROM app.courses AS c
             WHERE c.id = ANY(%s::uuid[])
             FOR SHARE
            """,
            (course_ids,),
        )
        rows = [dict(row) for row in await cur.fetchall()]
        rows_by_id = {str(row["course_id"]): row for row in rows}
        if set(rows_by_id) != set(course_ids):
            raise InvitationRepositoryError(INVITATION_COURSE_NOT_ALLOWED)

        for course_id in course_ids:
            row = rows_by_id[course_id]
            if str(row.get("teacher_id") or "") != teacher_id:
                raise InvitationRepositoryError(INVITATION_COURSE_NOT_ALLOWED)
            if str(row.get("required_enrollment_source") or "") != "purchase":
                raise InvitationRepositoryError(INVITATION_COURSE_NOT_ALLOWED)

    def _map_creation_database_error(self, exc: BaseException) -> str:
        message = str(exc).lower()
        if (
            "invitation course grants must belong to the issuing teacher" in message
            or "invitation course grants require purchase-classified courses" in message
            or "course" in message
        ):
            return INVITATION_COURSE_NOT_ALLOWED
        if "invitation must contain at least one entitlement" in message:
            return INVITATION_NO_ENTITLEMENT
        if "membership" in message and "required" in message:
            return INVITATION_MEMBERSHIP_REQUIRED
        if "membership" in message and "duration" in message:
            return INVITATION_INVALID_MEMBERSHIP_DURATION
        return INVITATION_INVALID_INPUT

    def _map_redemption_database_error(self, exc: BaseException) -> str:
        message = str(exc).lower()
        if "teacher_import_checkout_reconciliation_required" in message:
            return INVITATION_CHECKOUT_RECONCILIATION_REQUIRED
        if (
            "existing membership blocks invitation membership grant" in message
            or "teacher_membership_recovery_" in message
        ):
            return INVITATION_EXISTING_MEMBERSHIP_CONFLICT
        if (
            "invitation must contain at least one entitlement" in message
            or "does not grant membership" in message
        ):
            return INVITATION_NO_ENTITLEMENT
        if "does not grant course" in message or "course" in message:
            return INVITATION_COURSE_NOT_ALLOWED
        return INVITATION_ATOMIC_REDEMPTION_FAILED
