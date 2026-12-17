from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from psycopg import errors
from psycopg.rows import dict_row

from .. import models, schemas
from ..db import pool
from ..repositories import auth_subjects as auth_subjects_repo
from ..repositories import courses as courses_repo
from ..repositories import e2e_trace_runs as trace_repo
from ..repositories import media_assets as media_assets_repo
from ..repositories import memberships as memberships_repo
from ..utils.membership_status import is_membership_row_active
from . import (
    audience_resolution_service,
    courses_service,
    e2e_trace_operator_service,
    media_cleanup,
    membership_grant_service,
    studio_classroom_service,
)
from .supabase_auth import SupabaseAuthError


logger = logging.getLogger(__name__)


class TraceNotFoundError(RuntimeError):
    pass


class TraceConflictError(RuntimeError):
    pass


_TRACE_EMAIL_DOMAIN = "trace.example.invalid"
_TRACE_TEACHER_DISPLAY_NAME = "Aveli E2E Trace Teacher"
_TRACE_LEARNER_DISPLAY_NAME = "Aveli E2E Trace Learner"
_TRACE_MEMBERSHIP_SOURCE = "coupon"
_TRACE_MEMBERSHIP_DURATION = timedelta(days=1)
_TRACE_GATHERING_START_OFFSET = timedelta(minutes=5)
_TRACE_GATHERING_DURATION_MINUTES = 45
_TRACE_MEMBERSHIP_GRANT_STEP = "e2e_trace_membership_grant_applied"
_TRACE_MEMBERSHIP_CLEANUP_STEP = "e2e_trace_membership_cleanup_expired"
_TRACE_LESSON_CONTENT_DOCUMENT = {
    "schema_version": "lesson_document_v1",
    "blocks": [
        {
            "type": "paragraph",
            "children": [{"text": "Trace-owned PR.7 acceptance lesson."}],
        }
    ],
}
_FINAL_ARTIFACT_STATUSES = {
    "verified_deleted",
    "verified_inactive",
    "not_applicable",
    "retained",
    "blocked",
    "failed",
}


def _new_trace_key() -> str:
    return f"trace-{uuid4().hex[:16]}"


def _slug_fragment(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", value.strip().lower())
    normalized = re.sub(r"-+", "-", normalized).strip("-")
    return normalized or f"trace-{uuid4().hex[:8]}"


def _synthetic_email_for(trace_key: str, *, role: str) -> str:
    role_fragment = _slug_fragment(role)
    return (
        f"{_slug_fragment(trace_key)}-{role_fragment}-{uuid4().hex[:8]}"
        f"@{_TRACE_EMAIL_DOMAIN}"
    )


def _new_password() -> str:
    return f"{secrets.token_urlsafe(24)}Aa1!"


def _artifact_ref(row: Mapping[str, Any], key: str = "id") -> str:
    value = row.get(key)
    if value is None:
        raise RuntimeError(f"created artifact missing {key}")
    return str(value)


async def _record_artifact(
    *,
    trace_run_id: str | UUID,
    artifact_type: str,
    artifact_ref: str,
    cleanup_order: int,
    artifact_metadata: dict[str, Any] | None = None,
    cleanup_status: str = "pending",
    retained_reason: str | None = None,
) -> dict[str, Any]:
    try:
        artifact_uuid: str | None = str(UUID(str(artifact_ref)))
    except (TypeError, ValueError):
        artifact_uuid = None
    return await trace_repo.record_artifact(
        trace_run_id=trace_run_id,
        artifact_type=artifact_type,
        artifact_ref=artifact_ref,
        artifact_uuid=artifact_uuid,
        artifact_metadata=artifact_metadata,
        cleanup_status=cleanup_status,
        cleanup_order=cleanup_order,
        retained_reason=retained_reason,
    )


async def _record_billing_audit_artifact(
    *,
    trace_run_id: str | UUID,
    membership_id: str,
    step: str,
    cleanup_order: int,
    artifact_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="billing_audit_log",
        artifact_ref=f"{step}:{membership_id}",
        cleanup_order=cleanup_order,
        artifact_metadata={
            "step": step,
            "membership_id": membership_id,
            "append_only": True,
            **(artifact_metadata or {}),
        },
        cleanup_status="retained",
        retained_reason="billing_log_append_only_observability_retained",
    )


async def _status_or_404(trace_id: str | UUID) -> dict[str, Any]:
    status = await trace_repo.get_trace_status(trace_id)
    if status is None:
        raise TraceNotFoundError("trace_not_found")
    return status


async def read_trace_status(trace_id: str | UUID) -> dict[str, Any]:
    return await _status_or_404(trace_id)


async def _complete_synthetic_onboarding(user_id: str) -> dict[str, Any]:
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if auth_subject is None:
        raise RuntimeError("synthetic trace auth subject missing")

    previous_state = str(auth_subject.get("onboarding_state") or "").strip().lower()
    profile_step_state: str | None = None
    if previous_state == "incomplete":
        profile_step = await auth_subjects_repo.mark_create_profile_step_complete(user_id)
        if profile_step is None:
            raise RuntimeError("synthetic trace create-profile step did not complete")
        profile_step_state = str(profile_step.get("onboarding_state") or "")
    elif previous_state == "welcome_pending":
        profile_step_state = previous_state
    elif previous_state == "completed":
        return {
            "user_id": user_id,
            "previous_onboarding_state": previous_state,
            "profile_step_state": previous_state,
            "current_onboarding_state": previous_state,
        }
    else:
        raise RuntimeError("synthetic trace auth subject has invalid onboarding state")

    completed = await auth_subjects_repo.mark_onboarding_complete(user_id)
    if completed is None:
        raise RuntimeError("synthetic trace onboarding did not complete")
    return {
        "user_id": user_id,
        "previous_onboarding_state": previous_state,
        "profile_step_state": profile_step_state,
        "current_onboarding_state": str(completed.get("onboarding_state") or ""),
    }


async def _grant_trace_membership(
    *,
    trace_run_id: str,
    trace_key: str,
    trace_owner: str,
    synthetic_user_id: str,
) -> dict[str, Any]:
    effective_at = datetime.now(timezone.utc)
    expires_at = effective_at + _TRACE_MEMBERSHIP_DURATION
    return await membership_grant_service.grant_non_purchase_membership(
        user_id=synthetic_user_id,
        source=_TRACE_MEMBERSHIP_SOURCE,
        effective_at=effective_at,
        expires_at=expires_at,
        # Treat the operator's fixed end date as an access limit.
        preserve_period=True,
        audit_step=_TRACE_MEMBERSHIP_GRANT_STEP,
        audit_info={
            "trace_run_id": str(trace_run_id),
            "trace_key": trace_key,
            "trace_owner": trace_owner,
        },
    )


async def _subject_has_app_entry_eligibility(user_id: str) -> bool:
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if auth_subject is None:
        return False
    onboarding_completed = (
        str(auth_subject.get("onboarding_state") or "").strip().lower() == "completed"
    )
    if not onboarding_completed:
        return False
    membership = await memberships_repo.get_membership(user_id)
    return is_membership_row_active(membership)


async def _create_trace_identity(
    *,
    trace_run_id: str,
    trace_key: str,
    trace_owner: str,
    role: str,
    email: str,
    password: str,
    display_name: str,
    cleanup_orders: Mapping[str, int],
) -> dict[str, Any]:
    synthetic_user_id = await models.create_synthetic_trace_user(
        email=email,
        password=password,
        display_name=display_name,
        trace_key=trace_key,
        trace_owner=trace_owner,
    )
    identity_metadata = {
        "synthetic_email": email,
        "acceptance_role": role,
    }
    await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="synthetic_user",
        artifact_ref=synthetic_user_id,
        cleanup_order=int(cleanup_orders["synthetic_user"]),
        artifact_metadata=identity_metadata,
    )
    await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="auth_subject",
        artifact_ref=synthetic_user_id,
        cleanup_order=int(cleanup_orders["auth_subject"]),
        artifact_metadata={"acceptance_role": role},
        retained_reason="auth_subject_cleanup_requires_future_canonical_delete_path",
    )

    onboarding = await _complete_synthetic_onboarding(synthetic_user_id)
    await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="onboarding_completion",
        artifact_ref=synthetic_user_id,
        cleanup_order=int(cleanup_orders["onboarding_completion"]),
        artifact_metadata={**onboarding, "acceptance_role": role},
    )

    membership = await _grant_trace_membership(
        trace_run_id=trace_run_id,
        trace_key=trace_key,
        trace_owner=trace_owner,
        synthetic_user_id=synthetic_user_id,
    )
    membership_id = str(membership.get("membership_id") or "")
    if not membership_id:
        raise RuntimeError("synthetic trace membership grant missing membership_id")
    await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="membership",
        artifact_ref=membership_id,
        cleanup_order=int(cleanup_orders["membership"]),
        artifact_metadata={
            "user_id": synthetic_user_id,
            "source": str(membership.get("source") or _TRACE_MEMBERSHIP_SOURCE),
            "status": str(membership.get("status") or "active"),
            "expires_at": (
                membership.get("expires_at").isoformat()
                if isinstance(membership.get("expires_at"), datetime)
                else None
            ),
            "acceptance_role": role,
        },
    )
    await _record_billing_audit_artifact(
        trace_run_id=trace_run_id,
        membership_id=membership_id,
        step=_TRACE_MEMBERSHIP_GRANT_STEP,
        cleanup_order=int(cleanup_orders["billing_audit_log"]),
        artifact_metadata={
            "phase": "grant",
            "acceptance_role": role,
        },
    )

    return {
        "user_id": synthetic_user_id,
        "email": email,
        "password": password,
        "membership_id": membership_id,
        "onboarding": onboarding,
    }


