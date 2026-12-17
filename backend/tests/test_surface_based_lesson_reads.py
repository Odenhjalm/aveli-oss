from __future__ import annotations

import asyncio
import json
import logging
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.repositories import courses as courses_repo
from app.routes import courses as course_routes
from app.services import courses_service


pytestmark = pytest.mark.anyio("asyncio")


USER_ID = "11111111-1111-1111-1111-111111111111"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"
LESSON_MEDIA_ID = "44444444-4444-4444-4444-444444444444"
MEDIA_ASSET_ID = "55555555-5555-5555-5555-555555555555"
EMPTY_DOCUMENT = {"schema_version": "lesson_document_v1", "blocks": []}
LESSON_CONTENT_SURFACE_ROW_KEYS = [
    "id",
    "course_id",
    "lesson_title",
    "position",
    "content_document",
    "lesson_media_id",
    "media_asset_id",
    "lesson_media_position",
    "lesson_media_display_orientation",
]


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


def test_lesson_view_protected_content_timeout_precedes_frontend_timeout() -> None:
    assert courses_service.LESSON_VIEW_PROTECTED_CONTENT_TIMEOUT_SECONDS < 15.0


async def test_lesson_content_surface_rows_read_rolls_back_and_logs_without_payload(
    monkeypatch,
    caplog,
) -> None:
    connection = _FakeLessonContentSurfaceConnection()
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(connection),
        raising=True,
    )
    caplog.set_level(logging.INFO, logger=courses_repo.__name__)

    rows = await courses_repo.get_lesson_content_surface_rows(
        lesson_id=LESSON_ID,
        user_id=USER_ID,
    )

    assert rows[0]["content_document"] == _document_with_text("do-not-log")
    assert connection.rollback_count == 1
    events = [
        record.event
        for record in caplog.records
        if str(getattr(record, "event", "")).startswith(
            "LESSON_CONTENT_SURFACE_ROWS_READ_"
        )
    ]
    assert events == [
        "LESSON_CONTENT_SURFACE_ROWS_READ_START",
        "LESSON_CONTENT_SURFACE_ROWS_READ_COMPLETE",
    ]
    assert "do-not-log" not in caplog.text


async def test_lesson_content_surface_rows_read_rolls_back_on_failure_and_cancel(
    monkeypatch,
) -> None:
    failed_connection = _FakeLessonContentSurfaceConnection(
        fail_with=RuntimeError("db failed")
    )
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(failed_connection),
        raising=True,
    )

    with pytest.raises(RuntimeError):
        await courses_repo.get_lesson_content_surface_rows(
            lesson_id=LESSON_ID,
            user_id=USER_ID,
        )
    assert failed_connection.rollback_count == 1

    cancelled_connection = _FakeLessonContentSurfaceConnection(
        fail_with=asyncio.CancelledError()
    )
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(cancelled_connection),
        raising=True,
    )

    with pytest.raises(asyncio.CancelledError):
        await courses_repo.get_lesson_content_surface_rows(
            lesson_id=LESSON_ID,
            user_id=USER_ID,
        )
    assert cancelled_connection.rollback_count == 1


async def test_lesson_content_surface_rows_split_no_content_returns_empty(
    monkeypatch,
) -> None:
    connection = _FakeLessonContentSurfaceConnection(
        content_row=None,
        media_rows=[_surface_media_row(position=1)],
    )
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(connection),
        raising=True,
    )

    rows = await courses_repo.get_lesson_content_surface_rows(
        lesson_id=LESSON_ID,
        user_id=USER_ID,
    )

    assert rows == []
    assert connection.rollback_count == 1


async def test_lesson_content_surface_rows_split_content_without_media_returns_null_media(
    monkeypatch,
) -> None:
    connection = _FakeLessonContentSurfaceConnection(media_rows=[])
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(connection),
        raising=True,
    )

    rows = await courses_repo.get_lesson_content_surface_rows(
        lesson_id=LESSON_ID,
        user_id=USER_ID,
    )

    assert len(rows) == 1
    assert list(rows[0]) == LESSON_CONTENT_SURFACE_ROW_KEYS
    assert rows[0]["id"] == LESSON_ID
    assert rows[0]["content_document"] == _document_with_text("do-not-log")
    assert rows[0]["lesson_media_id"] is None
    assert rows[0]["media_asset_id"] is None
    assert rows[0]["lesson_media_position"] is None
    assert rows[0]["lesson_media_display_orientation"] is None
    assert connection.rollback_count == 1


