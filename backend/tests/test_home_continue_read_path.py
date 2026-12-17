from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import db
from app.config import settings
from app.repositories import courses as courses_repo
from app.services import courses_service, home_entry_view_service as home, storage_service
from tests.home_perf_capture import HomePerfCapture
from tests.test_home_entry_view import (
    _cleanup_graph,
    _execute_home_entry_sql,
    _insert_auth_subject,
    _insert_course,
    _insert_enrollment,
    _insert_lessons,
    _record_continue_learning,
)


pytestmark = pytest.mark.anyio("asyncio")

_USER = "10000000-0000-4000-8000-000000000001"
_COURSE = "000000-0000-4000-8000-000000000001"
_LESSON = "30000000-0000-4000-8000-000000000001"
_OTHER = "40000000-0000-4000-8000-000000000001"


@pytest.fixture
async def enrolled_lesson():
    user_id, teacher_id = str(uuid4()), str(uuid4())
    course_ids = []
    media_ids = []
    try:
        for subject, role in ((user_id, "learner"), (teacher_id, "teacher")):
            await _insert_auth_subject(
                user_id=subject, email=f"hem04-{subject}@example.com", role=role
            )
        course = await _insert_course(teacher_id=teacher_id, title="Continue Course")
        course_ids.append(course["id"])
        lessons = await _insert_lessons(course["id"], count=2)
        await _insert_enrollment(
            user_id=user_id, course_id=course["id"],
            granted_at=datetime.now(timezone.utc), current_unlock_position=2,
        )
        await _execute_home_entry_sql(
            """insert into app.lesson_contents (lesson_id, content_markdown)
               values (%s::uuid, %s)
               on conflict (lesson_id) do update
               set content_markdown = excluded.content_markdown""",
            (lessons[0], "Protected lesson content"),
        )
        yield {
            "user_id": user_id, "teacher_id": teacher_id,
            "course": course, "lessons": lessons, "media_ids": media_ids,
        }
    finally:
        await _cleanup_graph(user_ids=[user_id, teacher_id], course_ids=course_ids)
        for media_id in media_ids:
            await _execute_home_entry_sql(
                "delete from app.media_assets where id = %s::uuid", (media_id,)
            )


@pytest.mark.parametrize("explicit_connection", [False, True])
async def test_lean_lesson_access_omits_only_content_and_keeps_default(
    enrolled_lesson, explicit_connection,
):
    subject = enrolled_lesson["user_id"]
    lesson_id = enrolled_lesson["lessons"][0]

    async def compare(**kwargs):
        full = await courses_service.read_canonical_lesson_access(subject, lesson_id, **kwargs)
        lean = await courses_service.read_canonical_lesson_access(
            subject, lesson_id, include_content=False, **kwargs
        )
        assert full["lesson"]["content_markdown"] == "Protected lesson content"
        assert full["can_access"] is True
        expected = deepcopy(full)
        del expected["lesson"]["content_markdown"]
        assert lean == expected
        # The default still returns the content after the lean read.
        again = await courses_service.fetch_lesson(lesson_id, **kwargs)
        assert again == full["lesson"]

    if explicit_connection:
        async with db.pool.connection() as conn:
            await compare(conn=conn)
    else:
        await compare()


