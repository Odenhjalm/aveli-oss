
from __future__ import annotations

import pytest

from app import permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import audience_resolution_service
from app.services import gathering_audience_expansion as expansion
from app.services import gathering_audience_options_service as options_service
from app.services import gathering_audience_preview as preview_service
from app.services import studio_classroom_service

from .test_gathering_audience_additive_selection import (  # noqa: F401
    CLASSROOM_ANGELS,
    CLASSROOM_HEALING,
    CLASSROOM_TAROT,
    CURRENT_CLASSROOM_ID,
    FAMILY_HEALING,
    FAMILY_TAROT,
    LEARNER_1,
    LEARNER_2,
    LEARNER_3,
    LEARNER_4,
    TEACHER_ID,
    _FakeAudienceRepo,
    _FakeConn,
    _FakePool,
    _install_repo,
)


pytestmark = pytest.mark.anyio("asyncio")


def _selection(**kwargs) -> schemas.StudioGatheringAudienceSelectionRequest:
    return schemas.StudioGatheringAudienceSelectionRequest(**kwargs)


def _gathering_request(**kwargs) -> schemas.StudioClassroomGatheringRequest:
    return schemas.StudioClassroomGatheringRequest(
        title="Budskap och tarot",
        starts_at="2026-08-10T16:00:00Z",
        duration_minutes=60,
        **kwargs,
    )


async def _preview(payload) -> preview_service.ResolvedAudience:
    return await preview_service.preview(
        classroom_id=CURRENT_CLASSROOM_ID,
        selection=payload.audience_selection,
        audience=payload.audience,
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )


def _confirmation(
    resolved: preview_service.ResolvedAudience,
) -> schemas.StudioGatheringAudienceConfirmationRequest:
    return schemas.StudioGatheringAudienceConfirmationRequest(
        audience_fingerprint=resolved.audience_fingerprint,
        learner_subject_ids=list(resolved.learner_subject_ids),
        classroom_ids=[item.classroom_id for item in resolved.classrooms],
    )


async def _save(payload, confirmation=None):
    return await studio_classroom_service._resolved_audience_definition(
        classroom_id=CURRENT_CLASSROOM_ID,
        payload=payload.model_copy(update={"audience_confirmation": confirmation}),
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )


def _populated_repo(**kwargs) -> _FakeAudienceRepo:
    return _FakeAudienceRepo(
        learners_by_classroom={
            CLASSROOM_TAROT: [LEARNER_1, LEARNER_2],
            CLASSROOM_HEALING: [LEARNER_2, LEARNER_3],
            CLASSROOM_ANGELS: [LEARNER_4],
            CURRENT_CLASSROOM_ID: [LEARNER_1],
        },
        **kwargs,
    )


# 1. The preview writes nothing. Not the gathering, not a resolution, not a row.
async def test_preview_writes_nothing(monkeypatch) -> None:
    repo = _populated_repo()
    _install_repo(monkeypatch, repo)

    writes: list[str] = []
    for name in (
        "upsert_resolution",
        "insert_classroom_outputs",
        "insert_learner_outputs",
        "append_resolution_event",
        "delete_resolution_outputs",
    ):

        async def _forbidden(*args, _name=name, **kwargs):  # noqa: ANN002, ANN003
            writes.append(_name)
            raise AssertionError(f"the preview called {_name}")

        setattr(repo, name, _forbidden)

    resolved = await _preview(
        _gathering_request(
            audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
        )
    )

    assert writes == []
    assert resolved.learner_count == 2
    # It is a read, and a read the resolver itself performs.
    assert repo.learner_calls == [[CLASSROOM_TAROT]]


# 2. The save refuses when the fingerprint moved, and says who moved.
async def test_save_refuses_when_the_audience_moved(monkeypatch) -> None:
    repo = _populated_repo(intro_classroom_ids=[CLASSROOM_TAROT])
    _install_repo(monkeypatch, repo)
    payload = _gathering_request(
        audience_selection=_selection(
            audience_groups=[{"audience_type": "intro_learners"}]
        )
    )

    shown = await _preview(payload)
    assert sorted(shown.learner_subject_ids) == sorted([LEARNER_1, LEARNER_2])

    # A second intro Classroom appears while she reads the confirmation.
    repo.intro_classroom_ids.append(CLASSROOM_HEALING)

    with pytest.raises(
        studio_classroom_service.ClassroomAudienceConfirmationStaleError
    ) as raised:
        await _save(payload, _confirmation(shown))

    difference = raised.value.difference
    assert [item.learner_subject_id for item in difference.added_learners] == [
        LEARNER_3
    ]
    assert difference.removed_learners == ()
    assert [item.classroom_id for item in difference.added_classrooms] == [
        CLASSROOM_HEALING
    ]
    # Named, not just identified: she reads Classrooms, not uuids.
    assert difference.added_learners[0].classrooms[0].label.startswith("Kurs ")

    # And the same save, confirmed against what is true now, goes through.
    definition = await _save(payload, _confirmation(await _preview(payload)))
    assert definition.criteria["classroom_ids"] == sorted(
        [CLASSROOM_TAROT, CLASSROOM_HEALING]
    )


