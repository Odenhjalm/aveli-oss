from __future__ import annotations

from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from ..schemas.teacher_student_import import TeacherImportPlan
from . import course_achievements
from .invitations import InvitationRepository


async def prepare_import_enrollment_mutation(
    *, conn: Any, recipient_id: str, user_id: str,
    extra_course_ids: list[str] | None = None,
) -> None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select b.teacher_id, b.intro_course_id, r.premium_course_ids
                 from app.teacher_student_import_recipients r
                 join app.teacher_student_import_batches b using(batch_id)
                where r.recipient_id=%s::uuid""",
            (recipient_id,),
        )
        source = await cur.fetchone()
    if source is None:
        return  # The canonical command owns the existing not-found refusal.
    await course_achievements.prepare_mutation(
        conn=conn, subject_ids=[user_id, str(source["teacher_id"])],
        course_ids=[str(source["intro_course_id"]),
                    *[str(value) for value in source["premium_course_ids"]],
                    *(extra_course_ids or [])],
    )


class TeacherStudentImportRepository:
    async def reconcile_dispatch(
        self,
        *,
        event_id: str,
        recipient_id: str,
        attempt_id: str,
        outcome: str,
        provider_message_id: str | None,
        evidence: dict[str, Any],
    ) -> str:
        async with pool.connection() as conn:
            async with conn.transaction():
                row = await (
                    await conn.execute(
                        "select app.canonical_reconcile_teacher_import_dispatch(%s,%s,%s,%s,%s,'person:owner',%s)",
                        (
                            event_id,
                            recipient_id,
                            attempt_id,
                            outcome,
                            provider_message_id,
                            Jsonb(evidence),
                        ),
                    )
                ).fetchone()
                return row[0]

    async def read_approved_plan(self, batch_id: str) -> dict[str, Any] | None:
        async with pool.connection() as conn:
            row = await (
                await conn.execute(
                    "select approved_intent from app.teacher_student_import_batches where batch_id=%s::uuid",
                    (batch_id,),
                )
            ).fetchone()
            if row is None:
                return None
            intent = dict(row[0])
            if intent.pop("membership_months", None) != 12:
                raise ValueError("TEACHER_IMPORT_APPROVED_DURATION_CONFLICT")
            return {"batch_id": str(batch_id), **intent}

    async def approve(self, plan: TeacherImportPlan) -> str:
        async with pool.connection() as conn:
            async with conn.transaction():
                row = await (
                    await conn.execute(
                        "select app.canonical_approve_teacher_student_import(%s,%s,%s,%s,%s,%s)",
                        (
                            plan.batch_id,
                            plan.teacher_id,
                            plan.intro_course_id,
                            Jsonb([r.model_dump(mode="json") for r in plan.recipients]),
                            plan.approved_by,
                            plan.reason,
                        ),
                    )
                ).fetchone()
                return str(row[0])

    async def read_recipient(self, recipient_id: str) -> dict[str, Any] | None:
        async with pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    select r.*, b.teacher_id::text as teacher_id,
                           b.intro_course_id::text as intro_course_id,
                           c.title as intro_title,
                           s.user_id::text as existing_user_id,
                           s.deletion_state::text as deletion_state,
                           d.state as dispatch_state, d.attempt_id::text as attempt_id,
                           d.provider_message_id, d.failure_code,
                           (q.completed_at is null and q.recipient_id is not null) as audience_pending
                      from app.teacher_student_import_recipients r
                      join app.teacher_student_import_batches b using(batch_id)
                      join app.courses c on c.id=b.intro_course_id
                      left join app.auth_subjects s on lower(btrim(s.email))=r.email_normalized
                      left join app.teacher_student_import_dispatches d using(recipient_id)
                      left join app.teacher_student_import_audience_refreshes q using(recipient_id)
                     where r.recipient_id=%s::uuid
                    """,
                    (recipient_id,),
                )
                row = await cur.fetchone()
                return dict(row) if row else None

    async def list_recipient_ids(self, batch_id: str) -> list[str]:
        async with pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "select recipient_id::text from app.teacher_student_import_recipients "
                    "where batch_id=%s::uuid order by recipient_id",
                    (batch_id,),
                )
            ).fetchall()
            return [row[0] for row in rows]

    async def apply_existing(
        self, recipient_id: str, user_id: str, evidence_id: str | None = None
    ) -> dict[str, Any]:
        async with pool.connection() as conn:
            async with conn.transaction():
                await prepare_import_enrollment_mutation(
                    conn=conn, recipient_id=recipient_id, user_id=user_id,
                )
                row = await (
                    await conn.execute(
                        "select app.canonical_apply_teacher_student_import_recipient(%s,%s,null,%s)",
                        (recipient_id, user_id, evidence_id),
                    )
                ).fetchone()
                applied_result = dict(row[0])
                from ..services import intro_enrollment_lesson_basis_service

                await intro_enrollment_lesson_basis_service.capture_after_teacher_import_apply_safely(
                    applied_result=applied_result,
                    trigger_source="teacher_student_import_existing_account_applied",
                    conn=conn,
                )
                return applied_result

    async def prepare_invitation(
        self, recipient_id: str, token_hash: str, attempt_id: str
    ) -> str | None:
        invitation_id = str(uuid4())
        async with pool.connection() as conn:
            async with conn.transaction():
                row = await (
                    await conn.execute(
                        "select app.canonical_prepare_teacher_import_invitation(%s,%s,%s,%s)",
                        (recipient_id, invitation_id, token_hash, attempt_id),
                    )
                ).fetchone()
                return str(row[0]) if row[0] else None

    async def prepare_welcome(self, recipient_id: str, attempt_id: str) -> str:
        async with pool.connection() as conn:
            async with conn.transaction():
                # Grant already committed; a retry may prepare only this one notification.
                await conn.execute(
                    """insert into app.teacher_student_import_dispatches(recipient_id,attempt_id,state)
                    select recipient_id,%s::uuid,'prepared' from app.teacher_student_import_recipients
                    where recipient_id=%s::uuid and applied_at is not null and send_welcome_email
                    on conflict(recipient_id) do update set attempt_id=excluded.attempt_id,state='prepared',
                    provider_message_id=null,failure_code=null,updated_at=clock_timestamp()
                    where app.teacher_student_import_dispatches.state='retry_ready'""",
                    (attempt_id, recipient_id),
                )
                row = await (
                    await conn.execute(
                        (
                            'select attempt_id::text from app.teacher_student_import_dispatches where '
                            'recipient_id=%s::uuid'
                        ),
                        (recipient_id,),
                    )
                ).fetchone()
                if row is None:
                    raise ValueError("TEACHER_IMPORT_WELCOME_NOT_AUTHORIZED")
                return row[0]

    async def claim_send(self, recipient_id: str, attempt_id: str) -> bool:
        async with pool.connection() as conn:
            async with conn.transaction():
                row = await (
                    await conn.execute(
                        """update app.teacher_student_import_dispatches set state='sending',updated_at=clock_timestamp()
                    where recipient_id=%s::uuid and attempt_id=%s::uuid and state='prepared'
                    returning recipient_id""",
                        (recipient_id, attempt_id),
                    )
                ).fetchone()
                return row is not None

    async def mark_review(self, recipient_id: str, attempt_id: str, code: str) -> None:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    """update app.teacher_student_import_dispatches set state='review',failure_code=%s,
                    updated_at=clock_timestamp() where recipient_id=%s::uuid and attempt_id=%s::uuid
                    and state in ('prepared','sending')""",
                    (code, recipient_id, attempt_id),
                )

    async def record_accepted(
        self,
        recipient_id: str,
        attempt_id: str,
        provider_message_id: str,
        invitation_id: str | None,
    ) -> None:
        async with pool.connection() as conn:
            async with conn.transaction():
                invitation_delivery_state = None
                if invitation_id:
                    invitation = await (
                        await conn.execute(
                            "select delivery_state::text from app.invitations where id=%s::uuid for update",
                            (invitation_id,),
                        )
                    ).fetchone()
                    if invitation is None:
                        raise ValueError("TEACHER_IMPORT_INVITATION_NOT_FOUND")
                    invitation_delivery_state = invitation[0]
                row = await (
                    await conn.execute(
                        """update app.teacher_student_import_dispatches
                    set state=case when state='delivered' then 'delivered' else 'accepted' end,
                    provider_message_id=%s,updated_at=clock_timestamp(),failure_code=null
                    where recipient_id=%s::uuid and attempt_id=%s::uuid and state in ('sending','accepted','delivered')
                    and (provider_message_id is null or provider_message_id=%s)
                    and invitation_id is not distinct from %s::uuid
                    returning recipient_id""",
                        (
                            provider_message_id,
                            recipient_id,
                            attempt_id,
                            provider_message_id,
                            invitation_id,
                        ),
                    )
                ).fetchone()
                if row is None:
                    raise ValueError("TEACHER_IMPORT_DISPATCH_STATE_CONFLICT")
                if invitation_id and invitation_delivery_state != "deliverable":
                    await InvitationRepository().transition_invitation_delivery_state(
                        invitation_id=invitation_id,
                        next_delivery_state="deliverable",
                        reason="email_delivery_succeeded",
                        event_type="invitation_delivery_succeeded",
                        actor_kind="service",
                        expected_delivery_state="undeliverable",
                        metadata={
                            "transport": "teacher_import_email",
                            "provider_message_id": provider_message_id,
                        },
                        conn=conn,
                    )
