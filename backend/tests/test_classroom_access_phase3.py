from __future__ import annotations

import inspect

import pytest

from app.services import classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
OTHER_COURSE_GROUP_ID = "88888888-8888-8888-8888-888888888888"
COURSE_A_ID = "22222222-2222-2222-2222-222222222221"
COURSE_B_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


def _classroom_row(
    *,
    course_group_id: str | None = COURSE_GROUP_ID,
    course_id: str | None = COURSE_A_ID,
    lifecycle_status: str = "active",
) -> dict[str, object]:
    return {
        "id": CLASSROOM_ID,
        "course_group_id": course_group_id,
        "course_id": course_id,
        "lesson_id": None,
        "lifecycle_status": lifecycle_status,
    }


def _course_row(
    course_id: str,
    *,
    title: str,
    group_position: int,
    course_group_id: str = COURSE_GROUP_ID,
) -> dict[str, object]:
    return {
        "id": course_id,
        "slug": f"course-{group_position}",
        "title": title,
        "course_group_id": course_group_id,
        "group_position": group_position,
        "visibility": "public",
        "required_enrollment_source": "purchase",
    }


def _course_entry_summary(
    *,
    course_id: str,
    course_slug: str,
    lesson_title: str = "Lesson 1",
    lesson_label: str = "Introduktion",
) -> classroom_projection_service.schemas.CourseEntrySummary:
    return classroom_projection_service.schemas.CourseEntrySummary(
        cover=classroom_projection_service.schemas.CourseEntrySummaryCover(
            url="https://cdn.example/course-cover.jpg",
            alt=f"{lesson_title} cover",
        ),
        lesson_title=lesson_title,
        lesson_label=lesson_label,
        cta=classroom_projection_service.schemas.CourseEntrySummaryCTA(
            label="Fortsätt",
            action=classroom_projection_service.schemas.CourseEntrySummaryCTAAction(
                route=f"/course/{course_slug}",
                course_id=course_id,
                course_slug=course_slug,
            ),
        ),
    )


def _install_access_basis(
    monkeypatch,
    *,
    classroom: dict[str, object] | None = None,
    family_teacher_id: str = TEACHER_ID,
    courses: list[dict[str, object]] | None = None,
    participant: dict[str, object] | None = None,
    accessible_course_ids: set[str] | None = None,
    access_course_group_id: str = COURSE_GROUP_ID,
) -> None:
    async def fake_get_classroom_by_id(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return classroom if classroom is not None else _classroom_row()

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": family_teacher_id}

    async def fake_list_course_family_courses(course_group_id: str):
        assert course_group_id == COURSE_GROUP_ID
        if courses is not None:
            return courses
        return [
            _course_row(COURSE_A_ID, title="First course", group_position=0),
            _course_row(COURSE_B_ID, title="Second course", group_position=1),
        ]

    async def fake_get_participant_by_classroom_subject(
        *,
        classroom_id: str,
        subject_id: str,
    ):
        assert classroom_id == CLASSROOM_ID
        assert subject_id in {USER_ID, TEACHER_ID}
        return participant

    async def fake_read_canonical_course_access(
        user_id: str, course_id: str, **_llp006_kwargs
    ):
        allowed = course_id in (accessible_course_ids or set())
        return {
            "course": {"id": course_id, "course_group_id": access_course_group_id},
            "can_access": allowed,
        }

    async def fake_read_course_entry_summary(
        course_id_or_slug: str,
        user_id_or_subject: object | None = None,
        **_llp006_kwargs,
    ):
        assert user_id_or_subject == USER_ID
        rows = courses or [
            _course_row(COURSE_A_ID, title="First course", group_position=0),
            _course_row(COURSE_B_ID, title="Second course", group_position=1),
        ]
        course = next(
            (
                row
                for row in rows
                if str(row.get("id") or "") == str(course_id_or_slug)
            ),
            None,
        )
        if course is None:
            return None
        return _course_entry_summary(
            course_id=str(course["id"]),
            course_slug=str(course["slug"]),
        )

    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_repo,
        "list_course_family_courses",
        fake_list_course_family_courses,
    )
    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "get_participant_by_classroom_subject",
        fake_get_participant_by_classroom_subject,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_service,
        "read_canonical_course_access",
        fake_read_canonical_course_access,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_service,
        "read_course_entry_summary",
        fake_read_course_entry_summary,
    )


async def test_access_denies_app_entry_before_family_or_course_resolution(
    monkeypatch,
) -> None:
    _install_access_basis(monkeypatch)

    async def forbidden_get_course_family(course_group_id: str):  # pragma: no cover
        raise AssertionError("app-entry denial must precede family lookup")

    monkeypatch.setattr(
        classroom_projection_service.courses_repo,
        "get_course_family",
        forbidden_get_course_family,
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
        app_entry_allowed=False,
    )

    assert evaluation is not None
    assert evaluation.access.model_dump() == {
        "allowed": False,
        "role": None,
        "reason_code": "app_entry_denied",
        "authority_source": "app_entry_authority",
    }
    assert evaluation.authorized_courses == []


