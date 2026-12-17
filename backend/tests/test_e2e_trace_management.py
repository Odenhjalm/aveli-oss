from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from app import auth, models, permissions, schemas
from app.main import app
from app.services import e2e_trace_operator_service, e2e_trace_service

pytestmark = pytest.mark.anyio("asyncio")


def _now() -> datetime:
    return datetime(2035, 5, 12, 12, 0, tzinfo=timezone.utc)


def _run_row(
    *,
    trace_id: UUID | None = None,
    trace_key: str = "trace-unit",
    status: str = "context_ready",
    synthetic_user_id: UUID | None = None,
    artifacts: list[dict] | None = None,
) -> dict:
    return {
        "id": trace_id or uuid4(),
        "trace_key": trace_key,
        "trace_owner": "ops-test",
        "environment": "local",
        "status": status,
        "requested_by_user_id": uuid4(),
        "synthetic_user_id": synthetic_user_id,
        "synthetic_email": "trace-unit@example.test",
        "cleanup_started_at": None,
        "cleanup_finished_at": None,
        "verified_at": None,
        "failure_reason": None,
        "retained_reason": None,
        "created_at": _now(),
        "updated_at": _now(),
        "artifacts": artifacts or [],
    }


def _artifact_row(
    *,
    trace_id: UUID,
    artifact_type: str,
    artifact_ref: str | UUID | None = None,
    cleanup_order: int,
    cleanup_status: str = "pending",
    retained_reason: str | None = None,
    artifact_metadata: dict | None = None,
) -> dict:
    ref = str(artifact_ref or uuid4())
    return {
        "id": uuid4(),
        "trace_run_id": trace_id,
        "artifact_type": artifact_type,
        "artifact_ref": ref,
        "artifact_uuid": UUID(ref) if _is_uuid(ref) else None,
        "artifact_metadata": artifact_metadata or {},
        "cleanup_status": cleanup_status,
        "cleanup_order": cleanup_order,
        "cleanup_started_at": None,
        "cleanup_finished_at": None,
        "verified_at": None,
        "failure_reason": None,
        "retained_reason": retained_reason,
        "created_at": _now(),
        "updated_at": _now(),
    }


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


async def test_admin_ops_trace_routes_require_admin(async_client):
    response = await async_client.post(
        "/admin/ops/e2e-traces",
        json={"trace_owner": "ops-test"},
    )

    assert response.status_code in {401, 403}


async def test_admin_ops_trace_create_route_is_admin_gated_happy_path(
    async_client,
    monkeypatch,
):
    admin_id = str(uuid4())
    trace_id = uuid4()
    synthetic_user_id = uuid4()
    artifacts = [
        _artifact_row(
            trace_id=trace_id,
            artifact_type="synthetic_user",
            artifact_ref=synthetic_user_id,
            cleanup_order=10,
        )
    ]

    async def fake_create_trace_context(
        request, *, actor_user_id, operator_authority_id=None
    ):
        assert actor_user_id == admin_id
        assert operator_authority_id is None
        assert request.trace_owner == "ops-test"
        row = _run_row(
            trace_id=trace_id,
            synthetic_user_id=synthetic_user_id,
            artifacts=artifacts,
        )
        row["synthetic_password_once"] = "Secret-Once-Aa1"
        row["learner_synthetic_user_id"] = uuid4()
        row["learner_synthetic_email"] = "trace-learner@example.test"
        row["learner_synthetic_password_once"] = "Learner-Secret-Once-Aa1"
        return row

    monkeypatch.setattr(
        e2e_trace_service,
        "create_trace_context",
        fake_create_trace_context,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin_ops] = lambda: {
        "id": admin_id,
        "_admin_ops_authority": {"kind": "admin"},
    }
    try:
        response = await async_client.post(
            "/admin/ops/e2e-traces",
            json={"trace_owner": "ops-test"},
        )
    finally:
        app.dependency_overrides.pop(permissions.require_admin_ops, None)

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["id"] == str(trace_id)
    assert payload["synthetic_user_id"] == str(synthetic_user_id)
    assert payload["synthetic_password_once"] == "Secret-Once-Aa1"
    assert [item["artifact_type"] for item in payload["artifacts"]] == [
        "synthetic_user"
    ]