async def test_lesson_content_surface_rows_split_content_with_media_preserves_shape_order(
    monkeypatch,
) -> None:
    media_rows = [
        _surface_media_row(
            lesson_media_id="66666666-6666-6666-6666-666666666666",
            media_asset_id="77777777-7777-7777-7777-777777777777",
            position=1,
            display_orientation="portrait",
        ),
        _surface_media_row(
            lesson_media_id="88888888-8888-8888-8888-888888888888",
            media_asset_id="99999999-9999-9999-9999-999999999999",
            position=2,
            display_orientation="landscape",
        ),
    ]
    connection = _FakeLessonContentSurfaceConnection(media_rows=media_rows)
    monkeypatch.setattr(
        courses_repo,
        "pool",
        _FakeLessonContentSurfacePool(connection),
        raising=True,
    )

    rows = await courses_repo.get_lesson_content_surface_rows(
        lesson_id=LESSON_ID,
        user_id=USER_ID,
    )

    assert [list(row) for row in rows] == [
        LESSON_CONTENT_SURFACE_ROW_KEYS,
        LESSON_CONTENT_SURFACE_ROW_KEYS,
    ]
    assert [row["lesson_media_id"] for row in rows] == [
        media_rows[0]["lesson_media_id"],
        media_rows[1]["lesson_media_id"],
    ]
    assert [row["lesson_media_position"] for row in rows] == [1, 2]
    assert all(row["content_document"] == _document_with_text("do-not-log") for row in rows)
    assert connection.rollback_count == 1


def _json_payload(response) -> dict:
    return json.loads(response.body.decode("utf-8"))


def _document_with_text(text: str) -> dict[str, object]:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [{"type": "paragraph", "children": [{"text": text}]}],
    }


def _surface_content_row() -> dict[str, object]:
    return {
        "id": LESSON_ID,
        "course_id": COURSE_ID,
        "lesson_title": "Lesson",
        "position": 1,
        "content_document": _document_with_text("do-not-log"),
    }


def _surface_media_row(
    *,
    lesson_media_id: str = LESSON_MEDIA_ID,
    media_asset_id: str = MEDIA_ASSET_ID,
    position: int | None = 1,
    display_orientation: str | None = "landscape",
) -> dict[str, object]:
    return {
        "lesson_media_id": lesson_media_id,
        "media_asset_id": media_asset_id,
        "lesson_media_position": position,
        "lesson_media_display_orientation": display_orientation,
    }


class _FakeLessonContentSurfaceCursor:
    def __init__(
        self,
        connection: "_FakeLessonContentSurfaceConnection",
        *,
        fail_with: BaseException | None = None,
    ) -> None:
        self._connection = connection
        self._fail_with = fail_with

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def execute(self, query: str, params: tuple[object, ...]) -> None:
        self._connection.executed.append((query, params))
        if "from app.lesson_content_surface" in query:
            self._connection.last_result = "content"
        elif "from app.lesson_media" in query:
            self._connection.last_result = "media"
        else:
            self._connection.last_result = None
        if self._connection.last_result == "content" and self._fail_with is not None:
            raise self._fail_with

    async def fetchall(self) -> list[dict[str, object]]:
        if self._connection.last_result == "content":
            return (
                [dict(self._connection.content_row)]
                if self._connection.content_row is not None
                else []
            )
        if self._connection.last_result == "media":
            return [dict(row) for row in self._connection.media_rows]
        return []


class _FakeLessonContentSurfaceConnection:
    def __init__(
        self,
        *,
        content_row: dict[str, object] | None = _surface_content_row(),
        media_rows: list[dict[str, object]] | None = None,
        fail_with: BaseException | None = None,
    ) -> None:
        self.executed: list[tuple[str, tuple[object, ...]]] = []
        self.content_row = content_row
        self.media_rows = media_rows if media_rows is not None else []
        self.last_result: str | None = None
        self.rollback_count = 0
        self._fail_with = fail_with

    def cursor(self, **_: object) -> _FakeLessonContentSurfaceCursor:
        return _FakeLessonContentSurfaceCursor(self, fail_with=self._fail_with)

    async def rollback(self) -> None:
        self.rollback_count += 1