async def test_authorized_courses_projection_returns_only_accessible_family_courses(
    monkeypatch,
) -> None:
    _install_access_basis(
        monkeypatch,
        accessible_course_ids={COURSE_A_ID},
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
    )

    assert evaluation is not None
    assert evaluation.access.allowed is True
    assert evaluation.access.role == "learner"
    assert evaluation.access.authority_source == "course_access"
    assert [str(course.course_id) for course in evaluation.authorized_courses] == [
        COURSE_A_ID
    ]
    payload = [course.model_dump(mode="json") for course in evaluation.authorized_courses]
    assert payload == [
        {
            "course_id": COURSE_A_ID,
            "slug": "course-0",
            "title": "First course",
            "group_position": 0,
            "progression_label": "Kurs",
            "entry": {
                "cover": {
                    "url": "https://cdn.example/course-cover.jpg",
                    "alt": "Lesson 1 cover",
                },
                "lesson_title": "Lesson 1",
                "lesson_label": "Introduktion",
                "cta": {
                    "type": "open_course_entry",
                    "label": "Fortsätt",
                    "enabled": True,
                    "reason_code": None,
                    "reason_text": None,
                    "action": {
                        "type": "open_course_entry",
                        "route": "/course/course-0",
                        "course_id": COURSE_A_ID,
                        "course_slug": "course-0",
                    },
                },
            },
            "access_source": "course_access",
        }
    ]
    payload_text = str(payload).lower()
    for forbidden in (
        "lesson_id",
        "lesson_position",
        "progression_state",
        "completion",
        "exercise",
        "media_id",
        "content",
        "provider",
        "storage",
    ):
        assert forbidden not in payload_text


async def test_teacher_access_requires_teacher_role_and_course_family_ownership(
    monkeypatch,
) -> None:
    _install_access_basis(
        monkeypatch,
        accessible_course_ids=set(),
    )

    allowed = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="teacher",
    )
    learner_role = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="learner",
    )

    assert allowed is not None
    assert allowed.access.allowed is True
    assert allowed.access.role == "teacher"
    assert allowed.access.reason_code == "teacher_course_family_owner"
    assert allowed.access.authority_source == "teacher_rights_course_family_ownership"

    assert learner_role is not None
    assert learner_role.access.allowed is False
    assert learner_role.access.reason_code == "no_authorized_courses"


async def test_participant_hard_deny_overrides_teacher_and_course_access(
    monkeypatch,
) -> None:
    _install_access_basis(
        monkeypatch,
        participant={
            "id": "33333333-3333-3333-3333-333333333333",
            "classroom_id": CLASSROOM_ID,
            "subject_id": TEACHER_ID,
            "participant_role": "teacher",
            "participant_status": "blocked",
        },
        accessible_course_ids={COURSE_A_ID},
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="teacher",
    )

    assert evaluation is not None
    assert evaluation.access.allowed is False
    assert evaluation.access.reason_code == "participant_hard_denied"
    assert evaluation.access.authority_source == "classroom_participant_state"
    assert evaluation.authorized_courses == []


async def test_ambiguous_course_family_order_fails_closed(monkeypatch) -> None:
    _install_access_basis(
        monkeypatch,
        courses=[
            _course_row(COURSE_A_ID, title="First course", group_position=0),
            _course_row(COURSE_B_ID, title="Second course", group_position=0),
        ],
        accessible_course_ids={COURSE_A_ID, COURSE_B_ID},
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
    )

    assert evaluation is not None
    assert evaluation.access.allowed is False
    assert evaluation.access.reason_code == "course_family_mapping_ambiguous"
    assert evaluation.authorized_courses == []


async def test_course_access_source_conflict_fails_closed(monkeypatch) -> None:
    _install_access_basis(
        monkeypatch,
        accessible_course_ids={COURSE_A_ID},
        access_course_group_id=OTHER_COURSE_GROUP_ID,
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
    )

    assert evaluation is not None
    assert evaluation.access.allowed is False
    assert evaluation.access.reason_code == "course_access_unresolved"
    assert evaluation.authorized_courses == []


async def test_phase3_access_observability_records_required_evidence(
    monkeypatch,
    caplog,
) -> None:
    _install_access_basis(
        monkeypatch,
        accessible_course_ids={COURSE_A_ID},
    )
    caplog.set_level("INFO", logger=classroom_projection_service.__name__)

    evaluation = await classroom_projection_service.read_classroom_access(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
    )

    assert evaluation is not None
    events = [
        record.classroom_access
        for record in caplog.records
        if hasattr(record, "classroom_access")
    ]
    assert {
        "membership_evaluated",
        "access_evaluated",
        "participant_evaluated",
        "teacher_authority_evaluated",
        "authorized_courses_resolved",
        "authority_source_selected",
    }.issubset({event["event_type"] for event in events})
    assert any(
        event["authority_source"] == "course_access"
        and event["authorized_course_count"] == 1
        for event in events
    )
    assert all(event["course_mutation"] is False for event in events)
    assert all(event["lesson_mutation"] is False for event in events)
    assert all(event["frontend_authority"] is False for event in events)


def test_phase3_access_does_not_implement_future_classroom_surfaces() -> None:
    source = inspect.getsource(classroom_projection_service.read_classroom_access).lower()

    for forbidden in (
        "teacher_board",
        "conversation",
        "course_material",
        "livekit",
        "provider",
        "replay",
        "home",
        "notification",
    ):
        assert forbidden not in source