async def _create_trace_intro_enrollment(
    *,
    learner_user_id: str,
    course_id: str,
) -> dict[str, Any]:
    enrollment_id = str(uuid4())
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                    ce.id::text as enrollment_id,
                    ce.user_id::text as user_id,
                    ce.course_id::text as course_id,
                    ce.source::text as source,
                    ce.granted_at,
                    ce.drip_started_at,
                    ce.current_unlock_position
                from app.canonical_create_course_enrollment(
                    %s::uuid,
                    %s::uuid,
                    %s::uuid,
                    'intro'::app.course_enrollment_source,
                    clock_timestamp(),

                    -- Include the synthetic learner in the live lesson audience.
                    'reach_only'::app.course_enrollment_origin
                ) as ce
                """,
                (enrollment_id, learner_user_id, course_id),
            )
            row = await cur.fetchone()
        if row is not None:
            from . import intro_enrollment_lesson_basis_service

            await intro_enrollment_lesson_basis_service.capture_after_intro_enrollment_safely(
                intro_enrollment_id=str(row["enrollment_id"]),
                trigger_source="e2e_trace_intro_enrollment_created",
                conn=conn,
            )
        await conn.commit()
    if row is None:
        raise RuntimeError("trace-owned learner enrollment was not returned")
    return dict(row)


async def _resolve_trace_gathering_audience(
    *,
    trace_run_id: str,
    gathering_id: str,
    classroom_id: str,
    learner_user_id: str,
    teacher_user_id: str,
) -> dict[str, Any]:
    response = await audience_resolution_service.resolve_audience(
        gathering_id,
        schemas.StudioAudienceResolutionRequest(
            request_id=f"e2e-trace:{trace_run_id}:resolve-gathering-audience",
        ),
        teacher_id=teacher_user_id,
    )
    summary = response.audience_resolution
    classroom_ids = {
        str(classroom.classroom_id) for classroom in summary.eligible_classrooms
    }
    learner_ids = {
        str(learner.learner_subject_id) for learner in summary.eligible_learners
    }
    if summary.resolution_status != "current":
        raise RuntimeError("trace gathering audience resolution was not current")
    if str(classroom_id) not in classroom_ids:
        raise RuntimeError("trace gathering audience resolution missing classroom")
    if str(learner_user_id) not in learner_ids:
        raise RuntimeError("trace gathering audience resolution missing learner")
    return {
        "resolution_id": str(summary.resolution_id),
        "eligible_classroom_count": summary.eligible_classroom_count,
        "eligible_learner_count": summary.eligible_learner_count,
    }


async def create_trace_context(
    request: schemas.E2ETraceCreateRequest,
    *,
    actor_user_id: str,
    operator_authority_id: str | UUID | None = None,
) -> dict[str, Any]:
    trace_key = request.trace_key or _new_trace_key()
    synthetic_email = request.synthetic_email or _synthetic_email_for(
        trace_key,
        role="teacher",
    )
    synthetic_password = _new_password()
    learner_synthetic_email = _synthetic_email_for(trace_key, role="learner")
    learner_synthetic_password = _new_password()
    trace_run_id: str | None = None
    synthetic_user_id: str | None = None
    learner_synthetic_user_id: str | None = None
    operator_authority_bound = False

    if operator_authority_id is not None:
        await e2e_trace_operator_service.verify_operator_authority_can_create_trace(
            authority_id=operator_authority_id,
            actor_user_id=actor_user_id,
            trace_owner=request.trace_owner,
            environment=request.environment,
        )

    try:
        trace_run = await trace_repo.create_trace_run(
            trace_key=trace_key,
            trace_owner=request.trace_owner,
            environment=request.environment,
            requested_by_user_id=actor_user_id,
        )
    except trace_repo.TraceRunConflictError as exc:
        raise TraceConflictError("trace_key_already_exists") from exc

    trace_run_id = str(trace_run["id"])
    try:
        if operator_authority_id is not None:
            operator_authority = (
                await e2e_trace_operator_service.bind_operator_authority_to_trace(
                    authority_id=operator_authority_id,
                    actor_user_id=actor_user_id,
                    trace_run_id=trace_run_id,
                    trace_owner=request.trace_owner,
                    environment=request.environment,
                )
            )
            operator_authority_bound = True
            await _record_artifact(
                trace_run_id=trace_run_id,
                artifact_type="operator_authority_grant",
                artifact_ref=str(operator_authority["id"]),
                cleanup_order=5,
                artifact_metadata={
                    "operator_user_id": str(operator_authority["user_id"]),
                    "trace_owner": str(operator_authority["trace_owner"]),
                    "environment": str(operator_authority["environment"]),
                    "scope": str(operator_authority["scope"]),
                    "synthetic_identity": bool(
                        operator_authority.get("synthetic_identity")
                    ),
                    "membership_id": str(operator_authority.get("membership_id") or ""),
                },
            )

        teacher_identity = await _create_trace_identity(
            trace_run_id=trace_run_id,
            trace_key=trace_key,
            trace_owner=request.trace_owner,
            role="teacher",
            email=synthetic_email,
            password=synthetic_password,
            display_name=_TRACE_TEACHER_DISPLAY_NAME,
            cleanup_orders={
                "synthetic_user": 10,
                "auth_subject": 12,
                "onboarding_completion": 14,
                "membership": 25,
                "billing_audit_log": 26,
            },
        )
        synthetic_user_id = str(teacher_identity["user_id"])
        await trace_repo.set_trace_synthetic_identity(
            trace_run_id=trace_run_id,
            synthetic_user_id=synthetic_user_id,
            synthetic_email=synthetic_email,
        )

        await models.grant_teacher_role(synthetic_user_id, actor_user_id)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="teacher_role_grant",
            artifact_ref=synthetic_user_id,
            cleanup_order=20,
            artifact_metadata={"acceptance_role": "teacher"},
        )

        learner_identity = await _create_trace_identity(
            trace_run_id=trace_run_id,
            trace_key=trace_key,
            trace_owner=request.trace_owner,
            role="learner",
            email=learner_synthetic_email,
            password=learner_synthetic_password,
            display_name=_TRACE_LEARNER_DISPLAY_NAME,
            cleanup_orders={
                "synthetic_user": 11,
                "auth_subject": 13,
                "onboarding_completion": 15,
                "membership": 24,
                "billing_audit_log": 27,
            },
        )
        learner_synthetic_user_id = str(learner_identity["user_id"])

        family = await courses_service.create_course_family(
            name=f"E2E Trace {trace_key}",
            teacher_id=synthetic_user_id,
        )
        family_id = _artifact_ref(family)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="course_family",
            artifact_ref=family_id,
            cleanup_order=30,
        )

        course = await courses_service.create_course(
            {
                "title": f"E2E Trace Course {trace_key}",
                "slug": f"e2e-{_slug_fragment(trace_key)}",
                "course_group_id": family_id,
                "cover_media_id": None,
                "price_amount_cents": None,
                "required_enrollment_source": "intro",
                "drip_enabled": False,
                "drip_interval_days": None,
            },
            teacher_id=synthetic_user_id,
        )
        course_id = _artifact_ref(course)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="course",
            artifact_ref=course_id,
            cleanup_order=40,
            artifact_metadata={"course_group_id": family_id},
        )

        lesson = await courses_service.create_lesson_structure(
            course_id,
            lesson_title=f"E2E Trace Lesson {trace_key}",
            position=1,
            teacher_id=synthetic_user_id,
        )
        lesson_id = _artifact_ref(lesson)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="lesson",
            artifact_ref=lesson_id,
            cleanup_order=50,
            artifact_metadata={
                "course_id": course_id,
                "owner_subject_id": synthetic_user_id,
            },
        )
        lesson_content = await courses_service.read_studio_lesson_content(
            lesson_id,
            teacher_id=synthetic_user_id,
        )
        if lesson_content is None:
            raise RuntimeError("trace lesson content surface was not returned")
        await courses_service.update_lesson_content(
            lesson_id,
            content_document=_TRACE_LESSON_CONTENT_DOCUMENT,
            if_match=str(lesson_content["etag"]),
            teacher_id=synthetic_user_id,
        )
        published_course = await courses_service.publish_course(
            course_id,
            teacher_id=synthetic_user_id,
            request_id=f"e2e-trace:{trace_run_id}:publish-course",
        )
        if published_course is None:
            raise RuntimeError("trace course publication was not returned")
        classroom_response = await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(
                course_group_id=UUID(family_id),
                course_id=UUID(course_id),
                lesson_id=UUID(lesson_id),
                classroom_status="active",
            ),
            teacher_id=synthetic_user_id,
        )
        classroom_id = str(classroom_response.classroom.classroom_id)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="classroom",
            artifact_ref=classroom_id,
            cleanup_order=60,
            artifact_metadata={
                "course_group_id": family_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
                "owner_subject_id": synthetic_user_id,
                "acceptance_resource": "synthetic_classroom",
            },
        )

        gathering_starts_at = datetime.now(timezone.utc) + _TRACE_GATHERING_START_OFFSET
        gathering_response = await studio_classroom_service.create_gathering(
            classroom_id,
            schemas.StudioClassroomGatheringRequest(
                title=f"E2E Trace Gathering {trace_key}",
                description="Trace-owned PR.7 acceptance gathering",
                starts_at=gathering_starts_at,
                duration_minutes=_TRACE_GATHERING_DURATION_MINUTES,
            ),
            teacher_id=synthetic_user_id,
        )
        gathering = gathering_response.gathering
        gathering_id = str(gathering.gathering_id)
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="gathering",
            artifact_ref=gathering_id,
            cleanup_order=65,
            artifact_metadata={
                "classroom_id": classroom_id,
                "course_group_id": family_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
                "owner_subject_id": synthetic_user_id,
                "starts_at": gathering.starts_at.isoformat(),
                "ends_at": gathering.ends_at.isoformat(),
                "acceptance_resource": "synthetic_gathering",
            },
        )
        learner_enrollment = await _create_trace_intro_enrollment(
            learner_user_id=learner_synthetic_user_id,
            course_id=course_id,
        )
        await _record_artifact(
            trace_run_id=trace_run_id,
            artifact_type="enrollment",
            artifact_ref=str(learner_enrollment["enrollment_id"]),
            cleanup_order=55,
            artifact_metadata={
                "learner_user_id": learner_synthetic_user_id,
                "course_id": course_id,
                "classroom_id": classroom_id,
                "source": str(learner_enrollment.get("source") or "intro"),
                "acceptance_resource": "synthetic_enrollment",
            },
        )
        await _resolve_trace_gathering_audience(
            trace_run_id=trace_run_id,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            learner_user_id=learner_synthetic_user_id,
            teacher_user_id=synthetic_user_id,
        )
        await trace_repo.update_trace_run_status(
            trace_run_id,
            status="context_ready",
        )
    except Exception as exc:
        if trace_run_id is not None:
            if operator_authority_bound and operator_authority_id is not None:
                try:
                    await e2e_trace_operator_service.revoke_operator_authority(
                        authority_id=operator_authority_id,
                        actor_user_id=actor_user_id,
                        reason="trace_context_creation_failed",
                    )
                except Exception:
                    # Report cleanup failures without masking the original exception.
                    logger.warning(
                        "trace context cleanup could not revoke operator "
                        "authority authority_id=%s",
                        operator_authority_id,
                        exc_info=True,
                    )
            await trace_repo.update_trace_run_status(
                trace_run_id,
                status="failed",
                failure_reason=type(exc).__name__,
            )
        raise

    status_payload = await _status_or_404(trace_run_id)
    status_payload["synthetic_password_once"] = synthetic_password
    status_payload["learner_synthetic_user_id"] = learner_synthetic_user_id
    status_payload["learner_synthetic_email"] = learner_synthetic_email
    status_payload["learner_synthetic_password_once"] = learner_synthetic_password
    return status_payload


async def _mark_cleanup_started(artifact: Mapping[str, Any]) -> None:
    await trace_repo.mark_artifact_cleanup_status(
        artifact["id"],
        cleanup_status="cleanup_in_progress",
        cleanup_started=True,
    )


async def _mark_verified_deleted(artifact: Mapping[str, Any]) -> None:
    await trace_repo.mark_artifact_cleanup_status(
        artifact["id"],
        cleanup_status="verified_deleted",
        cleanup_finished=True,
        verified=True,
    )


async def _mark_verified_inactive(artifact: Mapping[str, Any]) -> None:
    await trace_repo.mark_artifact_cleanup_status(
        artifact["id"],
        cleanup_status="verified_inactive",
        cleanup_finished=True,
        verified=True,
    )


async def _mark_retained(
    artifact: Mapping[str, Any],
    reason: str,
    *,
    status: str = "retained",
) -> None:
    await trace_repo.mark_artifact_cleanup_status(
        artifact["id"],
        cleanup_status=status,
        retained_reason=reason,
        cleanup_finished=True,
    )


async def _cleanup_lesson(artifact: Mapping[str, Any], *, teacher_id: str) -> None:
    lesson_id = str(artifact["artifact_ref"])
    metadata = artifact.get("artifact_metadata") or {}
    enrollment_cleanup_ok = await _delete_trace_owned_course_enrollment(
        enrollment_id=str(metadata.get("learner_course_enrollment_id") or "").strip(),
        learner_user_id=str(metadata.get("learner_user_id") or "").strip(),
        course_id=str(
            metadata.get("learner_course_id") or metadata.get("course_id") or ""
        ).strip(),
    )
    if not enrollment_cleanup_ok:
        await _mark_retained(
            artifact,
            "trace_owned_learner_enrollment_cleanup_failed",
            status="failed",
        )
        return
    if await courses_service.fetch_studio_lesson(lesson_id) is None:
        await _mark_verified_deleted(artifact)
        return
    try:
        await courses_service.delete_lesson(lesson_id, teacher_id=teacher_id)
    except courses_service.StudioDestructiveDeleteBlockedError as exc:
        await _mark_retained(artifact, exc.reason_code)
        return
    except errors.ForeignKeyViolation:
        await _mark_retained(
            artifact,
            "trace_owned_lesson_retained_by_classroom_evidence",
        )
        return
    if await courses_service.fetch_studio_lesson(lesson_id) is None:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(artifact, "lesson_delete_not_verified", status="failed")


async def _delete_trace_owned_classroom(
    *,
    classroom_id: str,
    teacher_id: str,
    course_group_id: str,
    course_id: str,
    lesson_id: str,
) -> bool:
    if not classroom_id or not teacher_id or not course_group_id:
        return False
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text, course_group_id::text, course_id::text,
                       lesson_id::text, owner_subject_id::text
                  from app.classrooms
                 where id = %s::uuid
                 for update
                """,
                (classroom_id,),
            )
            classroom = await cur.fetchone()
            if classroom is None:
                await conn.commit()
                return True
            if (
                str(classroom.get("owner_subject_id") or "") != teacher_id
                or str(classroom.get("course_group_id") or "") != course_group_id
                or str(classroom.get("course_id") or "") != course_id
                or str(classroom.get("lesson_id") or "") != lesson_id
            ):
                await conn.rollback()
                return False

            await cur.execute(
                """
                delete from app.classroom_conversation_threads as thread
                 using app.classroom_conversations as conversation
                 where thread.conversation_id = conversation.id
                   and conversation.classroom_id = %s::uuid
                """,
                (classroom_id,),
            )
            await cur.execute(
                "delete from app.classroom_conversations where classroom_id = %s::uuid",
                (classroom_id,),
            )
            await cur.execute(
                "delete from app.classroom_participants where classroom_id = %s::uuid",
                (classroom_id,),
            )
            await cur.execute(
                """
                delete from app.classrooms
                 where id = %s::uuid
                   and owner_subject_id = %s::uuid
                   and course_group_id = %s::uuid
                   and course_id = %s::uuid
                   and lesson_id = %s::uuid
                returning id
                """,
                (classroom_id, teacher_id, course_group_id, course_id, lesson_id),
            )
            deleted = await cur.fetchone()
        await conn.commit()
    return deleted is not None


