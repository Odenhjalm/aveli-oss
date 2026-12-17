"""Add group selections to the existing classroom selection."""

from __future__ import annotations

import pytest

from app import schemas
from app.services import audience_resolution_service
from app.services import gathering_audience_expansion as expansion
from app.services import gathering_audience_options_service as options_service
from app.services import gathering_audience_preview as preview_service
from app.services import studio_classroom_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CURRENT_CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"

FAMILY_TAROT = "cccccccc-cccc-cccc-cccc-cccccccccc01"
FAMILY_HEALING = "cccccccc-cccc-cccc-cccc-cccccccccc02"
FAMILY_ANGELS = "cccccccc-cccc-cccc-cccc-cccccccccc03"

CLASSROOM_TAROT = "dddddddd-dddd-dddd-dddd-dddddddddd01"
CLASSROOM_HEALING = "dddddddd-dddd-dddd-dddd-dddddddddd02"
CLASSROOM_ANGELS = "dddddddd-dddd-dddd-dddd-dddddddddd03"

LEARNER_1 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeee01"
LEARNER_2 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeee02"
LEARNER_3 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeee03"
LEARNER_4 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeee04"
LEARNER_5 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeee05"

FAMILY_CLASSROOMS = {
    FAMILY_TAROT: CLASSROOM_TAROT,
    FAMILY_HEALING: CLASSROOM_HEALING,
    FAMILY_ANGELS: CLASSROOM_ANGELS,
}


class _FakeConn:
    async def commit(self) -> None:  # pragma: no cover - never used here
        return None

    async def rollback(self) -> None:  # pragma: no cover - never used here
        return None


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConn:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


def _classroom_rows(classroom_ids):
    return [
        {
            "classroom_id": classroom_id,
            "reason_code": "test",
            "source_authority": "test",
            "source_snapshot": {},
        }
        for classroom_id in classroom_ids
    ]


class _FakeAudienceRepo:
    """Stands in for `repositories.audience_resolutions`.

    `intro_classroom_ids` is mutable so a test can make the world change between
    the menu read and the save, which is the whole point of expanding late.
    """

    def __init__(
        self,
        *,
        intro_classroom_ids=None,
        learners_by_classroom=None,
        purchase_sourced_learner_ids=None,
    ):
        self.intro_classroom_ids = list(
            intro_classroom_ids
            if intro_classroom_ids is not None
            else [CLASSROOM_TAROT, CLASSROOM_HEALING]
        )
        self.learners_by_classroom = dict(learners_by_classroom or {})
        self.purchase_sourced_learner_ids = set(purchase_sourced_learner_ids or ())
        self.learner_calls: list[list[str]] = []
        self.provenance_calls: list[list[str]] = []
        self.intro_calls = 0

    async def list_active_classrooms_for_ids(self, *, classroom_ids, teacher_id, conn):
        assert teacher_id == TEACHER_ID
        known = set(FAMILY_CLASSROOMS.values()) | {CURRENT_CLASSROOM_ID}
        return _classroom_rows([cid for cid in classroom_ids if cid in known])

    async def list_valid_course_family_ids(self, *, course_family_ids, teacher_id, conn):
        assert teacher_id == TEACHER_ID
        return [item for item in course_family_ids if item in FAMILY_CLASSROOMS]

    async def list_learner_provenance_for_classrooms(
        self, *, classroom_ids, teacher_id, conn
    ):
        assert teacher_id == TEACHER_ID
        self.provenance_calls.append(list(classroom_ids))
        return [
            {
                "classroom_id": classroom_id,
                "classroom_label": f"Kurs {classroom_id[-2:]}",
                "learner_subject_id": learner_id,
                "purchase_sourced": learner_id in self.purchase_sourced_learner_ids,
            }
            for classroom_id in classroom_ids
            for learner_id in self.learners_by_classroom.get(classroom_id, [])
        ]

    async def list_active_classrooms_for_course_families(
        self, *, course_family_ids, teacher_id, reason_code, conn
    ):
        assert teacher_id == TEACHER_ID
        return _classroom_rows(
            [
                FAMILY_CLASSROOMS[family_id]
                for family_id in course_family_ids
                if family_id in FAMILY_CLASSROOMS
            ]
        )

    async def list_active_intro_classrooms(self, *, teacher_id, conn):
        assert teacher_id == TEACHER_ID
        self.intro_calls += 1
        return _classroom_rows(self.intro_classroom_ids)

    async def list_active_progression_classrooms(
        self, *, teacher_id, group_position, conn
    ):
        assert teacher_id == TEACHER_ID
        assert group_position == 1
        return _classroom_rows([CLASSROOM_ANGELS])

    async def list_learners_for_classrooms(
        self, *, classroom_ids, teacher_id, reason_code, conn
    ):
        assert teacher_id == TEACHER_ID
        self.learner_calls.append(list(classroom_ids))
        learners: list[dict[str, object]] = []
        for classroom_id in classroom_ids:
            for learner_id in self.learners_by_classroom.get(classroom_id, []):
                learners.append(
                    {
                        "learner_subject_id": learner_id,
                        "reason_code": reason_code,
                        "source_authority": "test",
                        "source_snapshot": {},
                    }
                )
        return learners