async def test_local_sandbox_trace_route_uses_synthetic_operator_without_admin(
    async_client,
    monkeypatch,
):
    trace_id = uuid4()
    operator_id = str(uuid4())
    authority_id = str(uuid4())
    teacher_id = uuid4()
    learner_id = uuid4()
    calls: list[tuple[str, tuple[str, ...]]] = []

    async def fake_create_temporary_trace_operator(**kwargs):
        calls.append(
            (
                "create_temporary_trace_operator",
                (
                    kwargs["trace_owner"],
                    kwargs["environment"],
                    str(kwargs["granted_by_user_id"]),
                ),
            )
        )
        assert kwargs["trace_owner"] == "pr7-two-party-browser-acceptance"
        assert kwargs["environment"] == "local"
        assert kwargs["granted_by_user_id"] is None
        assert kwargs["allow_self_granted_authority"] is True
        return {
            "authority": {
                "id": authority_id,
                "user_id": operator_id,
                "trace_owner": kwargs["trace_owner"],
                "environment": kwargs["environment"],
            },
            "synthetic_user_id": operator_id,
            "synthetic_email": "trace-operator@example.test",
            "synthetic_password_once": "operator-password",
        }

    async def fake_create_trace_context(
        request, *, actor_user_id, operator_authority_id=None
    ):
        calls.append(
            (
                "create_trace_context",
                (request.trace_owner, actor_user_id, str(operator_authority_id)),
            )
        )
        assert actor_user_id == operator_id
        assert str(operator_authority_id) == authority_id
        row = _run_row(
            trace_id=trace_id,
            synthetic_user_id=teacher_id,
            artifacts=[
                _artifact_row(
                    trace_id=trace_id,
                    artifact_type="operator_authority_grant",
                    artifact_ref=authority_id,
                    cleanup_order=5,
                    artifact_metadata={
                        "operator_user_id": operator_id,
                        "synthetic_identity": True,
                    },
                )
            ],
        )
        row["requested_by_user_id"] = UUID(operator_id)
        row["synthetic_password_once"] = "teacher-password"
        row["learner_synthetic_user_id"] = learner_id
        row["learner_synthetic_email"] = "trace-learner@example.test"
        row["learner_synthetic_password_once"] = "learner-password"
        return row

    monkeypatch.setattr(
        e2e_trace_operator_service,
        "create_temporary_trace_operator",
        fake_create_temporary_trace_operator,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service,
        "create_trace_context",
        fake_create_trace_context,
        raising=True,
    )

    response = await async_client.post(
        "/admin/ops/local-sandbox/e2e-traces",
        json={
            "trace_owner": "pr7-two-party-browser-acceptance",
            "environment": "local",
            "trace_key": "pr7-local-sandbox",
        },
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["id"] == str(trace_id)
    assert payload["requested_by_user_id"] == operator_id
    assert payload["synthetic_user_id"] == str(teacher_id)
    assert payload["learner_synthetic_user_id"] == str(learner_id)
    assert payload["synthetic_password_once"] == "teacher-password"
    assert calls == [
        (
            "create_temporary_trace_operator",
            ("pr7-two-party-browser-acceptance", "local", "None"),
        ),
        (
            "create_trace_context",
            ("pr7-two-party-browser-acceptance", operator_id, authority_id),
        ),
    ]


async def test_local_sandbox_trace_route_rejects_nonlocal_environment(async_client):
    response = await async_client.post(
        "/admin/ops/local-sandbox/e2e-traces",
        json={
            "trace_owner": "pr7-two-party-browser-acceptance",
            "environment": "production",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "local_sandbox_trace_environment_required"


async def test_local_sandbox_cleanup_uses_trace_cleanup_owner(
    async_client,
    monkeypatch,
):
    trace_id = uuid4()
    operator_id = uuid4()
    calls: list[tuple[str, str]] = []

    async def fake_read_trace_status(requested_trace_id):
        calls.append(("read_trace_status", str(requested_trace_id)))
        row = _run_row(trace_id=trace_id)
        row["requested_by_user_id"] = operator_id
        return row

    async def fake_cleanup_trace_context(requested_trace_id, *, actor_user_id):
        calls.append(("cleanup_trace_context", actor_user_id))
        assert requested_trace_id == trace_id
        assert actor_user_id == str(operator_id)
        return _run_row(trace_id=trace_id, status="cleanup_verified")

    monkeypatch.setattr(
        e2e_trace_service,
        "read_trace_status",
        fake_read_trace_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service,
        "cleanup_trace_context",
        fake_cleanup_trace_context,
        raising=True,
    )

    response = await async_client.post(
        f"/admin/ops/local-sandbox/e2e-traces/{trace_id}/cleanup"
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cleanup_verified"
    assert calls == [
        ("read_trace_status", str(trace_id)),
        ("cleanup_trace_context", str(operator_id)),
    ]


async def test_local_sandbox_cleanup_requires_cleanup_owner(
    async_client,
    monkeypatch,
):
    trace_id = uuid4()

    async def fake_read_trace_status(_requested_trace_id):
        row = _run_row(trace_id=trace_id)
        row["requested_by_user_id"] = None
        return row

    monkeypatch.setattr(
        e2e_trace_service,
        "read_trace_status",
        fake_read_trace_status,
        raising=True,
    )

    response = await async_client.post(
        f"/admin/ops/local-sandbox/e2e-traces/{trace_id}/cleanup"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "trace_cleanup_owner_missing"


async def test_synthetic_trace_user_projects_canonical_identity_before_profile(
    monkeypatch,
):
    user_id = str(uuid4())
    call_order: list[tuple[str, tuple[object, ...]]] = []

    async def fake_create_admin_user(**kwargs):
        call_order.append(("create_admin_user", (kwargs["email"],)))
        assert kwargs["email_confirm"] is True
        assert kwargs["user_metadata"]["display_name"] == "Trace Teacher"
        assert kwargs["user_metadata"]["aveli_trace_key"] == "trace-unit"
        assert kwargs["user_metadata"]["aveli_trace_owner"] == "ops-test"
        assert kwargs["app_metadata"]["aveli_synthetic_e2e"] is True
        assert kwargs["app_metadata"]["aveli_trace_key"] == "trace-unit"
        return SimpleNamespace(user_id=user_id, email=kwargs["email"])

    async def fake_ensure_local_auth_user_projection(**kwargs):
        call_order.append(
            (
                "ensure_local_auth_user_projection",
                (kwargs["user_id"], kwargs["email"]),
            )
        )

    async def fake_repo_create_user(**kwargs):
        assert call_order[-1] == (
            "ensure_local_auth_user_projection",
            (user_id, kwargs["email"]),
        )
        call_order.append(
            (
                "repo_create_user",
                (kwargs["user_id"], kwargs["email"], kwargs["display_name"]),
            )
        )
        return {"user": {"id": kwargs["user_id"]}}

    monkeypatch.setattr(
        models.supabase_auth,
        "create_admin_user",
        fake_create_admin_user,
        raising=True,
    )
    monkeypatch.setattr(
        models,
        "_ensure_local_auth_user_projection",
        fake_ensure_local_auth_user_projection,
        raising=True,
    )
    monkeypatch.setattr(
        models,
        "repo_create_user",
        fake_repo_create_user,
        raising=True,
    )

    result = await models.create_synthetic_trace_user(
        email="person-9f153d7e@example.invalid",
        password="Trace-Teacher-Aa1",
        display_name="Trace Teacher",
        trace_key="trace-unit",
        trace_owner="ops-test",
    )

    assert result == user_id
    assert call_order == [
        ("create_admin_user", ("person-9f153d7e@example.invalid",)),
        (
            "ensure_local_auth_user_projection",
            (user_id, "person-9f153d7e@example.invalid"),
        ),
        (
            "repo_create_user",
            (user_id, "person-9f153d7e@example.invalid", "Trace Teacher"),
        ),
    ]


async def test_create_trace_context_records_exact_artifacts_and_canonical_role_flow(
    monkeypatch,
):
    trace_id = uuid4()
    admin_id = str(uuid4())
    synthetic_user_id = str(uuid4())
    learner_user_id = str(uuid4())
    family_id = str(uuid4())
    course_id = str(uuid4())
    lesson_id = str(uuid4())
    classroom_id = str(uuid4())
    gathering_id = str(uuid4())
    membership_id = str(uuid4())
    learner_membership_id = str(uuid4())
    learner_enrollment_id = str(uuid4())
    artifacts: list[dict] = []
    calls: list[tuple[str, tuple[str, ...]]] = []
    synthetic_user_ids = [synthetic_user_id, learner_user_id]
    canonical_identity_ready: set[str] = set()

    async def fake_create_trace_run(**kwargs):
        assert kwargs["requested_by_user_id"] == admin_id
        return _run_row(trace_id=trace_id, trace_key=kwargs["trace_key"])

    async def fake_set_trace_synthetic_identity(**kwargs):
        calls.append(("set_synthetic_identity", (str(kwargs["synthetic_user_id"]),)))
        return _run_row(
            trace_id=trace_id,
            trace_key="trace-unit",
            synthetic_user_id=UUID(str(kwargs["synthetic_user_id"])),
        )

    async def fake_record_artifact(**kwargs):
        row = _artifact_row(
            trace_id=trace_id,
            artifact_type=kwargs["artifact_type"],
            artifact_ref=kwargs["artifact_ref"],
            cleanup_order=kwargs["cleanup_order"],
            cleanup_status=kwargs.get("cleanup_status", "pending"),
            retained_reason=kwargs.get("retained_reason"),
            artifact_metadata=kwargs.get("artifact_metadata"),
        )
        artifacts.append(row)
        return row

    async def fake_update_trace_run_status(trace_run_id, **kwargs):
        calls.append(("update_trace_run_status", (str(trace_run_id), kwargs["status"])))
        return _run_row(trace_id=trace_id, status=kwargs["status"])

    async def fake_get_trace_status(trace_run_id):
        row = _run_row(
            trace_id=UUID(str(trace_run_id)),
            synthetic_user_id=UUID(synthetic_user_id),
            artifacts=artifacts,
        )
        row["learner_synthetic_user_id"] = UUID(learner_user_id)
        row["learner_synthetic_email"] = "trace-learner@example.test"
        return row

    async def fake_create_synthetic_trace_user(**kwargs):
        calls.append(("create_synthetic_trace_user", (kwargs["email"],)))
        assert kwargs["email"].endswith("@trace.example.invalid")
        assert kwargs["trace_owner"] == "ops-test"
        next_user_id = synthetic_user_ids.pop(0)
        canonical_identity_ready.add(next_user_id)
        return next_user_id

    async def fake_grant_teacher_role(target_user_id, actor_user_id):
        assert target_user_id in canonical_identity_ready
        calls.append(("grant_teacher_role", (target_user_id, actor_user_id)))
        return {"user_id": target_user_id, "role": "teacher"}

    async def fake_get_auth_subject(user_id):
        assert user_id in {synthetic_user_id, learner_user_id}
        return {
            "user_id": user_id,
            "email": "trace-unit@example.test",
            "onboarding_state": "incomplete",
            "role": "learner",
        }

    async def fake_mark_create_profile_step_complete(user_id):
        calls.append(("mark_create_profile_step_complete", (str(user_id),)))
        return {
            "user_id": str(user_id),
            "email": "trace-unit@example.test",
            "onboarding_state": "welcome_pending",
            "role": "learner",
        }

    async def fake_mark_onboarding_complete(user_id):
        calls.append(("mark_onboarding_complete", (str(user_id),)))
        return {
            "user_id": str(user_id),
            "email": "trace-unit@example.test",
            "onboarding_state": "completed",
            "role": "learner",
        }

    async def fake_grant_non_purchase_membership(**kwargs):
        calls.append(
            (
                "grant_non_purchase_membership",
                (
                    kwargs["user_id"],
                    kwargs["source"],
                    kwargs["audit_step"],
                ),
            )
        )
        assert kwargs["user_id"] in {synthetic_user_id, learner_user_id}
        assert kwargs["source"] == "coupon"
        assert kwargs["expires_at"] > kwargs["effective_at"]
        assert kwargs["audit_info"]["trace_run_id"] == str(trace_id)
        next_membership_id = (
            membership_id
            if kwargs["user_id"] == synthetic_user_id
            else learner_membership_id
        )
        return {
            "membership_id": next_membership_id,
            "user_id": kwargs["user_id"],
            "status": "active",
            "source": "coupon",
            "effective_at": kwargs["effective_at"],
            "expires_at": kwargs["expires_at"],
        }

    async def fake_create_course_family(**kwargs):
        calls.append(("create_course_family", (kwargs["teacher_id"],)))
        return {"id": family_id}

    async def fake_create_course(payload, *, teacher_id):
        assert payload["required_enrollment_source"] == "intro"
        calls.append(("create_course", (teacher_id, str(payload["course_group_id"]))))
        return {"id": course_id}

    async def fake_create_lesson_structure(course, **kwargs):
        calls.append(("create_lesson_structure", (course, kwargs["teacher_id"])))
        return {"id": lesson_id}

    async def fake_read_studio_lesson_content(lesson, *, teacher_id):
        calls.append(("read_studio_lesson_content", (lesson, teacher_id)))
        assert lesson == lesson_id
        assert teacher_id == synthetic_user_id
        return {
            "body": {
                "lesson_id": lesson_id,
                "content_document": {
                    "schema_version": "lesson_document_v1",
                    "blocks": [],
                },
            },
            "etag": '"trace-empty-etag"',
        }

    async def fake_update_lesson_content(
        lesson,
        *,
        content_document,
        if_match,
        teacher_id,
    ):
        calls.append(
            (
                "update_lesson_content",
                (
                    lesson,
                    teacher_id,
                    if_match,
                    content_document["schema_version"],
                ),
            )
        )
        assert lesson == lesson_id
        assert teacher_id == synthetic_user_id
        assert if_match == '"trace-empty-etag"'
        assert content_document["blocks"]
        return {"body": {"lesson_id": lesson_id, "content_document": content_document}}

    async def fake_publish_course(course, *, teacher_id, request_id):
        calls.append(("publish_course", (course, teacher_id, request_id)))
        assert course == course_id
        assert teacher_id == synthetic_user_id
        assert request_id.startswith(f"e2e-trace:{trace_id}:")
        return {
            "id": course_id,
            "visibility": "public",
            "required_enrollment_source": "intro",
        }

    async def fake_create_classroom(payload, *, teacher_id):
        calls.append(
            (
                "create_classroom",
                (
                    teacher_id,
                    str(payload.course_group_id),
                    str(payload.course_id),
                    str(payload.lesson_id),
                    payload.classroom_status,
                ),
            )
        )
        assert teacher_id == synthetic_user_id
        assert str(payload.course_group_id) == family_id
        assert str(payload.course_id) == course_id
        assert str(payload.lesson_id) == lesson_id
        return schemas.StudioClassroomCreateResponse(
            classroom=schemas.StudioClassroomResponse(
                classroom_id=UUID(classroom_id),
                course_group_id=UUID(family_id),
                course_id=UUID(course_id),
                lesson_id=UUID(lesson_id),
                classroom_status="active",
            )
        )

    async def fake_create_gathering(classroom, payload, *, teacher_id):
        calls.append(
            (
                "create_gathering",
                (
                    classroom,
                    teacher_id,
                    payload.title,
                    str(payload.starts_at.tzinfo),
                    str(payload.duration_minutes),
                ),
            )
        )
        assert classroom == classroom_id
        assert teacher_id == synthetic_user_id
        assert payload.title == "E2E Trace Gathering trace-unit"
        assert payload.description == "Trace-owned PR.7 acceptance gathering"
        assert payload.duration_minutes == 45
        return schemas.StudioClassroomGatheringMutationResponse(
            classroom=schemas.StudioClassroomResponse(
                classroom_id=UUID(classroom_id),
                course_group_id=UUID(family_id),
                course_id=UUID(course_id),
                lesson_id=UUID(lesson_id),
                classroom_status="active",
            ),
            gathering=schemas.ClassroomGatheringSummary(
                gathering_id=UUID(gathering_id),
                classroom_id=UUID(classroom_id),
                title=payload.title,
                description=payload.description,
                starts_at=payload.starts_at,
                ends_at=payload.starts_at + timedelta(minutes=payload.duration_minutes),
                duration_minutes=payload.duration_minutes,
                gathering_status="scheduled",
            ),
        )

    async def fake_create_trace_intro_enrollment(**kwargs):
        calls.append(
            (
                "create_trace_intro_enrollment",
                (
                    kwargs["learner_user_id"],
                    kwargs["course_id"],
                ),
            )
        )
        assert kwargs["learner_user_id"] == learner_user_id
        assert kwargs["course_id"] == course_id
        return {
            "enrollment_id": learner_enrollment_id,
            "user_id": learner_user_id,
            "course_id": course_id,
            "source": "intro",
        }

    async def fake_resolve_audience(gathering, payload, *, teacher_id):
        calls.append(
            (
                "resolve_audience",
                (
                    gathering,
                    payload.request_id,
                    teacher_id,
                ),
            )
        )
        assert gathering == gathering_id
        assert (
            payload.request_id
            == f"e2e-trace:{trace_id}:resolve-gathering-audience"
        )
        assert teacher_id == synthetic_user_id
        audience_definition_id = uuid4()
        return schemas.StudioAudienceResolutionMutationResponse(
            audience_resolution=schemas.GatheringAudienceResolutionSummary(
                resolution_id=uuid4(),
                gathering_id=UUID(gathering_id),
                audience_definition_id=audience_definition_id,
                resolution_status="current",
                audience_type="specific_classrooms",
                criteria_fingerprint="0" * 64,
                input_fingerprint="1" * 64,
                request_id=payload.request_id,
                request_fingerprint="2" * 64,
                eligible_classroom_count=1,
                eligible_learner_count=1,
                resolved_by_subject_id=UUID(synthetic_user_id),
                resolved_at=_now(),
                eligible_classrooms=[
                    schemas.GatheringEligibleClassroomSummary(
                        eligibility_id=uuid4(),
                        gathering_id=UUID(gathering_id),
                        audience_definition_id=audience_definition_id,
                        classroom_id=UUID(classroom_id),
                        eligibility_state="eligible",
                        reason_code="specific_classroom_selected",
                        source_authority="classroom_authority",
                        source_snapshot={},
                        created_at=_now(),
                    )
                ],
                eligible_learners=[
                    schemas.GatheringEligibleLearnerSummary(
                        eligibility_id=uuid4(),
                        gathering_id=UUID(gathering_id),
                        audience_definition_id=audience_definition_id,
                        learner_subject_id=UUID(learner_user_id),
                        eligibility_state="eligible",
                        reason_code="specific_classroom_enrollment",
                        source_authority="enrollment_authority+classroom_authority",
                        source_snapshot={"classroom_scope": [classroom_id]},
                        created_at=_now(),
                    )
                ],
            )
        )

    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "create_trace_run",
        fake_create_trace_run,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "set_trace_synthetic_identity",
        fake_set_trace_synthetic_identity,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "record_artifact",
        fake_record_artifact,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "update_trace_run_status",
        fake_update_trace_run_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "get_trace_status",
        fake_get_trace_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.models,
        "create_synthetic_trace_user",
        fake_create_synthetic_trace_user,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.models,
        "grant_teacher_role",
        fake_grant_teacher_role,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.auth_subjects_repo,
        "get_auth_subject",
        fake_get_auth_subject,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.auth_subjects_repo,
        "mark_create_profile_step_complete",
        fake_mark_create_profile_step_complete,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.auth_subjects_repo,
        "mark_onboarding_complete",
        fake_mark_onboarding_complete,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.membership_grant_service,
        "grant_non_purchase_membership",
        fake_grant_non_purchase_membership,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "create_course_family",
        fake_create_course_family,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "create_course",
        fake_create_course,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "create_lesson_structure",
        fake_create_lesson_structure,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "read_studio_lesson_content",
        fake_read_studio_lesson_content,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "update_lesson_content",
        fake_update_lesson_content,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "publish_course",
        fake_publish_course,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.studio_classroom_service,
        "create_classroom",
        fake_create_classroom,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.studio_classroom_service,
        "create_gathering",
        fake_create_gathering,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service,
        "_create_trace_intro_enrollment",
        fake_create_trace_intro_enrollment,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.audience_resolution_service,
        "resolve_audience",
        fake_resolve_audience,
        raising=True,
    )

    result = await e2e_trace_service.create_trace_context(
        schemas.E2ETraceCreateRequest(
            trace_owner="ops-test",
            trace_key="trace-unit",
            environment="local",
        ),
        actor_user_id=admin_id,
    )

    assert result["synthetic_password_once"]
    assert result["learner_synthetic_password_once"]
    assert str(result["learner_synthetic_user_id"]) == learner_user_id
    assert [artifact["artifact_type"] for artifact in artifacts] == [
        "synthetic_user",
        "auth_subject",
        "onboarding_completion",
        "membership",
        "billing_audit_log",
        "teacher_role_grant",
        "synthetic_user",
        "auth_subject",
        "onboarding_completion",
        "membership",
        "billing_audit_log",
        "course_family",
        "course",
        "lesson",
        "classroom",
        "gathering",
        "enrollment",
    ]
    assert artifacts[2]["artifact_metadata"]["current_onboarding_state"] == "completed"
    membership_artifact = artifacts[3]
    assert membership_artifact["artifact_ref"] == membership_id
    assert membership_artifact["artifact_metadata"]["user_id"] == synthetic_user_id
    learner_membership_artifact = artifacts[9]
    assert learner_membership_artifact["artifact_ref"] == learner_membership_id
    assert learner_membership_artifact["artifact_metadata"]["user_id"] == learner_user_id
    assert learner_membership_artifact["artifact_metadata"]["acceptance_role"] == "learner"
    assert artifacts[4]["cleanup_status"] == "retained"
    assert artifacts[4]["retained_reason"] == "billing_log_append_only_observability_retained"
    lesson_artifact = artifacts[-4]
    assert lesson_artifact["artifact_ref"] == lesson_id
    assert lesson_artifact["cleanup_order"] == 50
    assert lesson_artifact["artifact_metadata"] == {
        "course_id": course_id,
        "owner_subject_id": synthetic_user_id,
    }
    classroom_artifact = artifacts[-3]
    assert classroom_artifact["artifact_ref"] == classroom_id
    assert classroom_artifact["cleanup_order"] == 60
    assert classroom_artifact["artifact_metadata"] == {
        "course_group_id": family_id,
        "course_id": course_id,
        "lesson_id": lesson_id,
        "owner_subject_id": synthetic_user_id,
        "acceptance_resource": "synthetic_classroom",
    }
    gathering_artifact = artifacts[-2]
    assert gathering_artifact["artifact_ref"] == gathering_id
    assert gathering_artifact["cleanup_order"] == 65
    assert gathering_artifact["artifact_metadata"]["classroom_id"] == classroom_id
    assert gathering_artifact["artifact_metadata"]["course_group_id"] == family_id
    assert gathering_artifact["artifact_metadata"]["course_id"] == course_id
    assert gathering_artifact["artifact_metadata"]["lesson_id"] == lesson_id
    assert gathering_artifact["artifact_metadata"]["owner_subject_id"] == synthetic_user_id
    assert gathering_artifact["artifact_metadata"]["acceptance_resource"] == "synthetic_gathering"
    enrollment_artifact = artifacts[-1]
    assert enrollment_artifact["artifact_ref"] == learner_enrollment_id
    assert artifacts[-1]["artifact_metadata"]["classroom_id"] == classroom_id
    assert artifacts[-1]["artifact_metadata"]["learner_user_id"] == learner_user_id
    assert artifacts[-1]["artifact_metadata"]["course_id"] == course_id
    assert artifacts[-1]["artifact_metadata"]["source"] == "intro"
    assert (
        artifacts[-1]["artifact_metadata"]["acceptance_resource"]
        == "synthetic_enrollment"
    )
    assert (
        "mark_create_profile_step_complete",
        (synthetic_user_id,),
    ) in calls
    assert ("mark_onboarding_complete", (synthetic_user_id,)) in calls
    assert ("mark_onboarding_complete", (learner_user_id,)) in calls
    synthetic_identity_calls = [
        call for call in calls if call[0] == "create_synthetic_trace_user"
    ]
    assert len(synthetic_identity_calls) == 2
    assert all(
        call[1][0].endswith("@trace.example.invalid")
        for call in synthetic_identity_calls
    )
    assert (
        "grant_non_purchase_membership",
        (
            synthetic_user_id,
            "coupon",
            "e2e_trace_membership_grant_applied",
        ),
    ) in calls
    assert (
        "grant_non_purchase_membership",
        (
            learner_user_id,
            "coupon",
            "e2e_trace_membership_grant_applied",
        ),
    ) in calls
    assert ("grant_teacher_role", (synthetic_user_id, admin_id)) in calls
    assert ("create_course", (synthetic_user_id, family_id)) in calls
    assert ("create_lesson_structure", (course_id, synthetic_user_id)) in calls
    assert ("read_studio_lesson_content", (lesson_id, synthetic_user_id)) in calls
    assert (
        "update_lesson_content",
        (
            lesson_id,
            synthetic_user_id,
            '"trace-empty-etag"',
            "lesson_document_v1",
        ),
    ) in calls
    assert (
        "publish_course",
        (
            course_id,
            synthetic_user_id,
            f"e2e-trace:{trace_id}:publish-course",
        ),
    ) in calls
    assert (
        "create_classroom",
        (synthetic_user_id, family_id, course_id, lesson_id, "active"),
    ) in calls
    assert (
        "create_gathering",
        (
            classroom_id,
            synthetic_user_id,
            "E2E Trace Gathering trace-unit",
            "UTC",
            "45",
        ),
    ) in calls
    assert (
        "create_trace_intro_enrollment",
        (learner_user_id, course_id),
    ) in calls
    assert (
        "resolve_audience",
        (
            gathering_id,
            f"e2e-trace:{trace_id}:resolve-gathering-audience",
            synthetic_user_id,
        ),
    ) in calls
    assert calls.index(
        ("create_trace_intro_enrollment", (learner_user_id, course_id))
    ) < calls.index(
        (
            "resolve_audience",
            (
                gathering_id,
                f"e2e-trace:{trace_id}:resolve-gathering-audience",
                synthetic_user_id,
            ),
        )
    )


async def test_cleanup_runs_reverse_order_and_reports_retained_artifacts(monkeypatch):
    trace_id = uuid4()
    synthetic_user_id = uuid4()
    artifacts = [
        _artifact_row(
            trace_id=trace_id,
            artifact_type="classroom",
            cleanup_order=60,
            cleanup_status="pending",
        ),
        _artifact_row(
            trace_id=trace_id,
            artifact_type="lesson",
            cleanup_order=50,
            cleanup_status="pending",
        ),
        _artifact_row(
            trace_id=trace_id,
            artifact_type="course",
            cleanup_order=40,
            cleanup_status="pending",
        ),
        _artifact_row(
            trace_id=trace_id,
            artifact_type="auth_subject",
            artifact_ref=synthetic_user_id,
            cleanup_order=12,
            cleanup_status="pending",
        ),
    ]
    cleanup_order: list[str] = []
    artifact_status_by_id = {str(item["id"]): item for item in artifacts}
    run_statuses: list[str] = []

    async def fake_get_trace_run(trace_run_id):
        assert str(trace_run_id) == str(trace_id)
        return _run_row(
            trace_id=trace_id,
            synthetic_user_id=synthetic_user_id,
            artifacts=artifacts,
        )

    async def fake_list_trace_artifacts_for_cleanup(trace_run_id):
        assert str(trace_run_id) == str(trace_id)
        return sorted(artifacts, key=lambda item: item["cleanup_order"], reverse=True)

    async def fake_cleanup_one_artifact(artifact, **kwargs):
        assert kwargs["synthetic_user_id"] == str(synthetic_user_id)
        cleanup_order.append(artifact["artifact_type"])
        row = artifact_status_by_id[str(artifact["id"])]
        row["cleanup_status"] = (
            "blocked" if artifact["artifact_type"] == "auth_subject" else "verified_deleted"
        )
        row["retained_reason"] = (
            "missing_canonical_auth_subject_delete_path_app_entry_removed"
            if artifact["artifact_type"] == "auth_subject"
            else None
        )

    async def fake_update_trace_run_status(trace_run_id, **kwargs):
        assert str(trace_run_id) == str(trace_id)
        run_statuses.append(kwargs["status"])
        return _run_row(trace_id=trace_id, status=kwargs["status"])

    async def fake_get_trace_status(trace_run_id):
        assert str(trace_run_id) == str(trace_id)
        status = run_statuses[-1] if run_statuses else "cleanup_in_progress"
        return _run_row(
            trace_id=trace_id,
            status=status,
            synthetic_user_id=synthetic_user_id,
            artifacts=list(artifact_status_by_id.values()),
        )

    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "get_trace_run",
        fake_get_trace_run,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "list_trace_artifacts_for_cleanup",
        fake_list_trace_artifacts_for_cleanup,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service,
        "_cleanup_one_artifact",
        fake_cleanup_one_artifact,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "update_trace_run_status",
        fake_update_trace_run_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "get_trace_status",
        fake_get_trace_status,
        raising=True,
    )

    result = await e2e_trace_service.cleanup_trace_context(
        trace_id,
        actor_user_id=str(uuid4()),
    )

    assert cleanup_order == ["classroom", "lesson", "course", "auth_subject"]
    assert run_statuses[-1] == "cleanup_retained"
    assert result["status"] == "cleanup_retained"
    retained = [
        item for item in result["artifacts"] if item["cleanup_status"] == "blocked"
    ]
    assert (
        retained[0]["retained_reason"]
        == "missing_canonical_auth_subject_delete_path_app_entry_removed"
    )


async def test_lesson_cleanup_removes_trace_owned_learner_enrollment_first(
    monkeypatch,
):
    trace_id = uuid4()
    lesson_id = str(uuid4())
    course_id = str(uuid4())
    learner_user_id = str(uuid4())
    enrollment_id = str(uuid4())
    teacher_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="lesson",
        artifact_ref=lesson_id,
        cleanup_order=50,
        artifact_metadata={
            "course_id": course_id,
            "learner_course_id": course_id,
            "learner_user_id": learner_user_id,
            "learner_course_enrollment_id": enrollment_id,
        },
    )
    calls: list[tuple[str, tuple[str, ...]]] = []
    lesson_exists = True

    async def fake_delete_trace_owned_course_enrollment(**kwargs):
        calls.append(
            (
                "delete_trace_owned_course_enrollment",
                (
                    kwargs["enrollment_id"],
                    kwargs["learner_user_id"],
                    kwargs["course_id"],
                ),
            )
        )
        return True

    async def fake_fetch_studio_lesson(target_lesson_id):
        assert target_lesson_id == lesson_id
        return {"id": lesson_id} if lesson_exists else None

    async def fake_delete_lesson(target_lesson_id, *, teacher_id: str):
        nonlocal lesson_exists
        calls.append(("delete_lesson", (target_lesson_id, teacher_id)))
        lesson_exists = False
        return True

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        return artifact

    monkeypatch.setattr(
        e2e_trace_service,
        "_delete_trace_owned_course_enrollment",
        fake_delete_trace_owned_course_enrollment,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "fetch_studio_lesson",
        fake_fetch_studio_lesson,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.courses_service,
        "delete_lesson",
        fake_delete_lesson,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._cleanup_lesson(artifact, teacher_id=teacher_id)

    assert calls == [
        (
            "delete_trace_owned_course_enrollment",
            (enrollment_id, learner_user_id, course_id),
        ),
        ("delete_lesson", (lesson_id, teacher_id)),
    ]
    assert artifact["cleanup_status"] == "verified_deleted"


async def test_enrollment_cleanup_removes_trace_owned_intro_enrollment(monkeypatch):
    trace_id = uuid4()
    enrollment_id = str(uuid4())
    course_id = str(uuid4())
    learner_user_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="enrollment",
        artifact_ref=enrollment_id,
        cleanup_order=55,
        artifact_metadata={
            "learner_user_id": learner_user_id,
            "course_id": course_id,
            "source": "intro",
            "acceptance_resource": "synthetic_enrollment",
        },
    )
    calls: list[tuple[str, tuple[str, ...]]] = []

    async def fake_delete_trace_owned_course_enrollment(**kwargs):
        calls.append(
            (
                "delete_trace_owned_course_enrollment",
                (
                    kwargs["enrollment_id"],
                    kwargs["learner_user_id"],
                    kwargs["course_id"],
                    kwargs["source"],
                ),
            )
        )
        return True

    async def fake_trace_owned_course_enrollment_exists(**kwargs):
        calls.append(
            (
                "trace_owned_course_enrollment_exists",
                (
                    kwargs["enrollment_id"],
                    kwargs["learner_user_id"],
                    kwargs["course_id"],
                ),
            )
        )
        return False

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        return artifact

    monkeypatch.setattr(
        e2e_trace_service,
        "_delete_trace_owned_course_enrollment",
        fake_delete_trace_owned_course_enrollment,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service,
        "_trace_owned_course_enrollment_exists",
        fake_trace_owned_course_enrollment_exists,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._cleanup_enrollment(artifact)

    assert calls == [
        (
            "delete_trace_owned_course_enrollment",
            (enrollment_id, learner_user_id, course_id, "intro"),
        ),
        (
            "trace_owned_course_enrollment_exists",
            (enrollment_id, learner_user_id, course_id),
        ),
    ]
    assert artifact["cleanup_status"] == "verified_deleted"


async def test_classroom_cleanup_deletes_trace_owned_classroom(monkeypatch):
    trace_id = uuid4()
    classroom_id = str(uuid4())
    course_group_id = str(uuid4())
    course_id = str(uuid4())
    lesson_id = str(uuid4())
    teacher_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="classroom",
        artifact_ref=classroom_id,
        cleanup_order=60,
        artifact_metadata={
            "course_group_id": course_group_id,
            "course_id": course_id,
            "lesson_id": lesson_id,
        },
    )
    calls: list[tuple[str, tuple[str, ...]]] = []

    async def fake_delete_trace_owned_classroom(**kwargs):
        calls.append(
            (
                "delete_trace_owned_classroom",
                (
                    kwargs["classroom_id"],
                    kwargs["teacher_id"],
                    kwargs["course_group_id"],
                    kwargs["course_id"],
                    kwargs["lesson_id"],
                ),
            )
        )
        return True

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        return artifact

    monkeypatch.setattr(
        e2e_trace_service,
        "_delete_trace_owned_classroom",
        fake_delete_trace_owned_classroom,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._cleanup_classroom(artifact, teacher_id=teacher_id)

    assert calls == [
        (
            "delete_trace_owned_classroom",
            (classroom_id, teacher_id, course_group_id, course_id, lesson_id),
        )
    ]
    assert artifact["cleanup_status"] == "verified_deleted"


async def test_gathering_cleanup_cancels_trace_owned_gathering(monkeypatch):
    trace_id = uuid4()
    classroom_id = str(uuid4())
    gathering_id = str(uuid4())
    teacher_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="gathering",
        artifact_ref=gathering_id,
        cleanup_order=65,
        artifact_metadata={"classroom_id": classroom_id},
    )
    calls: list[tuple[str, tuple[str, ...]]] = []

    async def fake_cancel_gathering(classroom, gathering, payload, *, teacher_id):
        calls.append(
            (
                "cancel_gathering",
                (
                    classroom,
                    gathering,
                    payload.reason_code or "",
                    teacher_id,
                ),
            )
        )
        return schemas.StudioClassroomGatheringMutationResponse(
            classroom=schemas.StudioClassroomResponse(
                classroom_id=UUID(classroom_id),
                course_group_id=uuid4(),
                course_id=uuid4(),
                lesson_id=uuid4(),
                classroom_status="active",
            ),
            gathering=schemas.ClassroomGatheringSummary(
                gathering_id=UUID(gathering_id),
                classroom_id=UUID(classroom_id),
                title="Trace gathering",
                description=None,
                starts_at=_now(),
                ends_at=_now() + timedelta(minutes=45),
                duration_minutes=45,
                gathering_status="cancelled",
            ),
        )

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        return artifact

    monkeypatch.setattr(
        e2e_trace_service.studio_classroom_service,
        "cancel_gathering",
        fake_cancel_gathering,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._cleanup_gathering(artifact, teacher_id=teacher_id)

    assert calls == [
        (
            "cancel_gathering",
            (classroom_id, gathering_id, "trace_cleanup", teacher_id),
        )
    ]
    assert artifact["cleanup_status"] == "verified_inactive"


async def test_membership_cleanup_expires_trace_membership(monkeypatch):
    trace_id = uuid4()
    synthetic_user_id = str(uuid4())
    membership_id = str(uuid4())
    now = _now()
    membership_state = {
        "membership_id": membership_id,
        "user_id": synthetic_user_id,
        "status": "active",
        "source": "coupon",
        "effective_at": now,
        "expires_at": now + timedelta(days=1),
    }
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="membership",
        artifact_ref=membership_id,
        cleanup_order=25,
        artifact_metadata={"user_id": synthetic_user_id},
    )
    status_updates: list[tuple[str, str | None]] = []
    recorded_artifacts: list[dict] = []

    async def fake_get_membership(user_id):
        assert user_id == synthetic_user_id
        return dict(membership_state)

    async def fake_expire_membership_for_trace_cleanup(**kwargs):
        assert kwargs["user_id"] == synthetic_user_id
        assert kwargs["membership_id"] == membership_id
        assert kwargs["audit_step"] == "e2e_trace_membership_cleanup_expired"
        assert kwargs["audit_info"]["trace_run_id"] == str(trace_id)
        membership_state["status"] = "expired"
        membership_state["expires_at"] = now
        membership_state["canceled_at"] = now
        membership_state["ended_at"] = now
        return dict(membership_state)

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        artifact["retained_reason"] = kwargs.get("retained_reason")
        status_updates.append((kwargs["cleanup_status"], kwargs.get("retained_reason")))
        return artifact

    async def fake_record_artifact(**kwargs):
        row = _artifact_row(
            trace_id=trace_id,
            artifact_type=kwargs["artifact_type"],
            artifact_ref=kwargs["artifact_ref"],
            cleanup_order=kwargs["cleanup_order"],
            cleanup_status=kwargs.get("cleanup_status", "pending"),
            retained_reason=kwargs.get("retained_reason"),
            artifact_metadata=kwargs.get("artifact_metadata"),
        )
        recorded_artifacts.append(row)
        return row

    monkeypatch.setattr(
        e2e_trace_service.memberships_repo,
        "get_membership",
        fake_get_membership,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.membership_grant_service,
        "expire_membership_for_trace_cleanup",
        fake_expire_membership_for_trace_cleanup,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "record_artifact",
        fake_record_artifact,
        raising=True,
    )

    await e2e_trace_service._cleanup_membership(artifact)

    assert status_updates[-1] == ("verified_inactive", None)
    assert artifact["cleanup_status"] == "verified_inactive"
    assert recorded_artifacts[0]["artifact_type"] == "billing_audit_log"
    assert recorded_artifacts[0]["artifact_ref"] == (
        f"e2e_trace_membership_cleanup_expired:{membership_id}"
    )
    assert recorded_artifacts[0]["cleanup_status"] == "retained"
    assert recorded_artifacts[0]["artifact_metadata"]["phase"] == "cleanup"


async def test_retained_auth_subject_and_onboarding_cannot_keep_app_entry(monkeypatch):
    trace_id = uuid4()
    synthetic_user_id = str(uuid4())
    auth_artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="auth_subject",
        artifact_ref=synthetic_user_id,
        cleanup_order=12,
    )
    onboarding_artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="onboarding_completion",
        artifact_ref=synthetic_user_id,
        cleanup_order=14,
    )
    inactive_membership = {
        "membership_id": str(uuid4()),
        "user_id": synthetic_user_id,
        "status": "expired",
        "source": "coupon",
        "effective_at": _now() - timedelta(days=2),
        "expires_at": _now() - timedelta(days=1),
    }

    async def fake_get_auth_subject(user_id):
        assert user_id == synthetic_user_id
        return {
            "user_id": user_id,
            "email": "trace-unit@example.test",
            "onboarding_state": "completed",
            "role": "learner",
        }

    async def fake_get_membership(user_id):
        assert user_id == synthetic_user_id
        return inactive_membership

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        target = (
            auth_artifact
            if str(artifact_id) == str(auth_artifact["id"])
            else onboarding_artifact
        )
        target["cleanup_status"] = kwargs["cleanup_status"]
        target["retained_reason"] = kwargs.get("retained_reason")
        return target

    monkeypatch.setattr(
        e2e_trace_service.auth_subjects_repo,
        "get_auth_subject",
        fake_get_auth_subject,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.memberships_repo,
        "get_membership",
        fake_get_membership,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._cleanup_onboarding_completion(onboarding_artifact)
    await e2e_trace_service._cleanup_auth_subject(auth_artifact)

    assert onboarding_artifact["cleanup_status"] == "retained"
    assert (
        onboarding_artifact["retained_reason"]
        == "onboarding_completion_retained_without_app_entry"
    )
    assert auth_artifact["cleanup_status"] == "blocked"
    assert (
        auth_artifact["retained_reason"]
        == "missing_canonical_auth_subject_delete_path_app_entry_removed"
    )


async def test_verify_cleanup_fails_if_retained_auth_subject_can_still_enter_app(
    monkeypatch,
):
    trace_id = uuid4()
    synthetic_user_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="auth_subject",
        artifact_ref=synthetic_user_id,
        cleanup_order=12,
        cleanup_status="blocked",
        retained_reason="missing_canonical_auth_subject_delete_path_app_entry_removed",
    )
    active_membership = {
        "membership_id": str(uuid4()),
        "user_id": synthetic_user_id,
        "status": "active",
        "source": "coupon",
        "effective_at": _now(),
        "expires_at": _now() + timedelta(days=1),
    }

    async def fake_get_auth_subject(user_id):
        assert user_id == synthetic_user_id
        return {
            "user_id": user_id,
            "email": "trace-unit@example.test",
            "onboarding_state": "completed",
            "role": "learner",
        }

    async def fake_get_membership(user_id):
        assert user_id == synthetic_user_id
        return active_membership

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        artifact["retained_reason"] = kwargs.get("retained_reason")
        return artifact

    monkeypatch.setattr(
        e2e_trace_service.auth_subjects_repo,
        "get_auth_subject",
        fake_get_auth_subject,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.memberships_repo,
        "get_membership",
        fake_get_membership,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._verify_one_artifact_state(artifact)

    assert artifact["cleanup_status"] == "failed"
    assert artifact["retained_reason"] == "auth_subject_retains_app_entry"


async def test_verify_cleanup_fails_membership_without_ledger_user_id(monkeypatch):
    trace_id = uuid4()
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="membership",
        artifact_ref=uuid4(),
        cleanup_order=25,
        artifact_metadata={},
    )

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        artifact["retained_reason"] = kwargs.get("retained_reason")
        return artifact

    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )

    await e2e_trace_service._verify_one_artifact_state(artifact)

    assert artifact["cleanup_status"] == "failed"
    assert artifact["retained_reason"] == "membership_verification_missing_user_id"