async def _cleanup_classroom(
    artifact: Mapping[str, Any],
    *,
    teacher_id: str,
) -> None:
    classroom_id = str(artifact["artifact_ref"])
    metadata = artifact.get("artifact_metadata") or {}
    try:
        deleted = await _delete_trace_owned_classroom(
            classroom_id=classroom_id,
            teacher_id=teacher_id,
            course_group_id=str(metadata.get("course_group_id") or "").strip(),
            course_id=str(metadata.get("course_id") or "").strip(),
            lesson_id=str(metadata.get("lesson_id") or "").strip(),
        )
    except errors.ForeignKeyViolation:
        await _mark_retained(
            artifact,
            "trace_owned_classroom_retained_by_append_only_gathering_evidence",
        )
        return
    if deleted:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(
            artifact,
            "trace_owned_classroom_cleanup_failed",
            status="failed",
        )


async def _cleanup_gathering(
    artifact: Mapping[str, Any],
    *,
    teacher_id: str,
) -> None:
    gathering_id = str(artifact["artifact_ref"])
    metadata = artifact.get("artifact_metadata") or {}
    classroom_id = str(metadata.get("classroom_id") or "").strip()
    if not gathering_id or not classroom_id:
        await _mark_retained(
            artifact,
            "gathering_cleanup_missing_classroom_id",
            status="failed",
        )
        return
    try:
        await studio_classroom_service.cancel_gathering(
            classroom_id,
            gathering_id,
            schemas.StudioClassroomGatheringCancelRequest(
                reason_code="trace_cleanup",
            ),
            teacher_id=teacher_id,
        )
    except studio_classroom_service.ClassroomGatheringNotFoundError:
        await _mark_verified_deleted(artifact)
        return
    except studio_classroom_service.ClassroomScheduleValidationError as exc:
        await _mark_retained(artifact, str(exc), status="failed")
        return
    await _mark_verified_inactive(artifact)