def _install_repo(monkeypatch, repo: _FakeAudienceRepo) -> None:
    """One fake behind all three doors into the CG.3 repository.

    The expansion, the resolver plan and the preview's provenance read all go
    through `repositories.audience_resolutions`; a fake installed behind only
    one of them would let the test pass while the three disagreed.
    """
    monkeypatch.setattr(expansion, "audience_repo", repo)
    monkeypatch.setattr(preview_service, "audience_repo", repo)
    monkeypatch.setattr(audience_resolution_service, "audience_repo", repo)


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


async def _confirmed(payload) -> schemas.StudioClassroomGatheringRequest:
    """The save as the teacher actually makes it: preview, then confirm, then save."""
    resolved = await _preview(payload)
    return payload.model_copy(
        update={
            "audience_confirmation": (
                schemas.StudioGatheringAudienceConfirmationRequest(
                    audience_fingerprint=resolved.audience_fingerprint,
                    learner_subject_ids=list(resolved.learner_subject_ids),
                    classroom_ids=[item.classroom_id for item in resolved.classrooms],
                )
            )
        }
    )


def _empty_confirmation() -> schemas.StudioGatheringAudienceConfirmationRequest:
    """A well-formed confirmation of an empty audience, honestly fingerprinted."""
    return schemas.StudioGatheringAudienceConfirmationRequest(
        audience_fingerprint=preview_service.fingerprint_for_learner_ids([]),
    )


async def _definition_for_confirmed(
    payload,
    confirmation: schemas.StudioGatheringAudienceConfirmationRequest,
) -> schemas.StudioGatheringAudienceDefinitionRequest:
    return await studio_classroom_service._resolved_audience_definition(
        classroom_id=CURRENT_CLASSROOM_ID,
        payload=payload.model_copy(update={"audience_confirmation": confirmation}),
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )


async def _definition_for(payload) -> schemas.StudioGatheringAudienceDefinitionRequest:
    return await studio_classroom_service._resolved_audience_definition(
        classroom_id=CURRENT_CLASSROOM_ID,
        payload=await _confirmed(payload),
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )


# 1. Additive selection: Classrooms and a group option land in one union.
async def test_group_option_fills_the_classroom_selection(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())

    definition = await _definition_for(
        _gathering_request(
            audience_selection=_selection(
                course_family_ids=[FAMILY_ANGELS, FAMILY_TAROT],
                audience_groups=[{"audience_type": "intro_learners"}],
            )
        )
    )

    assert definition.audience_type == "specific_classrooms"
    assert definition.criteria["classroom_ids"] == sorted(
        {CLASSROOM_ANGELS, CLASSROOM_TAROT, CLASSROOM_HEALING}
    )


