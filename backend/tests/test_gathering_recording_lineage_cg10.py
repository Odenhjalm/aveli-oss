from __future__ import annotations

import inspect
from datetime import datetime, timezone

import pytest

from app import schemas
from app.capability_route_registry import lookup_capability_route_classification
from app.repositories import gathering_recording_lineage as lineage_repo
from app.services import (
    classroom_projection_service,
    classroom_recording_control_service,
    gathering_recording_lineage_service as lineage_service,
)


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
SECOND_CLASSROOM_ID = "22222222-2222-2222-2222-222222222222"
SOURCE_CLASSROOM_ID = "99999999-9999-9999-9999-999999999999"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
GATHERING_ID = "33333333-3333-3333-3333-333333333333"
RECORDING_ID = "44444444-4444-4444-4444-444444444444"
SECOND_RECORDING_ID = "55555555-5555-5555-5555-555555555555"
RESOLUTION_ID = "66666666-6666-6666-6666-666666666666"
CLASSROOM_ELIGIBILITY_ID = "77777777-7777-7777-7777-777777777777"
LEARNER_ELIGIBILITY_ID = "88888888-8888-8888-8888-888888888888"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999998"
COURSE_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"


def _live_state() -> schemas.ClassroomLiveProjection:
    return schemas.ClassroomLiveProjection(
        state="live",
        visibility="visible",
        reason_code="live_active",
        gathering_id=GATHERING_ID,
        starts_at=datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
    )


def _row(
    *,
    classroom_id: str = CLASSROOM_ID,
    recording_id: str | None = RECORDING_ID,
    recording_status: str | None = "active",
    artifact_count: int = 0,
) -> dict[str, object | None]:
    return {
        "recording_lineage_id": GATHERING_ID,
        "gathering_id": GATHERING_ID,
        "classroom_id": classroom_id,
        "source_classroom_id": SOURCE_CLASSROOM_ID,
        "resolution_id": RESOLUTION_ID,
        "classroom_eligibility_id": CLASSROOM_ELIGIBILITY_ID,
        "learner_eligibility_id": LEARNER_ELIGIBILITY_ID,
        "recording_id": recording_id,
        "recording_status": recording_status,
        "recording_reason_code": "provider_evidence_active",
        "artifact_status": "candidate" if artifact_count else None,
        "promotion_status": "not_requested" if artifact_count else None,
        "review_status": "review_pending" if artifact_count else None,
        "moderation_status": "pending" if artifact_count else None,
        "retention_status": "active" if artifact_count else None,
        "media_state": None,
        "recording_artifact_chain_count": artifact_count,
    }


def _access_evaluation() -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=schemas.ClassroomAccessDecision(
            allowed=True,
            role="learner",
            reason_code="learner_authorized_course",
            authority_source="course_access",
        ),
        authorized_courses=[],
        course_family_name="Meditation",
    )


def test_same_canonical_recording_identity_projects_across_classrooms() -> None:
    first = lineage_service._source_item(_row(classroom_id=CLASSROOM_ID))
    second = lineage_service._source_item(_row(classroom_id=SECOND_CLASSROOM_ID))

    assert str(first.recording_id) == RECORDING_ID
    assert first.recording_id == second.recording_id
    assert first.gathering_id == second.gathering_id


@pytest.mark.parametrize(
    ("lifecycle_state", "surface_state"),
    [
        ("start_requested", "starting"),
        ("active", "recording"),
        ("stop_requested", "stopping"),
        ("finalizing", "finalizing"),
        ("reconciliation_required", "support_required"),
        ("completed", "completed"),
        ("failed", "failed"),
        ("cancelled", "cancelled"),
    ],
)
def test_canonical_lifecycle_maps_to_safe_projection_status(
    lifecycle_state: str,
    surface_state: schemas.StudioClassroomRecordingStatus,
) -> None:
    item = lineage_service._source_item(_row(recording_status=lifecycle_state))

    assert lineage_service._projection_from_item(item).state == surface_state


