from __future__ import annotations

import uuid
from urllib.parse import urlparse

import pytest

from app import db, models
from app.config import settings
from app.repositories import courses as courses_repo
from app.repositories import media_assets as media_assets_repo

from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


def test_backend_suite_is_bound_to_a_local_nonproduction_database() -> None:
    database_url = settings.database_url.unicode_string()
    parsed = urlparse(database_url)

    assert (parsed.hostname or "").lower() in {
        "127.0.0.1",
        "localhost",
        "::1",
        "db",
        "host.docker.internal",
    }
    assert settings.cloud_runtime is False
    assert settings.mcp_production_mode is False


async def test_lesson_media_test_data_uses_terminal_placement_authority(
    async_client,
) -> None:
    _, user_id, _ = await register_user(async_client)
    family_id: str | None = None
    course_id: str | None = None
    media_asset_id: str | None = None

    try:
        family = await courses_repo.create_course_family(
            teacher_id=user_id,
            name=f"Isolated Family {uuid.uuid4().hex[:10]}",
        )
        family_id = str(family["id"])
        course = await courses_repo.create_course(
            {
                "title": "Isolated Test Course",
                "slug": f"isolated-{uuid.uuid4().hex[:10]}",
                "teacher_id": user_id,
                "course_group_id": family_id,
                "required_enrollment_source": None,
                "is_published": False,
                "price_amount_cents": None,
                "currency": "sek",
                "drip_enabled": False,
                "drip_interval_days": None,
            }
        )
        assert course is not None
        course_id = str(course["id"])

        lesson = await courses_repo.create_lesson(
            lesson_id=None,
            course_id=course_id,
            lesson_title="Isolated Lesson",
            content_markdown="# Lesson",
            position=1,
        )
        assert lesson is not None
        lesson_id = str(lesson["id"])

        media_asset = await media_assets_repo.create_media_asset(
            media_asset_id=str(uuid.uuid4()),
            owner_user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
            media_type="audio",
            purpose="lesson_media",
            ingest_format="wav",
            original_object_path=(
                f"media/source/audio/courses/{course_id}/lessons/"
                f"{lesson_id}/isolated.wav"
            ),
            original_filename="isolated.wav",
            state="pending_upload",
        )
        assert media_asset is not None
        media_asset_id = str(media_asset["id"])

        placement = await models.add_lesson_media_entry(
            lesson_id=lesson_id,
            kind="audio",
            storage_path=None,
            storage_bucket="course-media",
            media_id=None,
            media_asset_id=media_asset_id,
            position=1,
            duration_seconds=None,
        )
        assert placement is not None
        assert {
            "lesson_id": str(placement["lesson_id"]),
            "media_asset_id": str(placement["media_asset_id"]),
            "position": int(placement["position"]),
            "kind": str(placement["kind"]),
        } == {
            "lesson_id": lesson_id,
            "media_asset_id": media_asset_id,
            "position": 1,
            "kind": "audio",
        }

        with db.use_test_session(None):
            projection = await models.get_media(str(placement["id"]))
        assert projection is not None
        assert str(projection["media_asset_id"]) == media_asset_id
    finally:
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                if course_id is not None:
                    await cur.execute(
                        "DELETE FROM app.courses WHERE id = %s::uuid",
                        (course_id,),
                    )
                if media_asset_id is not None:
                    await cur.execute(
                        "DELETE FROM app.media_assets WHERE id = %s::uuid",
                        (media_asset_id,),
                    )
                if family_id is not None:
                    await cur.execute(
                        "DELETE FROM app.course_families WHERE id = %s::uuid",
                        (family_id,),
                    )
                await cur.execute("DELETE FROM auth.users WHERE id = %s::uuid", (user_id,))
                await conn.commit()