# 2. Group option alone behaves as it did before: the same Classrooms, one
#    definition, no regression from the additive rewrite.
async def test_group_option_alone_still_covers_its_classrooms(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())

    definition = await _definition_for(
        _gathering_request(
            audience_selection=_selection(
                audience_groups=[{"audience_type": "intro_learners"}]
            )
        )
    )

    assert definition.audience_type == "specific_classrooms"
    assert definition.criteria["classroom_ids"] == sorted(
        {CLASSROOM_TAROT, CLASSROOM_HEALING}
    )


# 3. Course Families alone behave as they did before.
async def test_course_families_alone_still_cover_their_classrooms(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())

    definition = await _definition_for(
        _gathering_request(
            audience_selection=_selection(
                course_family_ids=[FAMILY_HEALING, FAMILY_ANGELS]
            )
        )
    )

    assert definition.criteria["classroom_ids"] == sorted(
        {CLASSROOM_HEALING, CLASSROOM_ANGELS}
    )


# 4. Nothing ticked keeps the pre-existing silent default verbatim: the current
#    Classroom, one id, no expansion. Changing this is a separate governance act.
async def test_empty_selection_keeps_the_current_classroom_default(monkeypatch) -> None:
    repo = _FakeAudienceRepo()
    _install_repo(monkeypatch, repo)

    for payload in (
        _gathering_request(),
        _gathering_request(audience_selection=_selection()),
    ):
        definition = await _definition_for(payload)
        assert definition.audience_type == "specific_classrooms"
        assert definition.criteria == {"classroom_ids": [CURRENT_CLASSROOM_ID]}
    assert repo.intro_calls == 0


# 4b. An explicit definition still wins over the default and is passed through
#     untouched, so existing callers keep working.
async def test_explicit_definition_is_passed_through(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())

    definition = await _definition_for(
        _gathering_request(
            audience={
                "audience_type": "course_families",
                "criteria": {"course_family_ids": [FAMILY_TAROT]},
            }
        )
    )

    assert definition.audience_type == "course_families"
    assert definition.criteria == {"course_family_ids": [FAMILY_TAROT]}


# 5. The expansion runs at save time. A Classroom that becomes an intro
#    Classroom after the teacher's page was rendered is still included.
async def test_expansion_reads_the_world_at_save_time(monkeypatch) -> None:
    repo = _FakeAudienceRepo(intro_classroom_ids=[CLASSROOM_TAROT])
    _install_repo(monkeypatch, repo)

    payload = _gathering_request(
        audience_selection=_selection(
            audience_groups=[{"audience_type": "intro_learners"}]
        )
    )

    # The page was rendered when only one Classroom qualified...
    assert (await _definition_for(payload)).criteria["classroom_ids"] == [
        CLASSROOM_TAROT
    ]

    # ...and a second one appeared while the form sat open.
    repo.intro_classroom_ids.append(CLASSROOM_HEALING)

    definition = await _definition_for(payload)
    assert definition.criteria["classroom_ids"] == sorted(
        {CLASSROOM_TAROT, CLASSROOM_HEALING}
    )


# 6. A Classroom reached by both a ticked Family and a ticked group appears once.
async def test_overlapping_selection_is_deduplicated(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())

    definition = await _definition_for(
        _gathering_request(
            audience_selection=_selection(
                classroom_ids=[CLASSROOM_TAROT],
                course_family_ids=[FAMILY_TAROT, FAMILY_HEALING],
                audience_groups=[
                    {"audience_type": "intro_learners"},
                    {
                        "audience_type": "progression_stage",
                        "criteria": {"stage_code": "step_1", "group_position": 1},
                    },
                ],
            )
        )
    )

    classroom_ids = definition.criteria["classroom_ids"]
    assert classroom_ids == sorted(set(classroom_ids))
    assert classroom_ids == sorted(
        {CLASSROOM_TAROT, CLASSROOM_HEALING, CLASSROOM_ANGELS}
    )