def test_trace_service_does_not_bypass_role_or_media_state_authority():
    source = inspect.getsource(e2e_trace_service)
    app_auth_source = inspect.getsource(auth)
    app_entry_gate_source = inspect.getsource(auth.require_app_entry)

    assert "set_role_authority" not in source
    assert "mark_media_asset_uploaded" not in source
    assert "mark_media_asset_ready" not in source
    assert "canonical_worker_transition_media_asset" not in source
    assert "upload-completion" not in source
    assert "canonical_app_entry_required" in app_auth_source
    assert "_CANONICAL_APP_ENTRY_REQUIRED" in app_entry_gate_source
    assert "e2e" not in app_entry_gate_source.lower()
    assert "synthetic" not in app_entry_gate_source.lower()


async def test_admin_ops_dependency_allows_admin_and_active_trace_operator(
    monkeypatch,
) -> None:
    admin_id = str(uuid4())

    async def fake_admin_allowed(user_id):
        assert user_id == admin_id
        return True

    async def fake_operator_lookup(_user_id):
        raise AssertionError("admin path must not require operator authority")

    monkeypatch.setattr(
        permissions.models,
        "user_has_admin_role",
        fake_admin_allowed,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service,
        "get_active_trace_operator_authority",
        fake_operator_lookup,
        raising=True,
    )

    admin_result = await permissions.require_admin_ops({"id": admin_id})
    assert admin_result["_admin_ops_authority"] == {"kind": "admin"}

    operator_id = str(uuid4())
    authority_id = str(uuid4())

    async def fake_admin_denied(user_id):
        assert user_id == operator_id
        return False

    async def fake_operator_allowed(user_id):
        assert user_id == operator_id
        return {"id": authority_id}

    monkeypatch.setattr(
        permissions.models,
        "user_has_admin_role",
        fake_admin_denied,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service,
        "get_active_trace_operator_authority",
        fake_operator_allowed,
        raising=True,
    )

    operator_result = await permissions.require_admin_ops({"id": operator_id})
    assert operator_result["_admin_ops_authority"] == {
        "kind": "e2e_trace_operator",
        "authority_id": authority_id,
    }

    with pytest.raises(Exception) as exc_info:
        await permissions.require_admin({"id": operator_id})
    assert getattr(exc_info.value, "detail", None) == "admin_required"