async def test_learner_classrooms_consume_same_gathering_recording_lineage(
    monkeypatch,
) -> None:
    captured: list[tuple[str, str, str]] = []

    async def fake_rows(**kwargs):  # noqa: ANN003
        captured.append(
            (
                kwargs["classroom_id"],
                kwargs["learner_subject_id"],
                kwargs["gathering_id"],
            )
        )
        return [_row(classroom_id=kwargs["classroom_id"])]

    monkeypatch.setattr(
        lineage_service.lineage_repo,
        "list_learner_recording_lineage_rows",
        fake_rows,
    )

    first = await lineage_service.read_projection_for_entry_view(
        classroom_id=CLASSROOM_ID,
        subject_id=LEARNER_ID,
        access_role="learner",
        live_state=_live_state(),
    )
    second = await lineage_service.read_projection_for_entry_view(
        classroom_id=SECOND_CLASSROOM_ID,
        subject_id=LEARNER_ID,
        access_role="learner",
        live_state=_live_state(),
    )

    assert captured == [
        (CLASSROOM_ID, LEARNER_ID, GATHERING_ID),
        (SECOND_CLASSROOM_ID, LEARNER_ID, GATHERING_ID),
    ]
    assert first.state == "recording"
    assert second.state == "recording"
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    rendered = str(first.model_dump(mode="json")).lower()
    assert "recording_artifact_id" not in rendered
    assert "provider" not in rendered


async def test_lineage_without_recording_is_unavailable_not_duplicated(
    monkeypatch,
) -> None:
    async def fake_rows(**kwargs):  # noqa: ANN003
        return [
            _row(
                recording_id=None,
                recording_status=None,
                artifact_count=0,
            )
        ]

    monkeypatch.setattr(
        lineage_service.lineage_repo,
        "list_learner_recording_lineage_rows",
        fake_rows,
    )

    projection = await lineage_service.read_projection_for_entry_view(
        classroom_id=CLASSROOM_ID,
        subject_id=LEARNER_ID,
        access_role="learner",
        live_state=_live_state(),
    )

    assert projection.state == "unavailable"
    assert projection.reason_code == "classroom.recording.unavailable"


async def test_duplicate_canonical_recordings_fail_closed(monkeypatch) -> None:
    async def duplicate_rows(**kwargs):  # noqa: ANN003
        return [_row(), _row(recording_id=SECOND_RECORDING_ID)]

    monkeypatch.setattr(
        lineage_service.lineage_repo,
        "list_learner_recording_lineage_rows",
        duplicate_rows,
    )

    with pytest.raises(
        lineage_service.GatheringRecordingLineageProjectionConflictError,
        match="duplicate_recording",
    ):
        await lineage_service.read_projection_for_entry_view(
            classroom_id=CLASSROOM_ID,
            subject_id=LEARNER_ID,
            access_role="learner",
            live_state=_live_state(),
        )


