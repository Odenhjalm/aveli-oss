from __future__ import annotations

import asyncio
import json
import logging
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.logging_context import pop_request_context, push_request_context
from app.routes import courses as course_routes


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"
LESSON_MEDIA_ID = "44444444-4444-4444-4444-444444444444"
MEDIA_ASSET_ID = "55555555-5555-5555-5555-555555555555"
LESSON_DOCUMENT = {
    "schema_version": "lesson_document_v1",
    "blocks": [{"type": "paragraph", "children": [{"text": "Lesson"}]}],
}


@pytest.fixture(autouse=True)
def _skip_continue_learning_side_effect(monkeypatch):
    async def _record_successful_lesson_view_open(**_: object):
        return None

    monkeypatch.setattr(
        course_routes.continue_learning_service,
        "record_successful_lesson_view_open",
        _record_successful_lesson_view_open,
        raising=True,
    )


def _json_payload(response) -> dict:
    return json.loads(response.body.decode("utf-8"))


def _lesson_detail_log_records(caplog):
    return [
        record
        for record in caplog.records
        if getattr(record, "event", None)
        in {
            "LESSON_VIEW_REQUEST_START",
            "LESSON_VIEW_REQUEST_COMPLETE",
            "LESSON_VIEW_REQUEST_FAILED",
            "LESSON_VIEW_REQUEST_CANCELLED",
            "LESSON_VIEW_REQUEST_TIMEOUT",
        }
    ]


def _lesson_view_response(
    *,
    media: list[course_routes.schemas.LessonViewMediaItem] | None = None,
) -> course_routes.schemas.LessonViewResponse:
    return course_routes.schemas.LessonViewResponse(
        lesson=course_routes.schemas.LessonViewLesson(
            id=LESSON_ID,
            course_id=COURSE_ID,
            lesson_title="Lesson",
            position=1,
            content_document=LESSON_DOCUMENT,
        ),
        navigation=course_routes.schemas.LessonViewNavigation(),
        access=course_routes.schemas.LessonViewAccess(
            has_access=True,
            is_enrolled=True,
            is_in_drip=False,
            is_premium=True,
            can_enroll=False,
            can_purchase=False,
        ),
        cta=course_routes.schemas.LessonViewCTA(
            type="continue",
            label="lesson.cta.continue",
            enabled=True,
            action={"type": "continue"},
        ),
        pricing=course_routes.schemas.LessonViewPricing(
            price_amount_cents=12000,
            price_currency="sek",
            formatted="120 SEK",
        ),
        progression=course_routes.schemas.LessonViewProgression(
            unlocked=True,
            reason="available",
        ),
        media=media or [],
    )


async def test_lesson_detail_excludes_non_ready_media(monkeypatch):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response()

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )

    response = await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})

    payload = _json_payload(response)
    assert payload["media"] == []
    assert payload["cta"]["text_id"] == "lesson.cta.continue"
    assert "label" not in payload["cta"]
    assert "text_bundle" not in payload
    assert [bundle["bundle_id"] for bundle in payload["text_bundles"]] == [
        "course_cta.v1",
        "course_lesson.chrome.v1",
    ]


async def test_lesson_detail_logs_request_correlation(monkeypatch, caplog):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response()

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    caplog.set_level(logging.INFO, logger=course_routes.__name__)
    token = push_request_context("req-lesson-detail-success")
    try:
        response = await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})
    finally:
        pop_request_context(token)

    assert _json_payload(response)["lesson"]["id"] == LESSON_ID
    records = _lesson_detail_log_records(caplog)
    assert [record.event for record in records] == [
        "LESSON_VIEW_REQUEST_START",
        "LESSON_VIEW_REQUEST_COMPLETE",
    ]
    start, complete = records
    assert start.request_id == "req-lesson-detail-success"
    assert start.lesson_id == LESSON_ID
    assert start.user_id == USER_ID
    assert start.route == "/courses/lessons/{lesson_id}"
    assert start.method == "GET"
    assert start.status_code is None
    assert complete.request_id == "req-lesson-detail-success"
    assert complete.lesson_id == LESSON_ID
    assert complete.user_id == USER_ID
    assert complete.status_code == 200
    assert complete.duration_ms >= 0
    assert complete.failure_classification is None


async def test_lesson_detail_logs_safe_failure_correlation(monkeypatch, caplog):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        raise HTTPException(status_code=503, detail="canonical surface unavailable")

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    caplog.set_level(logging.INFO, logger=course_routes.__name__)
    token = push_request_context("req-lesson-detail-failure")
    try:
        with pytest.raises(HTTPException) as excinfo:
            await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})
    finally:
        pop_request_context(token)

    assert excinfo.value.status_code == 503
    assert excinfo.value.detail == course_routes._LESSON_CONTENT_UNAVAILABLE_DETAIL
    records = _lesson_detail_log_records(caplog)
    assert [record.event for record in records] == [
        "LESSON_VIEW_REQUEST_START",
        "LESSON_VIEW_REQUEST_FAILED",
    ]
    complete = records[-1]
    assert complete.request_id == "req-lesson-detail-failure"
    assert complete.lesson_id == LESSON_ID
    assert complete.user_id == USER_ID
    assert complete.status_code == 503
    assert complete.duration_ms >= 0
    assert complete.failure_classification == "lesson_content_unavailable"
    assert complete.exception_type == "HTTPException"


