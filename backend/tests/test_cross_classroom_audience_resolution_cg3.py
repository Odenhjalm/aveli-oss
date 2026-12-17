from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import audience_resolution_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
GATHERING_ID = "11111111-1111-1111-1111-111111111111"
AUDIENCE_ID = "22222222-2222-2222-2222-222222222222"
RESOLUTION_ID = "33333333-3333-3333-3333-333333333333"
CLASSROOM_ID = "44444444-4444-4444-4444-444444444444"
COURSE_FAMILY_ID = "55555555-5555-5555-5555-555555555555"
LEARNER_ID = "66666666-6666-6666-6666-666666666666"


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeConn":
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _now() -> datetime:
    return datetime(2026, 8, 3, 17, 0, tzinfo=timezone.utc)


def _context(
    *,
    audience_type: str = "specific_classrooms",
    criteria: dict[str, object] | None = None,
    teacher_id: str = TEACHER_ID,
) -> dict[str, object]:
    return {
        "gathering_id": GATHERING_ID,
        "teacher_subject_id": teacher_id,
        "gathering_lifecycle_status": "scheduled",
        "gathering_visibility_status": "visible",
        "audience_definition_id": AUDIENCE_ID,
        "audience_type": audience_type,
        "criteria": criteria or {"classroom_ids": [CLASSROOM_ID]},
        "criteria_fingerprint": "a" * 64,
        "definition_status": "active",
    }


def _resolution_row(
    *,
    status: str = "current",
    classroom_count: int = 1,
    learner_count: int = 1,
    request_id: str = "resolve-request",
    request_fingerprint: str = "b" * 64,
    failure_code: str | None = None,
) -> dict[str, object]:
    return {
        "resolution_id": RESOLUTION_ID,
        "gathering_id": GATHERING_ID,
        "audience_definition_id": AUDIENCE_ID,
        "resolution_status": status,
        "audience_type": "specific_classrooms",
        "criteria_fingerprint": "a" * 64,
        "input_fingerprint": "c" * 64,
        "request_id": request_id,
        "request_fingerprint": request_fingerprint,
        "eligible_classroom_count": classroom_count,
        "eligible_learner_count": learner_count,
        "failure_code": failure_code,
        "failure_detail": None,
        "resolution_metadata": {"authority_phase": "CG.3"},
        "resolved_by_subject_id": TEACHER_ID,
        "resolved_at": _now(),
        "stale_at": None,
        "created_at": _now(),
        "updated_at": _now(),
    }


def _classroom_source_row(classroom_id: str = CLASSROOM_ID) -> dict[str, object]:
    return {
        "classroom_id": classroom_id,
        "reason_code": "test_classroom_scope",
        "source_authority": "classroom_authority",
        "source_snapshot": {"course_group_id": COURSE_FAMILY_ID},
    }


def _learner_source_row(learner_id: str = LEARNER_ID) -> dict[str, object]:
    return {
        "learner_subject_id": learner_id,
        "reason_code": "test_learner_scope",
        "source_authority": "enrollment_authority",
        "source_snapshot": {"classroom_scope": [CLASSROOM_ID]},
    }


def _classroom_output_row(classroom: dict[str, object]) -> dict[str, object]:
    return {
        "eligibility_id": str(uuid4()),
        "resolution_id": RESOLUTION_ID,
        "gathering_id": GATHERING_ID,
        "audience_definition_id": AUDIENCE_ID,
        "classroom_id": classroom["classroom_id"],
        "eligibility_state": "eligible",
        "reason_code": classroom["reason_code"],
        "source_authority": classroom["source_authority"],
        "source_snapshot": classroom["source_snapshot"],
        "created_at": _now(),
    }


def _learner_output_row(learner: dict[str, object]) -> dict[str, object]:
    return {
        "eligibility_id": str(uuid4()),
        "resolution_id": RESOLUTION_ID,
        "gathering_id": GATHERING_ID,
        "audience_definition_id": AUDIENCE_ID,
        "learner_subject_id": learner["learner_subject_id"],
        "eligibility_state": "eligible",
        "reason_code": learner["reason_code"],
        "source_authority": learner["source_authority"],
        "source_snapshot": learner["source_snapshot"],
        "created_at": _now(),
    }