def test_operator_authority_active_contract_denies_closed_states() -> None:
    authority = {
        "scope": "e2e_trace_management",
        "status": "active",
        "revoked_at": None,
        "expires_at": _now() + timedelta(minutes=30),
        "bound_trace_run_id": str(uuid4()),
    }

    assert e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        authority,
        trace_run_id=authority["bound_trace_run_id"],
        now=_now(),
    )
    assert not e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        {**authority, "scope": "admin"},
        now=_now(),
    )
    assert not e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        {**authority, "status": "revoked"},
        now=_now(),
    )
    assert not e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        {**authority, "revoked_at": _now()},
        now=_now(),
    )
    assert not e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        {**authority, "expires_at": _now() - timedelta(seconds=1)},
        now=_now(),
    )
    assert not e2e_trace_operator_service._authority_is_active(  # noqa: SLF001
        authority,
        trace_run_id=uuid4(),
        now=_now(),
    )


async def test_trace_operator_can_create_only_bound_trace_routes(
    async_client,
    monkeypatch,
) -> None:
    operator_id = str(uuid4())
    authority_id = str(uuid4())
    trace_id = uuid4()

    async def fake_create_trace_context(
        request,
        *,
        actor_user_id,
        operator_authority_id=None,
    ):
        assert request.trace_owner == "ops-test"
        assert actor_user_id == operator_id
        assert operator_authority_id == authority_id
        row = _run_row(trace_id=trace_id, synthetic_user_id=uuid4())
        row["synthetic_password_once"] = "Secret-Once-Aa1"
        row["learner_synthetic_user_id"] = uuid4()
        row["learner_synthetic_email"] = "trace-learner@example.test"
        row["learner_synthetic_password_once"] = "Learner-Secret-Once-Aa1"
        return row

    async def fake_operator_can_access_trace(**kwargs):
        assert kwargs["authority_id"] == authority_id
        return False

    monkeypatch.setattr(
        e2e_trace_service,
        "create_trace_context",
        fake_create_trace_context,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service,
        "operator_authority_can_access_trace",
        fake_operator_can_access_trace,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin_ops] = lambda: {
        "id": operator_id,
        "_admin_ops_authority": {
            "kind": "e2e_trace_operator",
            "authority_id": authority_id,
        },
    }
    try:
        created = await async_client.post(
            "/admin/ops/e2e-traces",
            json={"trace_owner": "ops-test"},
        )
        wrong_trace = await async_client.get(f"/admin/ops/e2e-traces/{uuid4()}")
    finally:
        app.dependency_overrides.pop(permissions.require_admin_ops, None)

    assert created.status_code == 201, created.text
    assert created.json()["id"] == str(trace_id)
    assert wrong_trace.status_code == 403
    assert wrong_trace.json()["detail"] == "trace_operator_scope_required"