# 2b. A learner who falls away is reported too, and the save still refuses.
async def test_save_refuses_when_a_learner_falls_away(monkeypatch) -> None:
    repo = _populated_repo()
    _install_repo(monkeypatch, repo)
    payload = _gathering_request(
        audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
    )

    shown = await _preview(payload)
    repo.learners_by_classroom[CLASSROOM_TAROT] = [LEARNER_1]

    with pytest.raises(
        studio_classroom_service.ClassroomAudienceConfirmationStaleError
    ) as raised:
        await _save(payload, _confirmation(shown))

    difference = raised.value.difference
    assert [item.learner_subject_id for item in difference.removed_learners] == [
        LEARNER_2
    ]
    assert difference.added_learners == ()


# 3. Without a confirmation nothing is created. An advisory box is not a control.
async def test_save_without_confirmation_creates_nothing(monkeypatch) -> None:
    _install_repo(monkeypatch, _populated_repo())

    with pytest.raises(
        studio_classroom_service.ClassroomAudienceConfirmationRequiredError
    ):
        await _save(
            _gathering_request(
                audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
            )
        )


# 3b. A confirmation that does not describe its own learner list is not one.
async def test_self_contradicting_confirmation_is_refused(monkeypatch) -> None:
    repo = _populated_repo()
    _install_repo(monkeypatch, repo)
    payload = _gathering_request(
        audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
    )
    shown = await _preview(payload)

    forged = schemas.StudioGatheringAudienceConfirmationRequest(
        audience_fingerprint=shown.audience_fingerprint,
        learner_subject_ids=[LEARNER_4],
        classroom_ids=[CLASSROOM_TAROT],
    )

    with pytest.raises(
        studio_classroom_service.ClassroomAudienceConfirmationMismatchError
    ):
        await _save(payload, forged)


# 4. Nothing ticked is an outcome, not an empty field: she is shown the silent
#    fallback to her current Classroom, with the people in it.
async def test_empty_selection_previews_the_default_audience(monkeypatch) -> None:
    _install_repo(monkeypatch, _populated_repo())

    resolved = await _preview(_gathering_request())

    assert resolved.audience_source == "current_classroom"
    assert resolved.criteria == {"classroom_ids": [CURRENT_CLASSROOM_ID]}
    assert resolved.learner_subject_ids == (LEARNER_1,)
    assert [item.classroom_id for item in resolved.classrooms] == [
        CURRENT_CLASSROOM_ID
    ]

    # An empty selection object reads the same as no selection at all.
    empty = await _preview(_gathering_request(audience_selection=_selection()))
    assert empty.audience_fingerprint == resolved.audience_fingerprint


# 5. The purchase-sourced count is the number that makes her look twice.
async def test_purchase_sourced_learners_are_counted(monkeypatch) -> None:
    _install_repo(
        monkeypatch,
        _populated_repo(purchase_sourced_learner_ids=[LEARNER_2, LEARNER_4]),
    )

    resolved = await _preview(
        _gathering_request(
            audience_selection=_selection(
                course_family_ids=[FAMILY_TAROT, FAMILY_HEALING]
            )
        )
    )

    assert resolved.learner_count == 3
    assert resolved.purchase_sourced_learner_count == 1
    assert resolved.purchase_sourced_learner_ids == (LEARNER_2,)

    by_classroom = {item.classroom_id: item for item in resolved.classrooms}
    assert by_classroom[CLASSROOM_TAROT].learner_count == 2
    assert by_classroom[CLASSROOM_TAROT].purchase_sourced_learner_count == 1
    assert by_classroom[CLASSROOM_HEALING].purchase_sourced_learner_count == 1
    assert LEARNER_4 not in resolved.learner_subject_ids


# 6. The fingerprint is over people, deduped and order-independent.
async def test_fingerprint_is_the_set_not_the_list() -> None:
    ordered = preview_service.fingerprint_for_learner_ids([LEARNER_1, LEARNER_2])
    reversed_with_duplicate = preview_service.fingerprint_for_learner_ids(
        [LEARNER_2, LEARNER_1, LEARNER_2]
    )
    assert ordered == reversed_with_duplicate
    assert ordered != preview_service.fingerprint_for_learner_ids([LEARNER_1])
    assert len(ordered) == 64