async def _seed_published_teacher_avatar_and_cover(form):
    cover_id, avatar_id = str(uuid4()), str(uuid4())
    form["media_ids"].extend([cover_id, avatar_id])
    for media_id, purpose in ((cover_id, "course_cover"), (avatar_id, "profile_media")):
        await _execute_home_entry_sql(
            """insert into app.media_assets (
                   id, media_type, purpose, original_object_path, ingest_format,
                   playback_object_path, playback_format, state
               ) values (%s::uuid, 'image', %s::app.media_purpose, %s, 'png', %s, 'jpg', 'ready')""",
            (media_id, purpose, f"media/{media_id}/source.png", f"media/{media_id}/playback.jpg"),
        )
    await _execute_home_entry_sql(
        """insert into app.profile_media_placements (subject_user_id, media_asset_id, visibility)
           values (%s::uuid, %s::uuid, 'published')""",
        (form["teacher_id"], avatar_id),
    )
    await _execute_home_entry_sql(
        """insert into app.profiles (user_id, display_name, avatar_media_id)
           values (%s::uuid, 'Continue Teacher', %s::uuid)
           on conflict (user_id) do update
           set display_name = excluded.display_name, avatar_media_id = excluded.avatar_media_id""",
        (form["teacher_id"], avatar_id),
    )
    await _execute_home_entry_sql(
        """insert into app.teacher_identities (teacher_id, short_bio, published)
           values (%s::uuid, 'Published teacher', true)""",
        (form["teacher_id"],),
    )
    await _execute_home_entry_sql(
        "update app.courses set cover_media_id = %s::uuid where id = %s::uuid",
        (cover_id, form["course"]["id"]),
    )
    return cover_id, avatar_id


@pytest.mark.parametrize("has_pointer,rich_media", [(False, False), (True, False), (False, True)])
async def test_home_continue_uses_one_physical_checkout_including_start_surface(
    monkeypatch, enrolled_lesson, has_pointer, rich_media,
):
    subject = enrolled_lesson["user_id"]
    course = enrolled_lesson["course"]
    lesson_id = enrolled_lesson["lessons"][0]
    surfaces = []
    if rich_media:
        cover_id, avatar_id = await _seed_published_teacher_avatar_and_cover(enrolled_lesson)
        # Only URL construction is fake. Identity, placement, runtime-media,
        # cover and avatar repositories execute their actual SQL through get_conn.
        monkeypatch.setattr(storage_service, "get_storage_service", lambda bucket: SimpleNamespace(
            public_url=lambda path: f"https://media.example/{path}"
        ))
        monkeypatch.setattr(courses_service, "_course_cover_local_mode_enabled", lambda: False)
        original_base = courses_repo.get_course_entry_view_base

        async def course_base(*args, **kwargs):
            row = await original_base(*args, **kwargs)
            return {**row, "teacher_id": enrolled_lesson["teacher_id"]}

        monkeypatch.setattr(courses_repo, "get_course_entry_view_base", course_base)
        original_surface = courses_service.read_course_entry_view_surface

        async def course_surface(*args, **kwargs):
            surface = await original_surface(*args, **kwargs)
            surfaces.append(surface)
            return surface

        monkeypatch.setattr(courses_service, "read_course_entry_view_surface", course_surface)
    if has_pointer:
        await _record_continue_learning(
            user_id=subject, course_id=course["id"], lesson_id=lesson_id
        )
    lesson_reads = []
    original_lesson = courses_repo.get_lesson

    async def lesson_reader(lesson_id, **kwargs):
        lesson_reads.append((lesson_id, kwargs))
        return await original_lesson(lesson_id, **kwargs)

    monkeypatch.setattr(courses_repo, "get_lesson", lesson_reader)
    capture = HomePerfCapture()
    capture.wrap_phase(monkeypatch, home, "_continue_learning_projection", "continue")
    with capture.install(
        monkeypatch, db.pool, database_url=settings.database_url.unicode_string()
    ):
        response = await home.read_home_entry_view(subject)
    phase = capture.report()["by_phase"]["home/continue"]
    assert phase["pool_acquisition"] == 1
    assert phase["sql"] > 1  # sharing a checkout must not be reported as one query
    assert response.continue_learning.target.model_dump(mode="json") == {
        "course_id": course["id"], "lesson_id": lesson_id,
        "course_title": "Continue Course", "lesson_title": "Lesson 1",
    }
    assert response.continue_learning.status == ("available" if has_pointer else "none")
    assert response.continue_learning.cta.type == "continue"
    assert response.continue_learning.cta.label == ("Fortsätt" if has_pointer else "Börja")
    if has_pointer:
        assert lesson_reads == [(lesson_id, {"include_content": False})]
    else:
        # START retains the full course entry surface instead of using a new shortcut.
        assert lesson_reads == []
    if rich_media:
        assert len(surfaces) == 1
        assert surfaces[0].course.cover.url == f"https://media.example/media/{cover_id}/playback.jpg"
        identity = surfaces[0].course.teacher_identity
        assert identity.display_name == "Continue Teacher"
        assert identity.profile_image_url == f"https://media.example/media/{avatar_id}/playback.jpg"
    async with db.pool.connection() as conn:
        assert conn.autocommit is False