async def test_admin_can_create_temporary_trace_operator_route(
    async_client,
    monkeypatch,
) -> None:
    admin_id = str(uuid4())
    operator_id = uuid4()
    authority_id = uuid4()
    membership_id = uuid4()
    now = _now()

    async def fake_create_operator(**kwargs):
        assert kwargs["granted_by_user_id"] == admin_id
        assert kwargs["trace_owner"] == "ops-test"
        return {
            "authority": {
                "id": authority_id,
                "user_id": operator_id,
                "trace_owner": "ops-test",
                "environment": "local",
                "scope": "e2e_trace_management",
                "status": "active",
                "expires_at": now + timedelta(hours=1),
                "revoked_at": None,
                "bound_trace_run_id": None,
                "granted_by_user_id": UUID(admin_id),
                "synthetic_identity": True,
                "membership_id": membership_id,
                "created_at": now,
                "updated_at": now,
            },
            "synthetic_user_id": operator_id,
            "synthetic_email": "operator@example.test",
            "synthetic_password_once": "Secret-Once-Aa1",
            "onboarding": {"current_onboarding_state": "completed"},
            "membership": {"membership_id": str(membership_id), "status": "active"},
        }

    monkeypatch.setattr(
        e2e_trace_operator_service,
        "create_temporary_trace_operator",
        fake_create_operator,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin] = lambda: {"id": admin_id}
    try:
        response = await async_client.post(
            "/admin/ops/e2e-trace-operators",
            json={"trace_owner": "ops-test"},
        )
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["authority"]["id"] == str(authority_id)
    assert payload["synthetic_password_once"] == "Secret-Once-Aa1"