def _resolution_summary_kwargs(row: dict[str, object]) -> dict[str, object]:
    return {
        key: value
        for key, value in row.items()
        if key not in {"created_at", "updated_at"}
    }


def _classroom_summary_kwargs(row: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in row.items() if key != "resolution_id"}


def _install_common_repository_fakes(
    monkeypatch,
    *,
    context: dict[str, object],
) -> tuple[_FakePool, dict[str, object]]:
    fake_pool = _FakePool()
    captured: dict[str, object] = {
        "events": [],
        "classroom_outputs": [],
        "learner_outputs": [],
        "source_calls": [],
    }

    async def fake_get_audience_context_for_update(**kwargs):  # noqa: ANN001
        captured["context_kwargs"] = kwargs
        return context

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_resolution_for_update(**kwargs):  # noqa: ANN001
        return None

    async def fake_upsert_resolution(**kwargs):  # noqa: ANN001
        captured["upsert"] = kwargs
        return _resolution_row(
            status=kwargs["resolution_status"],
            classroom_count=kwargs["eligible_classroom_count"],
            learner_count=kwargs["eligible_learner_count"],
            request_id=kwargs["request_id"],
            request_fingerprint=kwargs["request_fingerprint"],
            failure_code=kwargs["failure_code"],
        )

    async def fake_delete_resolution_outputs(**kwargs):  # noqa: ANN001
        captured["delete_outputs"] = kwargs

    async def fake_insert_classroom_outputs(**kwargs):  # noqa: ANN001
        captured["classroom_outputs"] = list(kwargs["classrooms"])

    async def fake_insert_learner_outputs(**kwargs):  # noqa: ANN001
        captured["learner_outputs"] = list(kwargs["learners"])

    async def fake_append_resolution_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    async def fake_list_resolution_classrooms(**kwargs):  # noqa: ANN001
        return [
            _classroom_output_row(classroom)
            for classroom in captured["classroom_outputs"]
        ]

    async def fake_list_resolution_learners(**kwargs):  # noqa: ANN001
        return [_learner_output_row(learner) for learner in captured["learner_outputs"]]

    monkeypatch.setattr(audience_resolution_service, "pool", fake_pool)
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "get_audience_context_for_update",
        fake_get_audience_context_for_update,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "get_resolution_for_update",
        fake_get_resolution_for_update,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "upsert_resolution",
        fake_upsert_resolution,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "delete_resolution_outputs",
        fake_delete_resolution_outputs,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "insert_classroom_outputs",
        fake_insert_classroom_outputs,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "insert_learner_outputs",
        fake_insert_learner_outputs,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "append_resolution_event",
        fake_append_resolution_event,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "list_resolution_classrooms",
        fake_list_resolution_classrooms,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "list_resolution_learners",
        fake_list_resolution_learners,
    )
    return fake_pool, captured