async def _cleanup_course(artifact: Mapping[str, Any], *, teacher_id: str) -> None:
    course_id = str(artifact["artifact_ref"])
    if await courses_service.fetch_studio_course(course_id) is None:
        await _mark_verified_deleted(artifact)
        return
    try:
        await courses_service.delete_course(course_id, teacher_id=teacher_id)
    except courses_service.StudioDestructiveDeleteBlockedError as exc:
        await _mark_retained(artifact, exc.reason_code)
        return
    except errors.ForeignKeyViolation:
        await _mark_retained(
            artifact,
            "trace_owned_course_retained_by_lesson_or_classroom_evidence",
        )
        return
    if await courses_service.fetch_studio_course(course_id) is None:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(artifact, "course_delete_not_verified", status="failed")


async def _cleanup_course_family(
    artifact: Mapping[str, Any],
    *,
    teacher_id: str,
) -> None:
    family_id = str(artifact["artifact_ref"])
    if await courses_repo.get_course_family(family_id) is None:
        await _mark_verified_deleted(artifact)
        return
    try:
        await courses_service.delete_course_family(family_id, teacher_id=teacher_id)
    except ValueError as exc:
        await _mark_retained(artifact, str(exc))
        return
    except errors.ForeignKeyViolation:
        await _mark_retained(
            artifact,
            "trace_owned_course_family_retained_by_course_or_classroom_evidence",
        )
        return
    if await courses_repo.get_course_family(family_id) is None:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(
            artifact,
            "course_family_delete_not_verified",
            status="failed",
        )