# 7. The endpoint answers with the same numbers, through the ownership check the
#    options menu beside it uses.
async def test_preview_endpoint_reports_the_resolved_audience(monkeypatch) -> None:
    _install_repo(
        monkeypatch,
        _populated_repo(purchase_sourced_learner_ids=[LEARNER_2]),
    )
    monkeypatch.setattr(options_service, "pool", _FakePool())

    async def fake_ensure(**kwargs):  # noqa: ANN003
        return None

    monkeypatch.setattr(options_service, "_ensure_teacher_classroom", fake_ensure)

    response = await options_service.read_preview(
        classroom_id=CURRENT_CLASSROOM_ID,
        payload=schemas.StudioGatheringAudiencePreviewRequest(
            audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
        ),
        teacher_id=TEACHER_ID,
    )

    assert response.audience_source == "teacher_selection"
    assert response.learner_count == 2
    assert response.purchase_sourced_learner_count == 1
    assert len(response.audience_fingerprint) == 64
    assert [str(item) for item in response.learner_subject_ids] == sorted(
        [LEARNER_1, LEARNER_2]
    )


# 9. Over HTTP: no confirmation is 428, and a stale one is 409 with the diff.
@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher() -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": TEACHER_ID,
            "email": "teacher@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _gathering_body() -> dict[str, object]:
    return {
        "title": "Budskap och tarot",
        "description": None,
        "starts_at": "2026-08-10T16:00:00Z",
        "duration_minutes": 60,
        "audience_selection": {
            "classroom_ids": [],
            "course_family_ids": [FAMILY_TAROT],
            "audience_groups": [],
        },
    }


async def test_create_route_refuses_without_a_confirmation(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    async def fake_create_gathering(classroom_id, payload, *, teacher_id):
        raise studio_classroom_service.ClassroomAudienceConfirmationRequiredError(
            "audience_confirmation_required"
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_gathering",
        fake_create_gathering,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CURRENT_CLASSROOM_ID}/gatherings",
        json=_gathering_body(),
    )

    assert response.status_code == 428
    assert response.json()["detail"] == "audience_confirmation_required"


async def test_create_route_returns_the_difference_when_it_moved(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    resolved = preview_service.ResolvedAudience(
        audience_type="specific_classrooms",
        criteria={"classroom_ids": [CLASSROOM_TAROT]},
        audience_source="teacher_selection",
        classrooms=(
            preview_service.AudiencePreviewClassroom(
                classroom_id=CLASSROOM_TAROT,
                label="Tarot steg 1",
                learner_count=2,
                purchase_sourced_learner_count=1,
            ),
        ),
        learner_subject_ids=(LEARNER_1, LEARNER_2),
        purchase_sourced_learner_ids=(LEARNER_2,),
        audience_fingerprint=preview_service.fingerprint_for_learner_ids(
            [LEARNER_1, LEARNER_2]
        ),
    )
    difference = preview_service.AudienceDifference(
        added_learners=(
            preview_service.AudienceLearnerDifference(
                learner_subject_id=LEARNER_2,
                classrooms=(
                    preview_service.AudiencePreviewClassroom(
                        classroom_id=CLASSROOM_TAROT,
                        label="Tarot steg 1",
                        learner_count=0,
                        purchase_sourced_learner_count=0,
                    ),
                ),
            ),
        ),
        removed_learners=(),
        added_classrooms=(),
        removed_classrooms=(),
    )

    async def fake_create_gathering(classroom_id, payload, *, teacher_id):
        raise studio_classroom_service.ClassroomAudienceConfirmationStaleError(
            difference,
            resolved=resolved,
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "create_gathering",
        fake_create_gathering,
    )

    body = _gathering_body()
    body["audience_confirmation"] = {
        "audience_fingerprint": preview_service.fingerprint_for_learner_ids(
            [LEARNER_1]
        ),
        "learner_subject_ids": [LEARNER_1],
        "classroom_ids": [CLASSROOM_TAROT],
    }
    response = await async_client.post(
        f"/studio/classrooms/{CURRENT_CLASSROOM_ID}/gatherings",
        json=body,
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "audience_confirmation_stale"
    # The new picture, so she can confirm against what is true now...
    assert detail["audience"]["learner_count"] == 2
    assert detail["audience"]["purchase_sourced_learner_count"] == 1
    # ...and who moved, named with the Classroom they came from.
    added = detail["difference"]["added_learners"]
    assert [item["learner_subject_id"] for item in added] == [LEARNER_2]
    assert added[0]["classrooms"][0]["label"] == "Tarot steg 1"


# 10. The preview and the resolution read the same world through the same door.
async def test_preview_uses_the_resolver_plan(monkeypatch) -> None:
    repo = _populated_repo()
    _install_repo(monkeypatch, repo)

    payload = _gathering_request(
        audience_selection=_selection(course_family_ids=[FAMILY_TAROT])
    )
    resolved = await _preview(payload)

    plan = await audience_resolution_service.plan_for_definition(
        audience_type="specific_classrooms",
        criteria={"classroom_ids": [CLASSROOM_TAROT]},
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )
    assert plan.status == "current"
    assert sorted({row["learner_subject_id"] for row in plan.learners}) == sorted(
        resolved.learner_subject_ids
    )
    # The expansion behind the preview is the one the save runs, not a copy.
    assert expansion.audience_repo is repo