async def test_operator_authority_binds_to_one_trace(monkeypatch) -> None:
    authority_id = str(uuid4())
    actor_id = str(uuid4())
    first_trace_id = str(uuid4())
    second_trace_id = str(uuid4())
    base_authority = {
        "id": authority_id,
        "user_id": actor_id,
        "trace_owner": "ops-test",
        "environment": "local",
        "scope": "e2e_trace_management",
        "status": "active",
        "revoked_at": None,
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "bound_trace_run_id": None,
    }
    bound_authority = {**base_authority, "bound_trace_run_id": first_trace_id}

    async def fake_get_authority(_authority_id):
        return dict(bound_authority)

    async def fake_bind_authority(**kwargs):
        if str(kwargs["trace_run_id"]) == first_trace_id:
            return dict(bound_authority)
        return None

    monkeypatch.setattr(
        e2e_trace_operator_service.operator_repo,
        "get_operator_authority",
        fake_get_authority,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service.operator_repo,
        "bind_operator_authority_to_trace",
        fake_bind_authority,
        raising=True,
    )

    result = await e2e_trace_operator_service.bind_operator_authority_to_trace(
        authority_id=authority_id,
        actor_user_id=actor_id,
        trace_run_id=first_trace_id,
        trace_owner="ops-test",
        environment="local",
    )

    assert result["bound_trace_run_id"] == first_trace_id
    with pytest.raises(e2e_trace_operator_service.TraceOperatorAuthorityInactiveError):
        await e2e_trace_operator_service.bind_operator_authority_to_trace(
            authority_id=authority_id,
            actor_user_id=actor_id,
            trace_run_id=second_trace_id,
            trace_owner="ops-test",
            environment="local",
        )


