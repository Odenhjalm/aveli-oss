
from __future__ import annotations

from uuid import uuid4

import pytest

from app import db
from app.repositories import classrooms as classrooms_repo
from app.repositories import courses as courses_repo
from app.services import classroom_projection_service as projection
from tests.test_llp006_home_statement_budget import seed_home_form
from tests.test_llp006_statement_budget import count_checkouts


pytestmark = pytest.mark.anyio("asyncio")

_ROOM = "10000000-0000-4000-8000-000000000001"
_GROUP = "000000-0000-4000-8000-000000000001"
_COURSE = "30000000-0000-4000-8000-000000000001"
_USER = "40000000-0000-4000-8000-000000000001"
_TEACHER = "40000000-0000-4000-8000-000000000002"
_OTHER = "50000000-0000-4000-8000-000000000001"


async def test_batch_repository_rows_equal_original_single_reads():
    form = await seed_home_form(classroom_count=2, course_count=3)
    missing = str(uuid4())
    rooms = [room["classroom_id"] for room in form["rooms"]]
    groups = [room["course_group_id"] for room in form["rooms"]]
    room_keys = [*rooms, rooms[0], missing]
    # PostgreSQL accepts uppercase UUID input and returns canonical lowercase
    # text. The batch is keyed by returned identity, like the other batch reads.
    group_keys = [groups[0].upper(), *groups[1:], groups[0].upper(), missing]
    with count_checkouts() as count:
        classrooms = await classrooms_repo.list_classrooms_by_ids(room_keys)
        families = await courses_repo.list_course_families_by_ids(group_keys)
        course_rows = await courses_repo.list_course_family_courses_by_group_ids(
            group_keys
        )
        learner_participants = (
            await classrooms_repo.list_participants_by_classrooms_subject(
                classroom_ids=room_keys, subject_id=form["learner_id"]
            )
        )
        teacher_participants = (
            await classrooms_repo.list_participants_by_classrooms_subject(
                classroom_ids=room_keys, subject_id=form["teacher_id"]
            )
        )
    assert count["checkouts"] == 5
    for room in [*rooms, missing]:
        assert classrooms.get(room) == await classrooms_repo.get_classroom_by_id(room)
        for subject, participants in (
            (form["learner_id"], learner_participants),
            (form["teacher_id"], teacher_participants),
        ):
            assert participants.get(
                room
            ) == await classrooms_repo.get_participant_by_classroom_subject(
                classroom_id=room, subject_id=subject
            )
    for group in [*groups, missing]:
        assert families.get(group) == await courses_repo.get_course_family(group)
        assert course_rows.get(
            group, []
        ) == await courses_repo.list_course_family_courses(group)
    assert all(
        row["subject_id"] == form["learner_id"] for row in learner_participants.values()
    )
    assert all(
        row["subject_id"] == form["teacher_id"] for row in teacher_participants.values()
    )


async def test_empty_batch_and_empty_facts_do_not_acquire_connections():
    with count_checkouts() as count:
        assert await classrooms_repo.list_classrooms_by_ids([]) == {}
        assert await courses_repo.list_course_families_by_ids([]) == {}
        assert await courses_repo.list_course_family_courses_by_group_ids([]) == {}
        assert (
            await classrooms_repo.list_participants_by_classrooms_subject(
                classroom_ids=[], subject_id=_USER
            )
            == {}
        )
        await projection.build_home_classroom_access_facts(
            user_id=_USER, classroom_ids=[], course_group_ids=[]
        )
    assert count["checkouts"] == 0


