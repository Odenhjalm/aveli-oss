
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from app import schemas


IDENTIFIER = "10000000-0000-4000-8000-000000000001"
TIMESTAMP = "2026-09-12T10:00:00Z"
MOMENT = datetime(2026, 9, 12, 10, tzinfo=timezone.utc)


def _payloads():
    media = {"media_id": IDENTIFIER, "state": "ready", "resolved_url": "/media/example"}
    exercise_media = {
        "exercise_media_id": IDENTIFIER,
        "position": 1,
        "media_type": "audio",
        "media": media,
    }
    return {
        schemas.CourseAccessLessonReleaseProjection: {
            "source_id": "course_access:lesson_release:example",
            "course_id": IDENTIFIER,
            "enrollment_id": IDENTIFIER,
            "lesson_id": IDENTIFIER,
            "lesson_position": 1,
            "state": "locked_by_drip",
            "reason_code": "drip_locked",
            "unlock_at": TIMESTAMP,
            "display_unlock_at": TIMESTAMP,
            "message_text_id": "example",
            "message_args": {"display_unlock_at": TIMESTAMP},
            "action": {"type": "none", "enabled": False, "target": None},
        },
        schemas.CourseEntryLessonShell: {
            "id": IDENTIFIER,
            "lesson_title": "Lektion",
            "position": 1,
            "availability": {"state": "unlocked", "can_open": True},
            "progression": {"state": "completed", "completed_at": TIMESTAMP},
        },
        schemas.CourseEntryNextRecommendedLesson: {
            "id": IDENTIFIER, "lesson_title": "Lektion", "position": 1,
        },
        schemas.CourseEntryCourseEnd: {
            "ended_at": TIMESTAMP,
            "cause": "opened_final_lesson",
            "heading": "Kursens slut",
            "body": "Kursen har tagit slut.",
        },
        schemas.CourseEntryCourse: {
            "id": IDENTIFIER,
            "slug": "example",
            "title": "Kurs",
            "description": "Beskrivning",
            "teacher_identity": {
                "teacher_id": IDENTIFIER,
                "display_name": "Lärare",
                "profile_path": "/teacher/example",
            },
            "cover": {"url": "/cover/example", "alt": "Omslag"},
            "required_enrollment_source": "intro",
            "is_premium": False,
            "price_amount_cents": 13000,
            "price_currency": "sek",
            "sellable": True,
        },
        schemas.LessonViewLesson: {
            "id": IDENTIFIER,
            "course_id": IDENTIFIER,
            "lesson_title": "Lektion",
            "position": 1,
            "content_document": {"type": "doc", "content": []},
        },
        schemas.LessonViewNavigation: {
            "previous_lesson_id": IDENTIFIER, "next_lesson_id": None,
        },
        schemas.LessonViewMediaItem: {
            "lesson_media_id": IDENTIFIER,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "media": media,
        },
        schemas.LessonViewExercise: {
            "exercise_id": IDENTIFIER,
            "lesson_id": IDENTIFIER,
            "exercise_title": "Övning",
            "position": 1,
            "progression": {"unlocked": True, "reason": "available"},
            "media": [exercise_media],
        },
        schemas.LessonViewExerciseMediaItem: exercise_media,
    }


def _valid_cases():
    for schema, payload in _payloads().items():
        yield pytest.param(schema, payload, id=f"{schema.__name__}-raw")

        # Include the already typed nested values passed by the real service.
        typed = schema(**deepcopy(payload))
        typed_payload = typed.model_dump()
        for field_name in ("availability", "progression", "action", "cover", "teacher_identity", "media"):
            if field_name in payload:
                typed_payload[field_name] = getattr(typed, field_name)
        yield pytest.param(schema, typed_payload, id=f"{schema.__name__}-typed")

    course_end = _payloads()[schemas.CourseEntryCourseEnd]
    yield pytest.param(
        schemas.CourseEntryCourseEnd,
        {**course_end, "cause": "final_unlock_timeout", "ended_at": MOMENT},
        id="course-end-timeout-datetime",
    )
    yield pytest.param(
        schemas.LessonViewNavigation,
        {"previous_lesson_id": None, "next_lesson_id": IDENTIFIER},
        id="navigation-optional-previous",
    )
    media = _payloads()[schemas.LessonViewMediaItem]
    for media_type, orientation in (
        ("video", "landscape"), ("audio", None), ("image", None), ("document", None),
    ):
        yield pytest.param(
            schemas.LessonViewMediaItem,
            {**media, "media_type": media_type, "display_orientation": orientation},
            id=f"lesson-media-{media_type}-{orientation}",
        )