# Fails closed on both sides of the confirmation: the preview refuses to draw a
# picture of an empty selection, and a save that carries a confirmation anyway
# refuses too. Neither quietly narrows to the current Classroom.
async def test_selection_covering_no_classroom_fails_closed(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo(intro_classroom_ids=[]))
    payload = _gathering_request(
        audience_selection=_selection(
            audience_groups=[{"audience_type": "intro_learners"}]
        )
    )

    with pytest.raises(preview_service.AudiencePreviewSelectionError):
        await _preview(payload)

    with pytest.raises(studio_classroom_service.ClassroomScheduleValidationError):
        await _definition_for_confirmed(payload, _empty_confirmation())


async def test_unknown_classroom_is_rejected(monkeypatch) -> None:
    _install_repo(monkeypatch, _FakeAudienceRepo())
    payload = _gathering_request(
        audience_selection=_selection(
            classroom_ids=["eeeeeeee-eeee-eeee-eeee-eeeeeeeeee99"]
        )
    )

    with pytest.raises(preview_service.AudiencePreviewSelectionError):
        await _preview(payload)

    with pytest.raises(studio_classroom_service.ClassroomScheduleValidationError):
        await _definition_for_confirmed(payload, _empty_confirmation())


async def test_group_selector_rejects_non_group_audience_types() -> None:
    with pytest.raises(ValueError):
        _selection(audience_groups=[{"audience_type": "specific_classrooms"}])


# 7. The menu counts coverage on every visit, through the resolver's own
#    repository, and never caches it.
async def test_options_report_freshly_counted_coverage(monkeypatch) -> None:
    repo = _FakeAudienceRepo(
        intro_classroom_ids=[CLASSROOM_TAROT, CLASSROOM_HEALING],
        learners_by_classroom={
            CLASSROOM_TAROT: [LEARNER_1, LEARNER_2],
            CLASSROOM_HEALING: [LEARNER_2, LEARNER_3, LEARNER_4],
        },
    )
    _install_repo(monkeypatch, repo)
    monkeypatch.setattr(options_service, "pool", _FakePool())

    async def fake_ensure(**kwargs):  # noqa: ANN003
        return None

    async def fake_family_options(**kwargs):  # noqa: ANN003
        return [
            {"course_family_id": FAMILY_TAROT, "label": "Tarologi"},
            {"course_family_id": FAMILY_HEALING, "label": "Healing"},
        ]

    async def fake_group_options(**kwargs):  # noqa: ANN003
        return [
            {
                "audience_type": "intro_learners",
                "label": "Alla Introkurser",
                "stage_position": None,
            }
        ]

    monkeypatch.setattr(options_service, "_ensure_teacher_classroom", fake_ensure)
    monkeypatch.setattr(
        options_service.options_repo,
        "list_active_course_family_options",
        fake_family_options,
    )
    monkeypatch.setattr(
        options_service.options_repo,
        "list_audience_group_options",
        fake_group_options,
    )

    response = await options_service.read_options(
        classroom_id=CURRENT_CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )

    tarot = response.course_families[0]
    assert tarot.classroom_count == 1
    assert tarot.learner_count == 2

    intro = response.audience_groups[0]
    assert intro.classroom_count == 2
    assert intro.learner_count == 4

    # A second visit re-counts rather than reusing the first read.
    calls_after_first_visit = len(repo.learner_calls)
    repo.learners_by_classroom[CLASSROOM_TAROT] = [LEARNER_1, LEARNER_2, LEARNER_5]
    second = await options_service.read_options(
        classroom_id=CURRENT_CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )
    assert second.course_families[0].learner_count == 3
    assert second.audience_groups[0].learner_count == 5
    assert len(repo.learner_calls) > calls_after_first_visit


async def test_expansion_uses_the_resolver_stage_parser(monkeypatch) -> None:
    """The `progression_stage` marker is parsed by CG.3's parser, not a copy."""
    repo = _FakeAudienceRepo()
    _install_repo(monkeypatch, repo)

    classroom_ids = await expansion.expand_selection(
        _selection(
            audience_groups=[
                {
                    "audience_type": "progression_stage",
                    "criteria": {"stage_code": "step_1"},
                }
            ]
        ),
        teacher_id=TEACHER_ID,
        conn=_FakeConn(),
    )
    assert classroom_ids == [CLASSROOM_ANGELS]