def _install_readers(monkeypatch, *, scenario="learner"):
    user_id = (
        _TEACHER
        if scenario in {"teacher", "teacher_blocked", "empty_family_teacher"}
        else _USER
    )
    role = (
        "teacher"
        if scenario
        in {"teacher", "teacher_blocked", "other_teacher", "empty_family_teacher"}
        else "learner"
    )
    course = {
        "id": _COURSE,
        "course_group_id": _GROUP,
        "group_position": 0,
        "slug": "home-course",
        "title": "Home course",
        "teacher_id": _TEACHER,
        "required_enrollment_source": "purchase",
        "visibility": "public",
    }
    state = {
        "classroom": {
            "id": _ROOM,
            "course_group_id": _GROUP,
            "course_id": _COURSE,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        "family": {"id": _GROUP, "teacher_id": _TEACHER},
        "course_rows": [dict(course)],
        "courses": {_COURSE: dict(course)},
        "participant": {
            "classroom_id": _ROOM,
            "subject_id": user_id,
            "participant_role": role,
            "participant_status": "active",
        },
        "enrollment": {"source": "purchase"},
    }
    if scenario == "missing_room":
        state["classroom"] = None
    elif scenario == "closed":
        state["classroom"]["lifecycle_status"] = "archived"
    elif scenario == "missing_group":
        state["classroom"]["course_group_id"] = None
    elif scenario == "missing_family":
        state["family"] = None
    elif scenario == "ambiguous_order":
        state["course_rows"][0]["group_position"] = 2
    elif scenario == "legacy_mismatch":
        state["classroom"]["course_id"] = _OTHER
    elif scenario == "missing_participant":
        state["participant"] = None
    elif scenario in {"blocked", "removed", "archived", "teacher_blocked"}:
        state["participant"]["participant_status"] = (
            "blocked" if scenario == "teacher_blocked" else scenario
        )
    elif scenario in {"no_enrollment", "teacher", "other_teacher"}:
        state["enrollment"] = None
    elif scenario == "missing_course":
        state["courses"] = {}
    elif scenario == "course_group_mismatch":
        state["courses"][_COURSE]["course_group_id"] = _OTHER
    elif scenario == "invalid_progression":
        state["courses"][_COURSE]["group_position"] = "unknown"
    elif scenario == "intro_global_lock":
        state["course_rows"][0]["required_enrollment_source"] = "intro"
        state["courses"][_COURSE]["required_enrollment_source"] = "intro"
        state["enrollment"]["source"] = "intro"
    elif scenario in {"empty_family_teacher", "empty_family_learner"}:
        state["classroom"]["course_id"] = None
        state["course_rows"] = []
        state["courses"] = {}
        state["enrollment"] = None

    async def classroom(classroom_id):
        assert classroom_id == _ROOM
        return state["classroom"]

    async def classrooms(classroom_ids):
        return (
            {_ROOM: state["classroom"]}
            if state["classroom"] is not None and _ROOM in classroom_ids
            else {}
        )

    async def family(group_id):
        assert group_id == _GROUP
        return state["family"]

    async def families(group_ids):
        return (
            {_GROUP: state["family"]}
            if state["family"] is not None and _GROUP in group_ids
            else {}
        )

    async def rows(group_id):
        assert group_id == _GROUP
        return state["course_rows"]

    async def rows_by_group(group_ids):
        return {key: state["course_rows"] if key == _GROUP else [] for key in group_ids}

    async def participant(*, classroom_id, subject_id):
        assert (classroom_id, subject_id) == (_ROOM, user_id)
        return state["participant"]

    async def participants(*, classroom_ids, subject_id):
        assert subject_id == user_id
        return (
            {_ROOM: state["participant"]}
            if state["participant"] is not None and _ROOM in classroom_ids
            else {}
        )

    async def canonical_course(*, course_id):
        return state["courses"].get(course_id)

    async def canonical_courses(course_ids):
        return {
            key: value for key, value in state["courses"].items() if key in course_ids
        }

    async def enrollment(subject_id, course_id):
        assert (subject_id, course_id) == (user_id, _COURSE)
        return state["enrollment"]

    async def enrollments(subject_id, course_ids):
        assert subject_id == user_id
        return (
            {_COURSE: state["enrollment"]}
            if state["enrollment"] is not None and _COURSE in course_ids
            else {}
        )

    async def global_lock(**kwargs):
        assert kwargs["user_id"] == user_id
        return {"selection_locked": True, "selection_lock_reason": "incomplete_drip"}

    for name, reader in (
        ("get_classroom_by_id", classroom),
        ("list_classrooms_by_ids", classrooms),
        ("get_participant_by_classroom_subject", participant),
        ("list_participants_by_classrooms_subject", participants),
    ):
        monkeypatch.setattr(classrooms_repo, name, reader)
    for name, reader in (
        ("get_course_family", family),
        ("list_course_families_by_ids", families),
        ("list_course_family_courses", rows),
        ("list_course_family_courses_by_group_ids", rows_by_group),
    ):
        monkeypatch.setattr(courses_repo, name, reader)
    for name, reader in (
        ("fetch_course", canonical_course),
        ("fetch_courses_by_ids", canonical_courses),
        ("get_course_enrollment", enrollment),
        ("get_course_enrollments_for_courses", enrollments),
    ):
        monkeypatch.setattr(projection.courses_service, name, reader)
    monkeypatch.setattr(
        projection.intro_selection_state, "read_intro_selection_lock", global_lock
    )
    return state, user_id, role


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("learner", "learner_authorized_course"),
        ("teacher", "teacher_course_family_owner"),
        ("other_teacher", "no_authorized_courses"),
        ("missing_room", None),
        ("app_denied", "app_entry_denied"),
        ("closed", "classroom_unavailable"),
        ("missing_group", "course_family_mapping_ambiguous"),
        ("missing_family", "course_family_mapping_ambiguous"),
        ("ambiguous_order", "course_family_mapping_ambiguous"),
        ("legacy_mismatch", "legacy_course_family_mismatch"),
        ("missing_participant", "learner_authorized_course"),
        ("blocked", "participant_hard_denied"),
        ("removed", "participant_hard_denied"),
        ("archived", "participant_hard_denied"),
        ("teacher_blocked", "participant_hard_denied"),
        ("no_enrollment", "no_authorized_courses"),
        ("missing_course", "course_access_unresolved"),
        ("course_group_mismatch", "course_access_unresolved"),
        ("invalid_progression", "course_access_unresolved"),
        ("intro_global_lock", "learner_authorized_course"),
        ("empty_family_teacher", "teacher_course_family_owner"),
        ("empty_family_learner", "no_authorized_courses"),
    ],
)
async def test_batched_decision_and_ordered_events_equal_original(
    monkeypatch, scenario, reason
):
    _, user_id, role = _install_readers(monkeypatch, scenario=scenario)
    events = []
    monkeypatch.setattr(
        projection, "_emit_access_event", lambda **event: events.append(event)
    )
    kwargs = {
        "user_id": user_id,
        "subject_role": role,
        "app_entry_allowed": scenario != "app_denied",
    }
    before = await projection.read_home_classroom_access_summary(_ROOM, **kwargs)
    before_events = list(events)
    events.clear()
    facts = await projection.build_home_classroom_access_facts(
        user_id=user_id, classroom_ids=[_ROOM], course_group_ids=[_GROUP]
    )

    async def forbidden(*args, **kwargs):
        raise AssertionError("batched Home must not fall back to per-room reads")

    for repository, name in (
        (classrooms_repo, "get_classroom_by_id"),
        (classrooms_repo, "get_participant_by_classroom_subject"),
        (courses_repo, "get_course_family"),
        (courses_repo, "list_course_family_courses"),
    ):
        monkeypatch.setattr(repository, name, forbidden)
    after = await projection.read_home_classroom_access_summary(
        _ROOM, access_facts=facts, **kwargs
    )
    assert after == before
    assert events == before_events
    assert (after.access.reason_code if after is not None else None) == reason