def _install_source_fakes(monkeypatch, captured: dict[str, object]) -> None:
    async def classrooms_for_ids(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("specific_classrooms")
        return [_classroom_source_row(), _classroom_source_row()]

    async def classrooms_for_course_families(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("course_families")
        return [_classroom_source_row()]

    async def valid_course_family_ids(**kwargs):  # noqa: ANN001
        return [COURSE_FAMILY_ID]

    async def intro_classrooms(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("intro_learners")
        return [_classroom_source_row()]

    async def progression_classrooms(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("progression_stage")
        return [_classroom_source_row()]

    async def teacher_classrooms(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("teacher_classrooms")
        return [_classroom_source_row()]

    async def teacher_learner_classrooms(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("teacher_selected_learners")
        return [_classroom_source_row()]

    async def learners_for_classrooms(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("classroom_learners")
        return [_learner_source_row(), _learner_source_row()]

    async def selected_learners(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("selected_learners")
        return [_learner_source_row()]

    async def membership_learners(**kwargs):  # noqa: ANN001
        captured["source_calls"].append("membership_learners")
        return [_learner_source_row()]

    repo = audience_resolution_service.audience_repo
    monkeypatch.setattr(repo, "list_active_classrooms_for_ids", classrooms_for_ids)
    monkeypatch.setattr(
        repo,
        "list_active_classrooms_for_course_families",
        classrooms_for_course_families,
    )
    monkeypatch.setattr(repo, "list_valid_course_family_ids", valid_course_family_ids)
    monkeypatch.setattr(repo, "list_active_intro_classrooms", intro_classrooms)
    monkeypatch.setattr(
        repo,
        "list_active_progression_classrooms",
        progression_classrooms,
    )
    monkeypatch.setattr(repo, "list_active_classrooms_for_teacher", teacher_classrooms)
    monkeypatch.setattr(
        repo,
        "list_active_classrooms_for_teacher_learners",
        teacher_learner_classrooms,
    )
    monkeypatch.setattr(repo, "list_learners_for_classrooms", learners_for_classrooms)
    monkeypatch.setattr(repo, "list_selected_learners_for_teacher", selected_learners)
    monkeypatch.setattr(
        repo,
        "list_membership_filtered_learners_for_classrooms",
        membership_learners,
    )


def test_audience_resolution_dto_outputs_are_resolution_only() -> None:
    request = schemas.StudioAudienceResolutionRequest(request_id=" resolve ")

    assert request.request_id == "resolve"

    with pytest.raises(ValueError, match="non-current Audience Resolution"):
        schemas.GatheringAudienceResolutionSummary(
            **_resolution_summary_kwargs(
                _resolution_row(
                    status="blocked",
                    classroom_count=1,
                    learner_count=0,
                    failure_code="x",
                )
            ),
            eligible_classrooms=[
                schemas.GatheringEligibleClassroomSummary(
                    **_classroom_summary_kwargs(
                        _classroom_output_row(_classroom_source_row())
                    )
                )
            ],
            eligible_learners=[],
        )


async def test_specific_classrooms_resolve_to_deduped_outputs_only(monkeypatch) -> None:
    context = _context()
    fake_pool, captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )
    _install_source_fakes(monkeypatch, captured)

    response = await audience_resolution_service.resolve_audience(
        GATHERING_ID,
        schemas.StudioAudienceResolutionRequest(request_id="resolve-request"),
        teacher_id=TEACHER_ID,
    )

    assert fake_pool.conn.commits == 1
    summary = response.audience_resolution
    assert str(summary.gathering_id) == GATHERING_ID
    assert summary.resolution_status == "current"
    assert summary.eligible_classroom_count == 1
    assert summary.eligible_learner_count == 1
    assert str(summary.eligible_classrooms[0].classroom_id) == CLASSROOM_ID
    assert str(summary.eligible_learners[0].learner_subject_id) == LEARNER_ID
    assert captured["delete_outputs"]["resolution_id"] == RESOLUTION_ID
    assert captured["events"][0]["event_type"] == "resolution_completed"
    assert captured["events"][0]["event_metadata"]["home_projection"] is False
    assert captured["events"][0]["event_metadata"]["replay_projection"] is False
    assert captured["events"][0]["event_metadata"]["provider_projection"] is False


async def test_transaction_handoff_resolves_outputs_without_independent_commit(
    monkeypatch,
) -> None:
    context = _context()
    fake_pool, captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )
    _install_source_fakes(monkeypatch, captured)

    result = await audience_resolution_service.resolve_audience_in_transaction(
        GATHERING_ID,
        schemas.StudioAudienceResolutionRequest(
            request_id="teacher-classroom-handoff",
        ),
        teacher_id=TEACHER_ID,
        conn=fake_pool.conn,
    )

    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 0
    assert result.emitted is True
    assert result.resolution["resolution_status"] == "current"
    assert result.resolution["eligible_classroom_count"] == 1
    assert result.resolution["eligible_learner_count"] == 1
    assert captured["delete_outputs"]["resolution_id"] == RESOLUTION_ID
    assert captured["classroom_outputs"] == [_classroom_source_row()]
    assert captured["learner_outputs"] == [_learner_source_row()]
    assert captured["events"][0]["event_type"] == "resolution_completed"


@pytest.mark.parametrize(
    ("audience_type", "criteria", "expected_call"),
    [
        (
            "course_families",
            {"course_family_ids": [COURSE_FAMILY_ID]},
            "course_families",
        ),
        ("intro_learners", {}, "intro_learners"),
        ("progression_stage", {"stage_code": "step_3"}, "progression_stage"),
        ("membership_tier", {"membership_tier_ids": ["purchase"]}, "membership_learners"),
        (
            "teacher_selection",
            {
                "selection_id": "selection-a",
                "classroom_ids": [CLASSROOM_ID],
                "learner_ids": [LEARNER_ID],
            },
            "selected_learners",
        ),
        (
            "dynamic_audience",
            {"dynamic_key": "all_teacher_learners"},
            "teacher_classrooms",
        ),
    ],
)
async def test_all_supported_audience_types_route_through_one_engine(
    monkeypatch,
    audience_type: str,
    criteria: dict[str, object],
    expected_call: str,
) -> None:
    context = _context(audience_type=audience_type, criteria=criteria)
    _fake_pool, captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )
    _install_source_fakes(monkeypatch, captured)

    response = await audience_resolution_service.resolve_audience(
        GATHERING_ID,
        schemas.StudioAudienceResolutionRequest(request_id=f"{audience_type}-request"),
        teacher_id=TEACHER_ID,
    )

    assert response.audience_resolution.resolution_status == "current"
    assert response.audience_resolution.eligible_classroom_count == 1
    assert response.audience_resolution.eligible_learner_count == 1
    assert expected_call in captured["source_calls"]
    assert captured["upsert"]["audience_type"] == audience_type


async def test_future_cohort_is_supported_as_fail_closed_unavailable(monkeypatch) -> None:
    context = _context(
        audience_type="future_cohort",
        criteria={"cohort_key": "future-summer-2027"},
    )
    _fake_pool, captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )
    _install_source_fakes(monkeypatch, captured)

    response = await audience_resolution_service.resolve_audience(
        GATHERING_ID,
        schemas.StudioAudienceResolutionRequest(request_id="future-request"),
        teacher_id=TEACHER_ID,
    )

    summary = response.audience_resolution
    assert summary.resolution_status == "unavailable"
    assert summary.failure_code == "future_cohort_source_unavailable"
    assert summary.eligible_classrooms == []
    assert summary.eligible_learners == []
    assert captured["classroom_outputs"] == []
    assert captured["learner_outputs"] == []
    assert captured["events"][0]["event_type"] == "resolution_unavailable"


async def test_resolution_request_is_idempotent(monkeypatch) -> None:
    context = _context()
    fake_pool, captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )
    request_id = "same-request"
    input_fingerprint = audience_resolution_service._input_fingerprint(context)
    request_fingerprint = audience_resolution_service._request_fingerprint(
        request_id=request_id,
        input_fingerprint=input_fingerprint,
    )
    captured["classroom_outputs"] = [_classroom_source_row()]
    captured["learner_outputs"] = [_learner_source_row()]

    async def existing_event(**kwargs):  # noqa: ANN001
        return {
            "event_id": str(uuid4()),
            "request_id": request_id,
            "request_fingerprint": request_fingerprint,
        }

    async def current_resolution(**kwargs):  # noqa: ANN001
        return _resolution_row(
            request_id=request_id,
            request_fingerprint=request_fingerprint,
        )

    async def fail_source_query(**kwargs):  # noqa: ANN001
        raise AssertionError("idempotent resolution must not resolve again")

    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "get_event_by_request_id",
        existing_event,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "get_resolution_for_update",
        current_resolution,
    )
    monkeypatch.setattr(
        audience_resolution_service.audience_repo,
        "list_active_classrooms_for_ids",
        fail_source_query,
    )

    response = await audience_resolution_service.resolve_audience(
        GATHERING_ID,
        schemas.StudioAudienceResolutionRequest(request_id=request_id),
        teacher_id=TEACHER_ID,
    )

    assert fake_pool.conn.commits == 1
    assert response.audience_resolution.request_id == request_id
    assert "upsert" not in captured


async def test_audience_resolution_route_is_teacher_only(async_client, monkeypatch):
    _override_teacher()
    calls: list[tuple[str, str, str]] = []

    async def fake_resolve_audience(
        gathering_id: str,
        payload: schemas.StudioAudienceResolutionRequest,
        *,
        teacher_id: str,
    ):
        calls.append((gathering_id, payload.request_id, teacher_id))
        return schemas.StudioAudienceResolutionMutationResponse(
            audience_resolution=schemas.GatheringAudienceResolutionSummary(
                **_resolution_summary_kwargs(
                    _resolution_row(classroom_count=0, learner_count=0)
                ),
                eligible_classrooms=[],
                eligible_learners=[],
            )
        )

    monkeypatch.setattr(
        classroom_routes.audience_resolution_service,
        "resolve_audience",
        fake_resolve_audience,
    )

    response = await async_client.post(
        f"/studio/gatherings/{GATHERING_ID}/audience-resolution",
        json={"request_id": "route-request"},
    )

    assert response.status_code == 200
    assert calls == [(GATHERING_ID, "route-request", TEACHER_ID)]
    body = response.json()
    assert body["audience_resolution"]["resolution_id"] == RESOLUTION_ID
    assert "home" not in body["audience_resolution"]
    assert "replay" not in body["audience_resolution"]


async def test_audience_resolution_denies_wrong_teacher(monkeypatch) -> None:
    context = _context(teacher_id=OTHER_TEACHER_ID)
    fake_pool, _captured = _install_common_repository_fakes(
        monkeypatch,
        context=context,
    )

    with pytest.raises(
        audience_resolution_service.AudienceResolutionForbiddenError,
        match="teacher_gathering_forbidden",
    ):
        await audience_resolution_service.resolve_audience(
            GATHERING_ID,
            schemas.StudioAudienceResolutionRequest(request_id="resolve-request"),
            teacher_id=TEACHER_ID,
        )

    assert fake_pool.conn.rollbacks == 1


def test_cg3_baseline_slot_contains_resolution_output_but_no_consumers() -> None:
    source = (
        Path(__file__).resolve().parents[2]
        / "backend/supabase/baseline_v2_slots"
        / "V2_0115_cross_classroom_audience_resolution_engine.sql"
    ).read_text(encoding="utf-8")

    assert "create table if not exists app.gathering_audience_resolutions" in source
    assert (
        "create table if not exists app.gathering_audience_resolution_classrooms"
        in source
    )
    assert (
        "create table if not exists app.gathering_audience_resolution_learners"
        in source
    )
    assert "create table if not exists app.gathering_audience_resolution_events" in source
    assert "app.classroom_replays" not in source
    assert "app.classroom_recording_artifacts" not in source
    assert "app.home_" not in source
    assert "app.notifications" not in source
    assert "livekit" not in source.lower()


def test_resolution_storage_prevents_duplicate_current_rows() -> None:
    baseline_source = (
        Path(__file__).resolve().parents[2]
        / "backend/supabase/baseline_v2_slots"
        / "V2_0115_cross_classroom_audience_resolution_engine.sql"
    ).read_text(encoding="utf-8")
    repository_source = (
        Path(__file__).resolve().parents[1]
        / "app/repositories/audience_resolutions.py"
    ).read_text(encoding="utf-8")

    assert "unique (audience_definition_id)" in baseline_source
    assert "on conflict (audience_definition_id)" in repository_source


async def test_learner_rows_outrank_the_stored_count_when_they_disagree(
    monkeypatch,  # noqa: ANN001
) -> None:
    learners = [_learner_source_row(str(uuid4())) for _ in range(88)]

    async def fake_get_audience_context(**kwargs):  # noqa: ANN001
        return _context()

    async def fake_get_current_resolution(**kwargs):  # noqa: ANN001
        return _resolution_row(learner_count=89)

    async def fake_list_resolution_classrooms(**kwargs):  # noqa: ANN001
        return [_classroom_output_row(_classroom_source_row())]

    async def fake_list_resolution_learners(**kwargs):  # noqa: ANN001
        return [_learner_output_row(learner) for learner in learners]

    for name, fake in (
        ("get_audience_context", fake_get_audience_context),
        ("get_current_resolution", fake_get_current_resolution),
        ("list_resolution_classrooms", fake_list_resolution_classrooms),
        ("list_resolution_learners", fake_list_resolution_learners),
    ):
        monkeypatch.setattr(audience_resolution_service.audience_repo, name, fake)

    response = await audience_resolution_service.read_resolution(
        GATHERING_ID,
        teacher_id=TEACHER_ID,
    )

    summary = response.audience_resolution
    assert summary.eligible_learner_count == 88
    assert len(summary.eligible_learners) == 88