async def _cleanup_teacher_role_grant(
    artifact: Mapping[str, Any],
    *,
    actor_user_id: str,
) -> None:
    synthetic_user_id = str(artifact["artifact_ref"])
    if not await models.is_teacher_user(synthetic_user_id):
        await _mark_verified_deleted(artifact)
        return
    try:
        await models.revoke_teacher_role(synthetic_user_id, actor_user_id)
    except LookupError:
        if not await models.is_teacher_user(synthetic_user_id):
            await _mark_verified_deleted(artifact)
        else:
            await _mark_retained(
                artifact,
                "teacher_role_revoke_identity_missing",
                status="failed",
            )
        return
    if not await models.is_teacher_user(synthetic_user_id):
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(
            artifact,
            "teacher_role_revoke_not_verified",
            status="failed",
        )


async def _cleanup_auth_subject(artifact: Mapping[str, Any]) -> None:
    synthetic_user_id = str(artifact["artifact_ref"])
    auth_subject = await auth_subjects_repo.get_auth_subject(synthetic_user_id)
    if auth_subject is None:
        await _mark_verified_deleted(artifact)
        return
    if await _subject_has_app_entry_eligibility(synthetic_user_id):
        await _mark_retained(
            artifact,
            "auth_subject_retains_app_entry",
            status="failed",
        )
        return
    await _mark_retained(
        artifact,
        "missing_canonical_auth_subject_delete_path_app_entry_removed",
        status="blocked",
    )


async def _cleanup_onboarding_completion(artifact: Mapping[str, Any]) -> None:
    synthetic_user_id = str(artifact["artifact_ref"])
    if await _subject_has_app_entry_eligibility(synthetic_user_id):
        await _mark_retained(
            artifact,
            "onboarding_completion_retains_app_entry",
            status="failed",
        )
        return
    await _mark_retained(
        artifact,
        "onboarding_completion_retained_without_app_entry",
    )