async def test_facts_distinguish_missing_rows_from_unrequested_keys(monkeypatch):
    _install_readers(monkeypatch)
    facts = await projection.build_home_classroom_access_facts(
        user_id=_USER, classroom_ids=[_ROOM, _OTHER], course_group_ids=[_GROUP, _OTHER]
    )
    assert facts.classroom(_OTHER) is None
    assert facts.participant(_OTHER, user_id=_USER) is None
    assert facts.family(_OTHER) is None
    assert facts.course_rows(_OTHER) == []
    unknown = str(uuid4())
    for read in (
        lambda: facts.classroom(unknown),
        lambda: facts.participant(unknown, user_id=_USER),
        lambda: facts.family(unknown),
        lambda: facts.course_rows(unknown),
    ):
        with pytest.raises(RuntimeError, match="did not prefetch"):
            read()
    with pytest.raises(RuntimeError, match="did not prefetch"):
        await projection.read_home_classroom_access_summary(
            unknown, user_id=_USER, access_facts=facts
        )


@pytest.mark.parametrize("prefetched", [False, True])
async def test_facts_refuse_another_subject_before_any_summary_read(
    monkeypatch, prefetched
):
    _install_readers(monkeypatch)
    facts = projection.HomeClassroomAccessFacts(user_id=_USER)
    if prefetched:
        await facts.prefetch(classroom_ids=[_ROOM], course_group_ids=[_GROUP])
    with pytest.raises(ValueError, match="different subject"):
        await projection.read_home_classroom_access_summary(
            _ROOM, user_id=_OTHER, access_facts=facts
        )
    with pytest.raises(ValueError, match="different subject"):
        facts.participant(_ROOM, user_id=_OTHER)