@pytest.mark.parametrize("schema,payload", list(_valid_cases()))
def test_raw_validation_preserves_constructor_values_and_serialization(schema, payload):
    previous = schema(**deepcopy(payload))
    current = schema.model_validate(dict(deepcopy(payload)))

    assert current == previous
    assert current.model_fields_set == previous.model_fields_set
    assert current.model_dump() == previous.model_dump()
    assert current.model_dump(mode="json") == previous.model_dump(mode="json")
    assert current.model_dump_json() == previous.model_dump_json()
    if schema is schemas.CourseEntryNextRecommendedLesson:
        assert current.id == UUID(IDENTIFIER)
    if schema is schemas.CourseEntryCourseEnd:
        assert current.ended_at == MOMENT
    if schema is schemas.LessonViewMediaItem:
        if payload["media_type"] == "video":
            assert current.model_dump()["display_orientation"] == payload["display_orientation"]
        else:
            assert "display_orientation" not in current.model_dump()
            assert "display_orientation" not in current.model_dump(mode="json")
            assert "display_orientation" not in current.model_dump_json()


def _invalid_cases():
    for schema, payload in _payloads().items():
        yield pytest.param(schema, {**payload, "unexpected_field": True}, id=f"{schema.__name__}-extra")
        for field_name, field in schema.model_fields.items():
            if field.is_required():
                yield pytest.param(
                    schema, {**payload, field_name: None}, id=f"{schema.__name__}-{field_name}-none",
                )
                break
        uuid_field = next((name for name, value in payload.items() if value == IDENTIFIER), None)
        if uuid_field is not None:
            yield pytest.param(
                schema, {**payload, uuid_field: "not-a-uuid"}, id=f"{schema.__name__}-invalid-uuid",
            )

    overrides = (
        (schemas.CourseAccessLessonReleaseProjection, {"state": "unknown"}, "release-literal"),
        (schemas.CourseAccessLessonReleaseProjection, {"reason_code": "access_missing"}, "release-state-reason"),
        (schemas.CourseAccessLessonReleaseProjection, {"unlock_at": None}, "release-missing-unlock"),
        (schemas.CourseAccessLessonReleaseProjection, {"unlock_at": "not-a-date"}, "release-invalid-date"),
        (schemas.CourseAccessLessonReleaseProjection, {"message_args": {}}, "release-missing-message-arg"),
        (
            schemas.CourseAccessLessonReleaseProjection,
            {"action": {"type": "none", "enabled": True}}, "release-action-invariant",
        ),
        (
            schemas.CourseEntryLessonShell,
            {"progression": {"state": "unknown"}}, "lesson-progression-literal",
        ),
        (schemas.CourseEntryCourseEnd, {"cause": "unknown"}, "course-end-literal"),
        (schemas.CourseEntryCourseEnd, {"ended_at": "not-a-date"}, "course-end-invalid-date"),
        (schemas.CourseEntryCourse, {"required_enrollment_source": "unknown"}, "course-source-literal"),
        (schemas.CourseEntryCourse, {"price_currency": "SEK"}, "course-currency-validator"),
        (schemas.LessonViewMediaItem, {"media_type": "unknown"}, "lesson-media-literal"),
        (schemas.LessonViewMediaItem, {"display_orientation": None}, "video-missing-orientation"),
        (schemas.LessonViewMediaItem, {"display_orientation": "square"}, "video-invalid-orientation"),
        (schemas.LessonViewMediaItem, {"media_type": "audio"}, "audio-forbidden-orientation"),
        (
            schemas.LessonViewMediaItem,
            {"media": {"media_id": IDENTIFIER, "state": "ready", "unexpected_field": True}}, "nested-media-extra",
        ),
        (schemas.LessonViewExerciseMediaItem, {"media_type": "unknown"}, "exercise-media-literal"),
        (
            schemas.LessonViewExercise,
            {"progression": {"unlocked": True, "reason": "unknown"}}, "exercise-progression-literal",
        ),
    )
    for schema, override, name in overrides:
        yield pytest.param(schema, {**_payloads()[schema], **override}, id=name)


def _comparable_error_value(value):
    # After-validators create distinct ValueError instances. Compare their full
    # type and arguments; retain every error field, location, input and context.
    if isinstance(value, BaseException):
        return (type(value), _comparable_error_value(value.args))
    if isinstance(value, dict):
        return {key: _comparable_error_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_comparable_error_value(item) for item in value)
    return value


@pytest.mark.parametrize("schema,payload", list(_invalid_cases()))
def test_raw_validation_preserves_constructor_validation_errors(schema, payload):
    with pytest.raises(ValidationError) as previous:
        schema(**deepcopy(payload))
    with pytest.raises(ValidationError) as current:
        schema.model_validate(dict(deepcopy(payload)))

    assert _comparable_error_value(current.value.errors()) == _comparable_error_value(previous.value.errors())
    assert current.value.json() == previous.value.json()
    assert current.value.error_count() == previous.value.error_count()