async def _cleanup_membership(artifact: Mapping[str, Any]) -> None:
    membership_id = str(artifact["artifact_ref"])
    metadata = artifact.get("artifact_metadata") or {}
    synthetic_user_id = str(metadata.get("user_id") or "").strip()
    if not synthetic_user_id:
        await _mark_retained(
            artifact,
            "membership_cleanup_missing_user_id",
            status="failed",
        )
        return

    membership = await memberships_repo.get_membership(synthetic_user_id)
    if membership is None:
        await _mark_verified_inactive(artifact)
        return
    if str(membership.get("membership_id") or "") != membership_id:
        await _mark_retained(
            artifact,
            "membership_cleanup_identity_mismatch",
            status="failed",
        )
        return
    if not is_membership_row_active(membership):
        await _mark_verified_inactive(artifact)
        return

    try:
        await membership_grant_service.expire_membership_for_trace_cleanup(
            user_id=synthetic_user_id,
            membership_id=membership_id,
            audit_step=_TRACE_MEMBERSHIP_CLEANUP_STEP,
            audit_info={
                "trace_run_id": str(artifact["trace_run_id"]),
                "artifact_id": str(artifact["id"]),
            },
        )
    except Exception as exc:
        await _mark_retained(
            artifact,
            f"membership_cleanup_failed:{type(exc).__name__}",
            status="failed",
        )
        return

    await _record_billing_audit_artifact(
        trace_run_id=artifact["trace_run_id"],
        membership_id=membership_id,
        step=_TRACE_MEMBERSHIP_CLEANUP_STEP,
        cleanup_order=int(artifact["cleanup_order"]) - 1,
        artifact_metadata={
            "phase": "cleanup",
            "source_artifact_id": str(artifact["id"]),
        },
    )

    refreshed = await memberships_repo.get_membership(synthetic_user_id)
    if not is_membership_row_active(refreshed):
        await _mark_verified_inactive(artifact)
    else:
        await _mark_retained(
            artifact,
            "membership_cleanup_active_after_expiry",
            status="failed",
        )


async def _cleanup_billing_audit_log(artifact: Mapping[str, Any]) -> None:
    await _mark_retained(
        artifact,
        "billing_log_append_only_observability_retained",
    )


async def _delete_trace_owned_course_enrollment(
    *,
    enrollment_id: str,
    learner_user_id: str,
    course_id: str,
    source: str = "teacher_manual_grant",
) -> bool:
    if not enrollment_id or not learner_user_id or not course_id:
        return True
    normalized_source = str(source or "").strip().lower()
    if normalized_source not in {"intro", "teacher_manual_grant"}:
        return False
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        from ..repositories import course_achievements

        await course_achievements.prepare_mutation(
            conn=conn, subject_ids=[learner_user_id], course_ids=[course_id],
        )
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                delete from app.course_enrollments
                 where id = %s::uuid
                   and user_id = %s::uuid
                   and course_id = %s::uuid
                   and source = %s::app.course_enrollment_source
                returning id
                """,
                (enrollment_id, learner_user_id, course_id, normalized_source),
            )
            deleted = await cur.fetchone()
            if deleted is None:
                await cur.execute(
                    """
                    select id
                      from app.course_enrollments
                     where id = %s::uuid
                       and user_id = %s::uuid
                       and course_id = %s::uuid
                     limit 1
                    """,
                    (enrollment_id, learner_user_id, course_id),
                )
                remaining = await cur.fetchone()
                await conn.commit()
                return remaining is None
        await conn.commit()
    return True


async def _trace_owned_course_enrollment_exists(
    *,
    enrollment_id: str,
    learner_user_id: str,
    course_id: str,
) -> bool:
    if not enrollment_id or not learner_user_id or not course_id:
        return False
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id
                  from app.course_enrollments
                 where id = %s::uuid
                   and user_id = %s::uuid
                   and course_id = %s::uuid
                 limit 1
                """,
                (enrollment_id, learner_user_id, course_id),
            )
            row = await cur.fetchone()
    return row is not None


async def _cleanup_enrollment(artifact: Mapping[str, Any]) -> None:
    metadata = artifact.get("artifact_metadata") or {}
    enrollment_id = str(artifact["artifact_ref"])
    learner_user_id = str(metadata.get("learner_user_id") or "").strip()
    course_id = str(metadata.get("course_id") or "").strip()
    source = str(metadata.get("source") or "intro").strip()
    enrollment_cleanup_ok = await _delete_trace_owned_course_enrollment(
        enrollment_id=enrollment_id,
        learner_user_id=learner_user_id,
        course_id=course_id,
        source=source,
    )
    if not enrollment_cleanup_ok:
        await _mark_retained(
            artifact,
            "trace_owned_learner_enrollment_cleanup_failed",
            status="failed",
        )
        return
    if await _trace_owned_course_enrollment_exists(
        enrollment_id=enrollment_id,
        learner_user_id=learner_user_id,
        course_id=course_id,
    ):
        await _mark_retained(
            artifact,
            "trace_owned_learner_enrollment_delete_not_verified",
            status="failed",
        )
    else:
        await _mark_verified_deleted(artifact)