async def test_classroom_family_drift_refuses_an_unprefetched_group(monkeypatch):
    state, _, _ = _install_readers(monkeypatch)
    state["classroom"]["course_group_id"] = _OTHER
    facts = await projection.build_home_classroom_access_facts(
        user_id=_USER, classroom_ids=[_ROOM], course_group_ids=[_GROUP]
    )
    with pytest.raises(RuntimeError, match="did not prefetch"):
        await projection.read_home_classroom_access_summary(
            _ROOM, user_id=_USER, access_facts=facts
        )


async def test_failed_batch_is_not_replaced_by_per_room_reads(monkeypatch):
    _install_readers(monkeypatch)

    async def failed_batch(keys):
        raise RuntimeError("family batch unavailable")

    monkeypatch.setattr(courses_repo, "list_course_families_by_ids", failed_batch)
    with pytest.raises(RuntimeError, match="family batch unavailable"):
        await projection.build_home_classroom_access_facts(
            user_id=_USER, classroom_ids=[_ROOM], course_group_ids=[_GROUP]
        )


async def test_new_request_facts_observe_participant_revocation():
    form = await seed_home_form(classroom_count=1, course_count=1)
    room = form["rooms"][0]
    kwargs = {
        "user_id": form["learner_id"],
        "classroom_ids": [room["classroom_id"]],
        "course_group_ids": [room["course_group_id"]],
    }
    first_facts = await projection.build_home_classroom_access_facts(**kwargs)
    first = await projection.read_home_classroom_access_summary(
        room["classroom_id"], user_id=form["learner_id"], access_facts=first_facts
    )
    assert first.access.allowed is True
    async with db.pool.connection() as conn:
        await conn.execute(
            "update app.classroom_participants set participant_status='blocked' "
            "where classroom_id=%s::uuid and subject_id=%s::uuid",
            (room["classroom_id"], form["learner_id"]),
        )
    second_facts = await projection.build_home_classroom_access_facts(**kwargs)
    second = await projection.read_home_classroom_access_summary(
        room["classroom_id"], user_id=form["learner_id"], access_facts=second_facts
    )
    assert second.access.allowed is False
    assert second.access.reason_code == "participant_hard_denied"
    assert second == await projection.read_home_classroom_access_summary(
        room["classroom_id"], user_id=form["learner_id"]
    )