async def test_lesson_detail_logs_timeout_correlation(monkeypatch, caplog):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        raise course_routes.courses_service.LessonViewProtectedContentTimeout(
            lesson_id=lesson_id,
            timeout_seconds=12.0,
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    caplog.set_level(logging.INFO, logger=course_routes.__name__)
    token = push_request_context("req-lesson-detail-timeout")
    try:
        with pytest.raises(HTTPException) as excinfo:
            await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})
    finally:
        pop_request_context(token)

    assert excinfo.value.status_code == 504
    assert excinfo.value.detail == course_routes._LESSON_CONTENT_UNAVAILABLE_DETAIL
    records = _lesson_detail_log_records(caplog)
    assert [record.event for record in records] == [
        "LESSON_VIEW_REQUEST_START",
        "LESSON_VIEW_REQUEST_TIMEOUT",
    ]
    terminal = records[-1]
    assert terminal.request_id == "req-lesson-detail-timeout"
    assert terminal.lesson_id == LESSON_ID
    assert terminal.user_id == USER_ID
    assert terminal.stage == "protected_lesson_content"
    assert terminal.status_code == 504
    assert terminal.duration_ms >= 0
    assert terminal.failure_classification == "timeout"
    assert terminal.exception_type == "LessonViewProtectedContentTimeout"


async def test_lesson_detail_logs_cancellation_and_reraises(monkeypatch, caplog):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        raise asyncio.CancelledError

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )
    caplog.set_level(logging.INFO, logger=course_routes.__name__)
    token = push_request_context("req-lesson-detail-cancelled")
    try:
        with pytest.raises(asyncio.CancelledError):
            await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})
    finally:
        pop_request_context(token)

    records = _lesson_detail_log_records(caplog)
    assert [record.event for record in records] == [
        "LESSON_VIEW_REQUEST_START",
        "LESSON_VIEW_REQUEST_CANCELLED",
    ]
    terminal = records[-1]
    assert terminal.request_id == "req-lesson-detail-cancelled"
    assert terminal.lesson_id == LESSON_ID
    assert terminal.user_id == USER_ID
    assert terminal.status_code is None
    assert terminal.duration_ms >= 0
    assert terminal.failure_classification == "cancelled"
    assert terminal.exception_type == "CancelledError"


async def test_lesson_detail_returns_ready_resolved_media(monkeypatch):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response(
            media=[
                course_routes.schemas.LessonViewMediaItem(
                    lesson_media_id=LESSON_MEDIA_ID,
                    position=1,
                    media_type="audio",
                    media=course_routes.schemas.LessonViewMedia(
                        media_id=MEDIA_ASSET_ID,
                        state="ready",
                        resolved_url="https://stream.local/lesson.mp3",
                    ),
                )
            ]
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )

    response = await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})

    payload = _json_payload(response)
    assert len(payload["media"]) == 1
    item = payload["media"][0]
    assert item["lesson_media_id"] == LESSON_MEDIA_ID
    assert item["media_type"] == "audio"
    assert item["media"]["media_id"] == MEDIA_ASSET_ID
    assert item["media"]["state"] == "ready"
    assert item["media"]["resolved_url"] == "https://stream.local/lesson.mp3"
    assert "display_orientation" not in item


async def test_lesson_detail_returns_video_display_orientation_as_sibling(
    monkeypatch,
):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        return _lesson_view_response(
            media=[
                course_routes.schemas.LessonViewMediaItem(
                    lesson_media_id=LESSON_MEDIA_ID,
                    position=1,
                    media_type="video",
                    display_orientation="portrait",
                    media=course_routes.schemas.LessonViewMedia(
                        media_id=MEDIA_ASSET_ID,
                        state="ready",
                        resolved_url="https://stream.local/video.m3u8",
                    ),
                )
            ]
        )

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )

    response = await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})

    payload = _json_payload(response)
    item = payload["media"][0]
    assert item["media_type"] == "video"
    assert item["display_orientation"] == "portrait"
    assert item["media"] == {
        "media_id": MEDIA_ASSET_ID,
        "state": "ready",
        "resolved_url": "https://stream.local/video.m3u8",
    }
    assert "display_orientation" not in item["media"]


async def test_lesson_detail_maps_service_unavailable_to_safe_error(monkeypatch):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is False
        assert teacher_id is None
        raise HTTPException(status_code=503, detail="canonical surface unavailable")

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )

    with pytest.raises(HTTPException) as excinfo:
        await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})

    assert excinfo.value.status_code == 503
    assert excinfo.value.detail == course_routes._LESSON_CONTENT_UNAVAILABLE_DETAIL
    assert "canonical" not in str(excinfo.value.detail).lower()


async def test_lesson_detail_passes_preview_flag_to_service(monkeypatch):
    async def _lesson_view_surface(
        lesson_id: str,
        *,
        user_id: str | None = None,
        preview: bool = False,
        teacher_id: str | None = None,
    ):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        assert preview is True
        assert teacher_id == USER_ID
        return _lesson_view_response()

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _lesson_view_surface,
        raising=True,
    )

    response = await course_routes.lesson_detail(
        LESSON_ID,
        {"id": UUID(USER_ID)},
        preview=True,
    )

    payload = _json_payload(response)
    assert payload["lesson"]["id"] == LESSON_ID