def _install_pointer_access(monkeypatch, access):
    calls = []

    async def pointer(*, user_id):
        assert user_id == _USER
        return {"course_id": _COURSE, "lesson_id": _LESSON}

    async def canonical(user_id, lesson_id, *, include_content=True):
        assert (user_id, lesson_id, include_content) == (_USER, _LESSON, False)
        return access

    async def navigation(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(target_progression_safe=True)

    async def unexpected(*args, **kwargs):
        raise AssertionError("Continue must not repeat the lesson-target lookup")

    async def not_ended(**kwargs):
        return None

    monkeypatch.setattr(home.continue_learning_service, "read_current_continue_learning_pointer", pointer)
    monkeypatch.setattr(courses_service, "read_canonical_lesson_access", canonical)
    monkeypatch.setattr(home.lesson_progression_navigation_service, "read_target_navigation_state", unexpected)
    monkeypatch.setattr(home.lesson_progression_navigation_service, "read_course_navigation_state", navigation)
    monkeypatch.setattr(courses_repo, "get_intro_enrollment_end_state", not_ended)
    return calls


def _valid_access():
    return {
        "can_access": True,
        "course": {"id": _COURSE, "title": "Course", "visibility": "public", "content_ready": True},
        "lesson": {"id": _LESSON, "course_id": _COURSE, "lesson_title": "Lesson"},
    }


@pytest.mark.parametrize(
    "invalid", ["denied", "missing_course", "missing_lesson", "hidden", "unready",
                "course_id", "lesson_id", "lesson_course_id"],
)
async def test_continue_validates_authority_and_pointer_identity_before_navigation(monkeypatch, invalid):
    access = _valid_access()
    if invalid == "denied":
        access["can_access"] = False
    elif invalid.startswith("missing_"):
        access[invalid.removeprefix("missing_")] = None
    elif invalid == "hidden":
        access["course"]["visibility"] = "draft"
    elif invalid == "unready":
        access["course"]["content_ready"] = False
    elif invalid == "course_id":
        access["course"]["id"] = _OTHER
    elif invalid == "lesson_id":
        access["lesson"]["id"] = _OTHER
    else:
        access["lesson"]["course_id"] = _OTHER
    calls = _install_pointer_access(monkeypatch, access)
    projection = await home._continue_learning_projection(_USER)
    assert projection == home._continue_learning_unavailable()
    assert calls == []


async def test_continue_navigation_uses_verified_mapping_and_ended_intro_keeps_start(monkeypatch):
    calls = _install_pointer_access(monkeypatch, _valid_access())
    projection = await home._continue_learning_projection(_USER)
    assert projection.status == "available"
    assert calls == [{"user_id": _USER, "course_id": _COURSE, "target_lesson_id": _LESSON}]
    start_target = home._continue_learning_target(
        course_id=_OTHER, lesson_id=_OTHER, course_title="Start Course", lesson_title="Start Lesson"
    )

    async def ended(**kwargs):
        assert kwargs == {"user_id": _USER, "course_id": _COURSE}
        return {"end_reason": "final_lesson_opened"}

    async def start(user_id):
        assert user_id == _USER
        return start_target

    monkeypatch.setattr(courses_repo, "get_intro_enrollment_end_state", ended)
    monkeypatch.setattr(home, "_latest_enrollment_start_target", start)
    projection = await home._continue_learning_projection(_USER)
    assert projection == home._continue_learning_none(start_target=start_target)