async def _record_operator_authority_revoke_artifact(
    *,
    trace_run_id: str | UUID,
    authority_id: str,
    source_artifact_id: str,
    cleanup_order: int,
    artifact_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return await _record_artifact(
        trace_run_id=trace_run_id,
        artifact_type="operator_authority_revoke",
        artifact_ref=authority_id,
        cleanup_order=cleanup_order,
        artifact_metadata={
            "source_artifact_id": source_artifact_id,
            **(artifact_metadata or {}),
        },
        cleanup_status="verified_inactive",
    )


async def _cleanup_operator_authority_grant(
    artifact: Mapping[str, Any],
    *,
    actor_user_id: str,
) -> None:
    authority_id = str(artifact["artifact_ref"])
    authority = await e2e_trace_operator_service.revoke_operator_authority(
        authority_id=authority_id,
        actor_user_id=actor_user_id,
        reason="trace_cleanup",
    )
    if authority is None:
        authority = await e2e_trace_operator_service.read_operator_authority(
            authority_id,
        )
    if authority is None:
        await _mark_verified_deleted(artifact)
        return

    app_entry_cleanup = (
        await e2e_trace_operator_service.cleanup_synthetic_operator_app_entry(
            authority,
            reason="trace_cleanup",
        )
    )
    authority_inactive = (
        await e2e_trace_operator_service.verify_operator_authority_inactive(
            authority_id,
        )
    )
    if not authority_inactive:
        await _mark_retained(
            artifact,
            "operator_authority_revoke_not_verified",
            status="failed",
        )
        return
    if bool(authority.get("synthetic_identity")) and not bool(
        app_entry_cleanup.get("membership_expired")
    ):
        await _mark_retained(
            artifact,
            "operator_identity_retains_app_entry",
            status="failed",
        )
        return

    await _record_operator_authority_revoke_artifact(
        trace_run_id=artifact["trace_run_id"],
        authority_id=authority_id,
        source_artifact_id=str(artifact["id"]),
        cleanup_order=int(artifact["cleanup_order"]) - 1,
        artifact_metadata={"app_entry_cleanup": app_entry_cleanup},
    )
    await _mark_verified_inactive(artifact)


async def _cleanup_operator_authority_revoke(artifact: Mapping[str, Any]) -> None:
    if await e2e_trace_operator_service.verify_operator_authority_inactive(
        str(artifact["artifact_ref"]),
    ):
        await _mark_verified_inactive(artifact)
    else:
        await _mark_retained(
            artifact,
            "operator_authority_revoke_not_verified",
            status="failed",
        )


async def _cleanup_synthetic_user(
    artifact: Mapping[str, Any],
    *,
    trace_key: str,
) -> None:
    synthetic_user_id = str(artifact["artifact_ref"])
    if await models.get_user_by_id(synthetic_user_id) is None:
        await _mark_verified_deleted(artifact)
        return
    try:
        await models.delete_synthetic_trace_user(
            synthetic_user_id,
            should_soft_delete=False,
        )
    except SupabaseAuthError as exc:
        try:
            await models.disable_synthetic_trace_user(
                synthetic_user_id,
                trace_key=trace_key,
                reason=f"delete_failed:{exc.error_code or exc.status_code or type(exc).__name__}",
            )
        except SupabaseAuthError as disable_exc:
            disable_reason = (
                disable_exc.error_code
                or disable_exc.status_code
                or type(disable_exc).__name__
            )
            await _mark_retained(
                artifact,
                f"synthetic_user_delete_and_disable_failed:{disable_reason}",
                status="failed",
            )
            return
        await _mark_retained(
            artifact,
            "synthetic_user_delete_failed_disabled_instead",
        )
        return
    if await models.get_user_by_id(synthetic_user_id) is None:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(artifact, "synthetic_user_delete_not_verified")


async def _cleanup_lesson_media(artifact: Mapping[str, Any]) -> None:
    lesson_media_id = str(artifact["artifact_ref"])
    placement = await courses_repo.get_lesson_media_by_id_for_studio(lesson_media_id)
    if placement is None:
        await _mark_verified_deleted(artifact)
        return
    result = await media_cleanup.delete_lesson_media_placement_and_asset(
        lesson_id=str(placement["lesson_id"]),
        lesson_media_id=lesson_media_id,
        media_asset_id=str(placement["media_asset_id"]),
    )
    if result.get("deleted") is True:
        if (
            await courses_repo.get_lesson_media_by_id_for_studio(lesson_media_id)
            is None
        ):
            await _mark_verified_deleted(artifact)
        else:
            await _mark_retained(
                artifact,
                "lesson_media_delete_not_verified",
                status="failed",
            )
        return
    reason = str(result.get("reason") or "lesson_media_cleanup_blocked")
    if reason == "not_found":
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(artifact, reason)


async def _cleanup_media_asset(artifact: Mapping[str, Any]) -> None:
    media_asset_id = str(artifact["artifact_ref"])
    asset = await media_assets_repo.get_media_asset(media_asset_id)
    if asset is None:
        await _mark_verified_deleted(artifact)
        return
    if str(asset.get("state") or "").lower() == "processing":
        await _mark_retained(artifact, "media_asset_processing")
        return
    deleted = await media_cleanup.delete_media_asset_and_objects(
        media_id=media_asset_id
    )
    if deleted and await media_assets_repo.get_media_asset(media_asset_id) is None:
        await _mark_verified_deleted(artifact)
    else:
        await _mark_retained(artifact, "media_asset_cleanup_blocked_or_unverified")


async def _cleanup_storage_object(artifact: Mapping[str, Any]) -> None:
    await _mark_retained(
        artifact,
        "storage_object_cleanup_requires_media_cleanup_service_context",
        status="blocked",
    )


async def _verify_one_artifact_state(artifact: Mapping[str, Any]) -> None:
    artifact_type = str(artifact["artifact_type"])
    artifact_ref = str(artifact["artifact_ref"])
    if artifact_type == "lesson":
        if await courses_service.fetch_studio_lesson(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "enrollment":
        metadata = artifact.get("artifact_metadata") or {}
        learner_user_id = str(metadata.get("learner_user_id") or "").strip()
        course_id = str(metadata.get("course_id") or "").strip()
        if await _trace_owned_course_enrollment_exists(
            enrollment_id=artifact_ref,
            learner_user_id=learner_user_id,
            course_id=course_id,
        ):
            await _mark_retained(
                artifact,
                "trace_owned_learner_enrollment_retained",
                status="failed",
            )
        else:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "classroom":
        if await studio_classroom_service.classrooms_repo.get_classroom_by_id(
            artifact_ref
        ) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "gathering":
        if str(artifact.get("cleanup_status") or "") not in {
            "verified_inactive",
            "retained",
            "blocked",
        }:
            metadata = artifact.get("artifact_metadata") or {}
            teacher_id = str(metadata.get("owner_subject_id") or "").strip()
            if teacher_id:
                await _cleanup_gathering(artifact, teacher_id=teacher_id)
            else:
                await _mark_retained(
                    artifact,
                    "gathering_verification_missing_owner_subject_id",
                    status="failed",
                )
    elif artifact_type == "course":
        if await courses_service.fetch_studio_course(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "course_family":
        if await courses_repo.get_course_family(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "teacher_role_grant":
        if not await models.is_teacher_user(artifact_ref):
            await _mark_verified_deleted(artifact)
    elif artifact_type == "membership":
        metadata = artifact.get("artifact_metadata") or {}
        synthetic_user_id = str(metadata.get("user_id") or "").strip()
        if not synthetic_user_id:
            await _mark_retained(
                artifact,
                "membership_verification_missing_user_id",
                status="failed",
            )
        else:
            membership = await memberships_repo.get_membership(synthetic_user_id)
            if membership is None or not is_membership_row_active(membership):
                await _mark_verified_inactive(artifact)
            else:
                await _mark_retained(
                    artifact,
                    "membership_retains_app_entry",
                    status="failed",
                )
    elif artifact_type == "onboarding_completion":
        if await _subject_has_app_entry_eligibility(artifact_ref):
            await _mark_retained(
                artifact,
                "onboarding_completion_retains_app_entry",
                status="failed",
            )
        elif str(artifact.get("cleanup_status") or "") != "retained":
            await _mark_retained(
                artifact,
                "onboarding_completion_retained_without_app_entry",
            )
    elif artifact_type == "billing_audit_log":
        if str(artifact.get("cleanup_status") or "") != "retained":
            await _cleanup_billing_audit_log(artifact)
    elif artifact_type == "operator_authority_grant":
        if await e2e_trace_operator_service.verify_operator_authority_inactive(
            artifact_ref,
        ):
            await _mark_verified_inactive(artifact)
        else:
            await _mark_retained(
                artifact,
                "operator_authority_retains_trace_access",
                status="failed",
            )
    elif artifact_type == "operator_authority_revoke":
        await _cleanup_operator_authority_revoke(artifact)
    elif artifact_type == "synthetic_user":
        if await models.get_user_by_id(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "lesson_media":
        if await courses_repo.get_lesson_media_by_id_for_studio(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "media_asset":
        if await media_assets_repo.get_media_asset(artifact_ref) is None:
            await _mark_verified_deleted(artifact)
    elif artifact_type == "auth_subject":
        auth_subject = await auth_subjects_repo.get_auth_subject(artifact_ref)
        if auth_subject is None:
            await _mark_verified_deleted(artifact)
        elif await _subject_has_app_entry_eligibility(artifact_ref):
            await _mark_retained(
                artifact,
                "auth_subject_retains_app_entry",
                status="failed",
            )
        elif str(artifact.get("cleanup_status") or "") not in {"blocked", "retained"}:
            await _mark_retained(
                artifact,
                "missing_canonical_auth_subject_delete_path_app_entry_removed",
                status="blocked",
            )
    elif artifact_type == "storage_object":
        if str(artifact.get("cleanup_status") or "") not in {"blocked", "retained"}:
            await _cleanup_storage_object(artifact)


async def _cleanup_one_artifact(
    artifact: Mapping[str, Any],
    *,
    trace_key: str,
    synthetic_user_id: str,
    actor_user_id: str,
) -> None:
    if str(artifact.get("cleanup_status") or "") in _FINAL_ARTIFACT_STATUSES:
        return
    await _mark_cleanup_started(artifact)
    artifact_type = str(artifact["artifact_type"])
    if artifact_type == "operator_authority_grant":
        await _cleanup_operator_authority_grant(
            artifact,
            actor_user_id=actor_user_id,
        )
    elif artifact_type == "operator_authority_revoke":
        await _cleanup_operator_authority_revoke(artifact)
    elif artifact_type == "lesson":
        await _cleanup_lesson(artifact, teacher_id=synthetic_user_id)
    elif artifact_type == "enrollment":
        await _cleanup_enrollment(artifact)
    elif artifact_type == "classroom":
        await _cleanup_classroom(artifact, teacher_id=synthetic_user_id)
    elif artifact_type == "gathering":
        await _cleanup_gathering(artifact, teacher_id=synthetic_user_id)
    elif artifact_type == "course":
        await _cleanup_course(artifact, teacher_id=synthetic_user_id)
    elif artifact_type == "course_family":
        await _cleanup_course_family(artifact, teacher_id=synthetic_user_id)
    elif artifact_type == "teacher_role_grant":
        await _cleanup_teacher_role_grant(artifact, actor_user_id=actor_user_id)
    elif artifact_type == "membership":
        await _cleanup_membership(artifact)
    elif artifact_type == "onboarding_completion":
        await _cleanup_onboarding_completion(artifact)
    elif artifact_type == "billing_audit_log":
        await _cleanup_billing_audit_log(artifact)
    elif artifact_type == "auth_subject":
        await _cleanup_auth_subject(artifact)
    elif artifact_type == "synthetic_user":
        await _cleanup_synthetic_user(artifact, trace_key=trace_key)
    elif artifact_type == "lesson_media":
        await _cleanup_lesson_media(artifact)
    elif artifact_type == "media_asset":
        await _cleanup_media_asset(artifact)
    elif artifact_type == "storage_object":
        await _cleanup_storage_object(artifact)
    else:
        await _mark_retained(artifact, "unsupported_artifact_type", status="blocked")


async def _summarize_cleanup(trace_id: str | UUID) -> dict[str, Any]:
    status = await _status_or_404(trace_id)
    artifacts = list(status.get("artifacts") or [])
    cleanup_statuses = {str(item.get("cleanup_status") or "") for item in artifacts}
    if "failed" in cleanup_statuses:
        run_status = "cleanup_failed"
        retained_reason = "one_or_more_artifacts_failed_cleanup"
    elif cleanup_statuses.intersection({"retained", "blocked"}):
        run_status = "cleanup_retained"
        retained_reason = "one_or_more_artifacts_retained_or_blocked"
    elif cleanup_statuses and cleanup_statuses.issubset(
        {"verified_deleted", "verified_inactive", "not_applicable"}
    ):
        run_status = "cleanup_verified"
        retained_reason = None
    else:
        run_status = "cleanup_in_progress"
        retained_reason = None

    await trace_repo.update_trace_run_status(
        trace_id,
        status=run_status,
        retained_reason=retained_reason,
        cleanup_finished=run_status != "cleanup_in_progress",
        verified=run_status == "cleanup_verified",
    )
    return await _status_or_404(trace_id)


async def cleanup_trace_context(
    trace_id: str | UUID,
    *,
    actor_user_id: str,
) -> dict[str, Any]:
    run = await trace_repo.get_trace_run(trace_id)
    if run is None:
        raise TraceNotFoundError("trace_not_found")
    synthetic_user_id = str(run.get("synthetic_user_id") or "").strip()
    if not synthetic_user_id:
        await trace_repo.update_trace_run_status(
            trace_id,
            status="cleanup_failed",
            failure_reason="missing_synthetic_user_id",
            cleanup_started=True,
            cleanup_finished=True,
        )
        return await _status_or_404(trace_id)

    await trace_repo.update_trace_run_status(
        trace_id,
        status="cleanup_in_progress",
        cleanup_started=True,
    )
    artifacts = await trace_repo.list_trace_artifacts_for_cleanup(trace_id)
    for artifact in artifacts:
        await _cleanup_one_artifact(
            artifact,
            trace_key=str(run["trace_key"]),
            synthetic_user_id=synthetic_user_id,
            actor_user_id=actor_user_id,
        )
    return await _summarize_cleanup(trace_id)


async def verify_cleanup(trace_id: str | UUID) -> dict[str, Any]:
    status = await _status_or_404(trace_id)
    for artifact in list(status.get("artifacts") or []):
        await _verify_one_artifact_state(artifact)
    return await _summarize_cleanup(trace_id)