class _FakeLessonContentSurfacePool:
    def __init__(self, connection: _FakeLessonContentSurfaceConnection) -> None:
        self._connection = connection

    def connection(self):
        connection = self._connection

        class _ConnectionContext:
            async def __aenter__(self):
                return connection

            async def __aexit__(self, *_: object) -> None:
                return None

        return _ConnectionContext()


async def test_read_protected_lesson_content_surface_uses_surface_rows_and_runtime_media(
    monkeypatch,
) -> None:
    async def _fake_get_surface_rows(*, lesson_id: str, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return [
            {
                "id": LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": "Lesson",
                "position": 1,
                "content_document": _document_with_text("Surface content"),
                "lesson_media_id": LESSON_MEDIA_ID,
                "media_asset_id": MEDIA_ASSET_ID,
                "lesson_media_position": 3,
            }
        ]

    class _Resolution:
        media_type = "audio"
        media_state = "ready"
        media_asset_id = MEDIA_ASSET_ID
        is_playable = True
        playback_mode = courses_service.LessonMediaPlaybackMode.PIPELINE_ASSET

    async def _fake_resolve_lesson_media(lesson_media_id: str, *, emit_logs: bool = False):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert emit_logs is False
        return _Resolution()

    async def _fake_playback(*, lesson_media_id: str, user_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert user_id == USER_ID
        return {"resolved_url": "https://stream.local/lesson.mp3"}

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_content_surface_rows",
        _fake_get_surface_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        _fake_resolve_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_playback_service,
        "resolve_lesson_media_playback",
        _fake_playback,
        raising=True,
    )

    result = await courses_service.read_protected_lesson_content_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert result is not None
    assert result["lesson"]["content_document"] == _document_with_text(
        "Surface content"
    )
    assert result["media"] == [
        {
            "id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 3,
            "media_type": "audio",
            "state": "ready",
            "media": {
                "media_id": MEDIA_ASSET_ID,
                "state": "ready",
                "resolved_url": "https://stream.local/lesson.mp3",
            },
        }
    ]


async def test_read_protected_lesson_video_surface_serializes_display_orientation(
    monkeypatch,
) -> None:
    async def _fake_get_surface_rows(*, lesson_id: str, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return [
            {
                "id": LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": "Lesson",
                "position": 1,
                "content_document": _document_with_text("Surface content"),
                "lesson_media_id": LESSON_MEDIA_ID,
                "media_asset_id": MEDIA_ASSET_ID,
                "lesson_media_position": 3,
                "lesson_media_display_orientation": "portrait",
            }
        ]

    class _Resolution:
        media_type = "video"
        media_state = "ready"
        media_asset_id = MEDIA_ASSET_ID
        is_playable = True
        playback_mode = courses_service.LessonMediaPlaybackMode.PIPELINE_ASSET

    async def _fake_resolve_lesson_media(lesson_media_id: str, *, emit_logs: bool = False):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert emit_logs is False
        return _Resolution()

    async def _fake_playback(*, lesson_media_id: str, user_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert user_id == USER_ID
        return {"resolved_url": "https://stream.local/video.m3u8"}

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_content_surface_rows",
        _fake_get_surface_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        _fake_resolve_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_playback_service,
        "resolve_lesson_media_playback",
        _fake_playback,
        raising=True,
    )

    result = await courses_service.read_protected_lesson_content_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert result is not None
    assert result["media"][0]["media_type"] == "video"
    assert result["media"][0]["display_orientation"] == "portrait"
    assert result["media"][0]["media"] == {
        "media_id": MEDIA_ASSET_ID,
        "state": "ready",
        "resolved_url": "https://stream.local/video.m3u8",
    }
    assert "display_orientation" not in result["media"][0]["media"]


async def test_read_protected_lesson_content_surface_filters_non_ready_media(
    monkeypatch,
) -> None:
    async def _fake_get_surface_rows(*, lesson_id: str, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return [
            {
                "id": LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": "Lesson",
                "position": 1,
                "content_document": _document_with_text("Surface content"),
                "lesson_media_id": LESSON_MEDIA_ID,
                "media_asset_id": MEDIA_ASSET_ID,
                "lesson_media_position": 3,
            }
        ]

    class _Resolution:
        media_type = "audio"
        media_state = "processing"
        media_asset_id = MEDIA_ASSET_ID
        is_playable = False
        playback_mode = courses_service.LessonMediaPlaybackMode.NONE

    async def _fake_resolve_lesson_media(lesson_media_id: str, *, emit_logs: bool = False):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert emit_logs is False
        return _Resolution()

    async def _fake_playback(*, lesson_media_id: str, user_id: str):
        raise AssertionError("non-ready media must not be signed")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_content_surface_rows",
        _fake_get_surface_rows,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        _fake_resolve_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.lesson_playback_service,
        "resolve_lesson_media_playback",
        _fake_playback,
        raising=True,
    )

    result = await courses_service.read_protected_lesson_content_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert result is not None
    assert result["lesson"]["content_document"] == _document_with_text(
        "Surface content"
    )
    assert result["media"] == []


async def test_read_protected_lesson_content_surface_allows_missing_lesson_body(
    monkeypatch,
) -> None:
    async def _fake_get_surface_rows(*, lesson_id: str, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return [
            {
                "id": LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": "Lesson",
                "position": 1,
                "content_document": EMPTY_DOCUMENT,
                "lesson_media_id": None,
                "media_asset_id": None,
                "lesson_media_position": None,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_content_surface_rows",
        _fake_get_surface_rows,
        raising=True,
    )

    result = await courses_service.read_protected_lesson_content_surface(
        LESSON_ID,
        user_id=USER_ID,
    )

    assert result is not None
    assert result["lesson"]["content_document"] == EMPTY_DOCUMENT
    assert result["media"] == []


async def test_read_protected_lesson_content_surface_rejects_malformed_lesson_row(
    monkeypatch,
) -> None:
    async def _fake_get_surface_rows(*, lesson_id: str, user_id: str):
        assert lesson_id == LESSON_ID
        assert user_id == USER_ID
        return [
            {
                "id": LESSON_ID,
                "course_id": COURSE_ID,
                "lesson_title": None,
                "position": 1,
                "content_document": _document_with_text("Surface content"),
                "lesson_media_id": None,
                "media_asset_id": None,
                "lesson_media_position": None,
            }
        ]

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_lesson_content_surface_rows",
        _fake_get_surface_rows,
        raising=True,
    )

    with pytest.raises(HTTPException) as excinfo:
        await courses_service.read_protected_lesson_content_surface(
            LESSON_ID,
            user_id=USER_ID,
        )

    assert excinfo.value.status_code == 503


async def test_lesson_detail_uses_lesson_view_surface_projection(monkeypatch):
    async def _fake_lesson_view_surface(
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
        return course_routes.schemas.LessonViewResponse(
            lesson=course_routes.schemas.LessonViewLesson(
                id=LESSON_ID,
                course_id=COURSE_ID,
                lesson_title="Lesson",
                position=1,
                content_document=_document_with_text("Surface content"),
            ),
            navigation=course_routes.schemas.LessonViewNavigation(
                previous_lesson_id=None,
                next_lesson_id=None,
            ),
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
            media=[],
        )

    async def _fail_raw_lessons(course_id: str):
        raise AssertionError("raw list_course_lessons must not back mounted lesson reads")

    async def _fail_raw_media(
        lesson_id: str,
        *,
        mode: str | None = None,
        user_id: str | None = None,
    ):
        raise AssertionError("raw list_lesson_media must not back mounted lesson reads")

    monkeypatch.setattr(
        course_routes.courses_service,
        "read_lesson_view_surface",
        _fake_lesson_view_surface,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "list_course_lessons",
        _fail_raw_lessons,
        raising=True,
    )
    monkeypatch.setattr(
        course_routes.courses_service,
        "list_lesson_media",
        _fail_raw_media,
        raising=True,
    )

    response = await course_routes.lesson_detail(LESSON_ID, {"id": UUID(USER_ID)})

    payload = _json_payload(response)
    assert payload["lesson"]["content_document"] == _document_with_text(
        "Surface content"
    )
    assert payload["lesson"]["course_id"] == COURSE_ID
    assert payload["access"]["has_access"] is True
    assert payload["navigation"]["previous_lesson_id"] is None
    assert payload["navigation"]["next_lesson_id"] is None
    assert payload["media"] == []
    assert payload["cta"]["text_id"] == "lesson.cta.continue"
    assert "label" not in payload["cta"]
    assert "text_bundle" not in payload