async def test_entry_view_consumes_gathering_recording_lineage_projection(
    monkeypatch,
) -> None:
    calls: list[tuple[str, str, str, str]] = []

    async def fake_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            LEARNER_ID,
            "learner",
            True,
        )
        return _access_evaluation()

    async def fake_teacher_board(classroom_id: str):
        return schemas.ClassroomTeacherBoardProjection(
            state="empty",
            visibility="visible",
            reason_code="teacher_board_empty",
        )

    async def fake_next_gathering(
        classroom_id: str,
        *,
        learner_subject_id: str,
    ):
        return schemas.ClassroomNextGatheringProjection(
            state="scheduled",
            visibility="visible",
            reason_code="next_gathering_scheduled",
            gathering_id=GATHERING_ID,
            starts_at=datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
            countdown_seconds=3600,
        )

    async def fake_conversation(**kwargs):  # noqa: ANN003
        return schemas.ClassroomConversationSummaryProjection(
            state="empty",
            visibility="visible",
            reason_code="conversation_empty",
            conversation_id="11111111-1111-1111-1111-111111111112",
            root_thread_id="11111111-1111-1111-1111-111111111113",
            lifecycle_status="active",
            unread_count=0,
            latest_message_sequence=None,
            pinned_count=0,
        )

    async def fake_course_material(**kwargs):  # noqa: ANN003
        return schemas.ClassroomCourseMaterialProjection(
            state="empty",
            visibility="visible",
            reason_code="course_material_empty",
            items=[],
            unread_count=0,
        )

    async def fake_live(**kwargs):  # noqa: ANN003
        return _live_state()

    async def fake_recording(
        *,
        classroom_id: str,
        subject_id: str,
        access_role: str | None,
        live_state: schemas.ClassroomLiveProjection,
    ):
        calls.append(
            (
                classroom_id,
                subject_id,
                access_role or "",
                str(live_state.gathering_id),
            )
        )
        return schemas.ClassroomRecordingProjection(
            state="recording",
            visibility="visible",
            reason_code="classroom.recording.active",
        )

    async def fake_replay(**kwargs):  # noqa: ANN003
        return schemas.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_access,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_teacher_board_service,
        "read_teacher_board_projection",
        fake_teacher_board,
    )
    monkeypatch.setattr(
        classroom_projection_service.learner_classroom_gathering_projection_service,
        "read_projection_for_entry_view",
        fake_next_gathering,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_conversation_service,
        "read_conversation_summary_for_entry_view",
        fake_conversation,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_course_material_service,
        "read_course_material_summary_for_entry_view",
        fake_course_material,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_live_projection_service,
        "read_live_state_summary_for_entry_view",
        fake_live,
    )
    monkeypatch.setattr(
        classroom_projection_service.gathering_recording_lineage_service,
        "read_projection_for_entry_view",
        fake_recording,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_replay_service,
        "read_replay_summary_for_entry_view",
        fake_replay,
    )

    async def fake_participants(**kwargs):  # noqa: ANN003
        return []

    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "list_participants_for_classroom",
        fake_participants,
    )

    view = await classroom_projection_service.read_classroom_entry_view(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert view is not None
    assert calls == [(CLASSROOM_ID, LEARNER_ID, "learner", GATHERING_ID)]
    assert view.recording.state == "recording"


def test_repository_reads_canonical_recording_by_gathering_not_classroom() -> None:
    source = inspect.getsource(lineage_repo)

    assert "app.gathering_audience_resolution_classrooms" in source
    assert "app.gathering_audience_resolution_learners" in source
    assert "app.gathering_recordings" in source
    assert "recording.gathering_id = eligible.gathering_id::uuid" in source
    assert "recording.gathering_id = gathering.id" in source
    assert "recording.id::text as recording_id" in source
    assert "recording.lifecycle_state as recording_status" in source
    assert "app.classroom_live_recording_controls" not in source
    assert "app.classroom_recording_artifacts" not in source
    assert "app.classroom_replays" not in source
    assert "recording_artifact_id" not in source


def test_service_projects_lineage_without_replay_or_provider_leakage() -> None:
    source = inspect.getsource(lineage_service)
    audit_stripped = source
    for marker in (
        '"recording_artifact_chain_present": artifact_chain_count > 0',
        '"recording_artifact_chain_count": artifact_chain_count',
        '"replay_publication": False',
        '"replay_authority": False',
        '"provider_authority": False',
        '"provider_identifier_logged": False',
        '"recording_artifact_identifier_logged": False',
    ):
        audit_stripped = audit_stripped.replace(marker, "")

    assert "classroom_replay_service" not in source
    assert "classroom_replays" not in source
    assert "publish_replay" not in source
    assert "provider" not in audit_stripped.lower()
    assert "recording_artifact_id" not in audit_stripped


def test_teacher_control_uses_canonical_gathering_recording_authority() -> None:
    source = inspect.getsource(classroom_recording_control_service)

    assert "recording_repo.get_recording_by_gathering" in source
    assert "recording_authority.request_start" in source
    assert "recording_authority.request_stop" in source
    assert "list_recording_controls_for_gathering" not in source
    assert "ensure_recording_control" not in source
    assert "classroom_replays" not in source
    assert "classroom_recording_artifacts" not in source


def test_capability_registry_classifies_recording_lineage_consumers() -> None:
    entry = lookup_capability_route_classification(
        "GET",
        "/classrooms/{classroom_id}/entry-view",
    )
    teacher_recording = lookup_capability_route_classification(
        "POST",
        "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/start",
    )

    assert entry is not None
    assert "gathering_recording_lineage_projection_read" in entry.capabilities
    assert "recording_lineage_runtime" in entry.risk_categories
    assert "recording_artifact_runtime" in entry.risk_categories
    assert "gathering_recording_lineage_read_composition" in (
        entry.authority_dependency
    )
    assert "recording_artifact_read_composition" in entry.authority_dependency

    assert teacher_recording is not None
    assert teacher_recording.route_group == "gathering_recording_lifecycle_intent"
    assert teacher_recording.contract_owner.endswith(
        "/recording_lifecycle_surface_contract.md"
    )
    assert "gathering_recording_lineage_projection_read" in (
        teacher_recording.capabilities
    )
    assert "gathering_recording_lifecycle_intent" in teacher_recording.capabilities
    assert "recording_lineage_runtime" in teacher_recording.risk_categories
    assert "live_recording_mutation" in teacher_recording.risk_categories
    assert "recording_artifact_runtime" not in teacher_recording.risk_categories
    assert "backend_gathering_recording_authority" in (
        teacher_recording.authority_dependency
    )
    assert "recording_provider_runtime_activation_authority" in (
        teacher_recording.authority_dependency
    )
    assert "recording_artifact_authority" not in (
        teacher_recording.authority_dependency
    )
    assert "media_authority" not in teacher_recording.authority_dependency
    assert "replay_authority" not in teacher_recording.authority_dependency