async def test_create_trace_context_rejects_already_bound_operator_before_run_create(
    monkeypatch,
) -> None:
    async def fake_verify_can_create(**_kwargs):
        raise e2e_trace_operator_service.TraceOperatorAuthorityInactiveError(
            "trace operator already bound"
        )

    async def fake_create_trace_run(**_kwargs):
        raise AssertionError("bound operators must be denied before trace run create")

    monkeypatch.setattr(
        e2e_trace_operator_service,
        "verify_operator_authority_can_create_trace",
        fake_verify_can_create,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "create_trace_run",
        fake_create_trace_run,
        raising=True,
    )

    with pytest.raises(e2e_trace_operator_service.TraceOperatorAuthorityInactiveError):
        await e2e_trace_service.create_trace_context(
            schemas.E2ETraceCreateRequest(
                trace_owner="ops-test",
                trace_key="trace-bound",
                environment="local",
            ),
            actor_user_id=str(uuid4()),
            operator_authority_id=str(uuid4()),
        )


async def test_cleanup_revokes_operator_authority_and_reports_no_secret_ledger(
    monkeypatch,
) -> None:
    trace_id = uuid4()
    authority_id = str(uuid4())
    operator_id = str(uuid4())
    membership_id = str(uuid4())
    artifact = _artifact_row(
        trace_id=trace_id,
        artifact_type="operator_authority_grant",
        artifact_ref=authority_id,
        cleanup_order=5,
        artifact_metadata={
            "operator_user_id": operator_id,
            "membership_id": membership_id,
        },
    )
    authority = {
        "id": authority_id,
        "user_id": operator_id,
        "scope": "e2e_trace_management",
        "status": "revoked",
        "revoked_at": _now(),
        "expires_at": _now() + timedelta(hours=1),
        "bound_trace_run_id": trace_id,
        "synthetic_identity": True,
        "membership_id": membership_id,
    }
    recorded_artifacts: list[dict] = []

    async def fake_revoke(**kwargs):
        assert kwargs["authority_id"] == authority_id
        assert kwargs["reason"] == "trace_cleanup"
        return authority

    async def fake_cleanup_app_entry(_authority, **kwargs):
        assert _authority == authority
        assert kwargs["reason"] == "trace_cleanup"
        return {
            "synthetic_identity": True,
            "membership_expired": True,
            "disabled": True,
        }

    async def fake_verify_inactive(_authority_id):
        assert str(_authority_id) == authority_id
        return True

    async def fake_mark_artifact_cleanup_status(artifact_id, **kwargs):
        assert str(artifact_id) == str(artifact["id"])
        artifact["cleanup_status"] = kwargs["cleanup_status"]
        artifact["retained_reason"] = kwargs.get("retained_reason")
        return artifact

    async def fake_record_artifact(**kwargs):
        row = _artifact_row(
            trace_id=trace_id,
            artifact_type=kwargs["artifact_type"],
            artifact_ref=kwargs["artifact_ref"],
            cleanup_order=kwargs["cleanup_order"],
            cleanup_status=kwargs.get("cleanup_status", "pending"),
            retained_reason=kwargs.get("retained_reason"),
            artifact_metadata=kwargs.get("artifact_metadata"),
        )
        recorded_artifacts.append(row)
        return row

    monkeypatch.setattr(
        e2e_trace_operator_service,
        "revoke_operator_authority",
        fake_revoke,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service,
        "cleanup_synthetic_operator_app_entry",
        fake_cleanup_app_entry,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_operator_service,
        "verify_operator_authority_inactive",
        fake_verify_inactive,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "mark_artifact_cleanup_status",
        fake_mark_artifact_cleanup_status,
        raising=True,
    )
    monkeypatch.setattr(
        e2e_trace_service.trace_repo,
        "record_artifact",
        fake_record_artifact,
        raising=True,
    )

    await e2e_trace_service._cleanup_operator_authority_grant(  # noqa: SLF001
        artifact,
        actor_user_id=str(uuid4()),
    )

    assert artifact["cleanup_status"] == "verified_inactive"
    assert recorded_artifacts[0]["artifact_type"] == "operator_authority_revoke"
    ledger_text = repr(recorded_artifacts[0]["artifact_metadata"]).lower()
    assert "password" not in ledger_text
    assert "secret" not in ledger_text
    assert "token" not in ledger_text


def test_trace_operator_auth_events_are_closed_canonical_events() -> None:
    from app.repositories import auth as auth_repository_module
    from app.routes import auth as auth_routes

    assert (
        "temporary_operator_authority_granted"
        in auth_repository_module._CANONICAL_AUTH_EVENT_TYPES
    )
    assert (
        "temporary_operator_authority_revoked"
        in auth_repository_module._CANONICAL_AUTH_EVENT_TYPES
    )
    assert (
        "temporary_operator_authority_granted"
        in auth_routes._CANONICAL_AUTH_EVENT_TYPES
    )
    assert (
        "temporary_operator_authority_revoked"
        in auth_routes._CANONICAL_AUTH_EVENT_TYPES
    )
