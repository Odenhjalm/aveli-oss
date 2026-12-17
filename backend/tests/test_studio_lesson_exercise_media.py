from __future__ import annotations

from types import SimpleNamespace
import uuid

import pytest

from app import db
from app.routes import studio
from app.utils import lesson_document_validator
from backend.tests.test_studio_lesson_exercises import (
    auth_header,
    create_exercise,
    create_teacher_course_with_lessons,
    paragraph_document,
    register_user,
    seed_intro_enrollment,
)

pytestmark = pytest.mark.anyio("asyncio")

RAW_MEDIA_RESPONSE_KEYS = {
    "lesson_media_id",
    "storage_url",
    "storage_path",
    "object_path",
    "download_url",
    "signed_url",
    "provider_url",
}


def _payload_keys(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        keys.update(str(key) for key in value)
        for nested in value.values():
            keys.update(_payload_keys(nested))
    elif isinstance(value, list):
        for nested in value:
            keys.update(_payload_keys(nested))
    return keys


def exercise_media_document(
    exercise_media_id: str,
    *,
    media_type: str = "image",
) -> dict[str, object]:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "media",
                "id": "exercise-media-block",
                "media_type": media_type,
                "exercise_media_id": exercise_media_id,
            }
        ],
    }


def lesson_media_document(lesson_media_id: str) -> dict[str, object]:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "media",
                "id": "lesson-media-block",
                "media_type": "image",
                "lesson_media_id": lesson_media_id,
            }
        ],
    }


async def _exercise_context(exercise_id: str) -> tuple[str, str]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select e.lesson_id, l.course_id
                from app.lesson_exercises as e
                join app.lessons as l
                  on l.id = e.lesson_id
                where e.id = %s::uuid
                """,
                (exercise_id,),
            )
            row = await cur.fetchone()
    assert row is not None
    return str(row[0]), str(row[1])


async def _insert_exercise_asset(
    exercise_id: str,
    *,
    media_type: str = "image",
    purpose: str = "lesson_exercise_media",
    ingest_format: str = "png",
    state: str = "uploaded",
    hash_seed: str = "a",
) -> str:
    lesson_id, course_id = await _exercise_context(exercise_id)
    media_asset_id = str(uuid.uuid4())
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.media_assets (
                  id,
                  media_type,
                  purpose,
                  original_object_path,
                  ingest_format,
                  file_size,
                  content_hash_algorithm,
                  content_hash,
                  state,
                  lesson_id,
                  course_id,
                  exercise_id
                )
                values (
                  %s::uuid,
                  %s::app.media_type,
                  %s::app.media_purpose,
                  %s,
                  %s,
                  4,
                  'sha256',
                  repeat(%s, 64),
                  %s::app.media_state,
                  %s::uuid,
                  %s::uuid,
                  %s::uuid
                )
                """,
                (
                    media_asset_id,
                    media_type,
                    purpose,
                    f"media/{media_asset_id}/source",
                    ingest_format,
                    hash_seed,
                    state,
                    lesson_id,
                    course_id,
                    exercise_id,
                ),
            )
            await conn.commit()
    return media_asset_id


async def _create_exercise_media_placement(
    async_client,
    *,
    token: str,
    exercise_id: str,
    media_asset_id: str,
) -> dict[str, object]:
    response = await async_client.post(
        f"/api/exercises/{exercise_id}/media-placements",
        headers=auth_header(token),
        json={"media_asset_id": media_asset_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _content_etag(async_client, *, token: str, exercise_id: str) -> str:
    response = await async_client.get(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    etag = response.headers.get("etag")
    assert etag
    return etag


async def _scalar(query: str, params: tuple[object, ...]) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    assert row is not None
    return int(row[0])


def test_lesson_document_v1_media_validation_is_target_scoped() -> None:
    lesson_media_id = str(uuid.uuid4())
    exercise_media_id = str(uuid.uuid4())

    lesson_document_validator.validate_lesson_document(
        lesson_media_document(lesson_media_id),
        media_rows=[
            {
                "lesson_media_id": lesson_media_id,
                "media_type": "image",
                "state": "uploaded",
            }
        ],
    )
    lesson_document_validator.validate_lesson_document(
        exercise_media_document(exercise_media_id),
        target_type="exercise",
        media_rows=[
            {
                "exercise_media_id": exercise_media_id,
                "media_type": "image",
                "state": "uploaded",
            }
        ],
    )

    with pytest.raises(lesson_document_validator.LessonDocumentValidationError):
        lesson_document_validator.validate_lesson_document(
            exercise_media_document(exercise_media_id),
            media_rows=[],
        )
    with pytest.raises(lesson_document_validator.LessonDocumentValidationError):
        lesson_document_validator.validate_lesson_document(
            lesson_media_document(lesson_media_id),
            target_type="exercise",
            media_rows=[],
        )
    with pytest.raises(lesson_document_validator.LessonDocumentValidationError):
        lesson_document_validator.validate_lesson_document(
            {
                "schema_version": "lesson_document_v1",
                "blocks": [
                    {
                        "type": "media",
                        "id": "both",
                        "media_type": "image",
                        "lesson_media_id": lesson_media_id,
                        "exercise_media_id": exercise_media_id,
                    }
                ],
            },
            target_type="exercise",
            media_rows=[],
        )
    with pytest.raises(lesson_document_validator.LessonDocumentValidationError):
        lesson_document_validator.validate_lesson_document(
            {
                "schema_version": "lesson_document_v1",
                "blocks": [
                    {
                        "type": "media",
                        "id": "missing",
                        "media_type": "image",
                    }
                ],
            },
            target_type="exercise",
            media_rows=[],
        )
    with pytest.raises(lesson_document_validator.LessonDocumentValidationError):
        lesson_document_validator.validate_lesson_document(
            {
                "schema_version": "lesson_document_v1",
                "blocks": [
                    {
                        "type": "media",
                        "id": "wrong-kind",
                        "media_type": "audio",
                        "exercise_media_id": exercise_media_id,
                    }
                ],
            },
            target_type="exercise",
            media_rows=[
                {
                    "exercise_media_id": exercise_media_id,
                    "media_type": "image",
                    "state": "uploaded",
                }
            ],
        )


async def test_exercise_media_upload_url_creates_scoped_asset_without_placement(
    async_client,
    monkeypatch,
):
    class FakeStorage:
        async def create_upload_url(self, *args, **kwargs):
            return SimpleNamespace(url="https://storage.test/upload", headers={})

    monkeypatch.setattr(
        studio.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorage(),
        raising=True,
    )

    token, _, _, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_media_upload",
        lesson_specs=[("Lesson", 1)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Exercise",
        position=1,
    )
    exercise_id = str(exercise["id"])

    response = await async_client.post(
        f"/api/exercises/{exercise_id}/media-assets/upload-url",
        headers=auth_header(token),
        json={
            "media_type": "image",
            "filename": "diagram.png",
            "mime_type": "image/png",
            "size_bytes": 4,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    media_asset_id = payload["media_asset_id"]
    assert payload["asset_state"] == "pending_upload"

    status_response = await async_client.get(
        f"/api/media-assets/{media_asset_id}/status",
        headers=auth_header(token),
    )
    assert status_response.status_code == 200, status_response.text

    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select purpose::text, exercise_id::text
                from app.media_assets
                where id = %s::uuid
                """,
                (media_asset_id,),
            )
            asset_row = await cur.fetchone()
    assert asset_row == ("lesson_exercise_media", exercise_id)
    assert await _scalar(
        "select count(*) from app.lesson_media where media_asset_id = %s::uuid",
        (media_asset_id,),
    ) == 0
    assert await _scalar(
        "select count(*) from app.lesson_exercise_media where media_asset_id = %s::uuid",
        (media_asset_id,),
    ) == 0

    other_token, _, _, _ = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_media_upload_other",
        lesson_specs=[("Other", 1)],
    )
    denied = await async_client.post(
        f"/api/exercises/{exercise_id}/media-assets/upload-url",
        headers=auth_header(other_token),
        json={
            "media_type": "image",
            "filename": "denied.png",
            "mime_type": "image/png",
            "size_bytes": 4,
        },
    )
    assert denied.status_code == 403, denied.text


async def test_exercise_document_media_block_saves_with_exercise_media_id(
    async_client,
):
    token, _, _, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_document_media",
        lesson_specs=[("Lesson", 1)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Document Exercise",
        position=1,
    )
    exercise_id = str(exercise["id"])
    asset_id = await _insert_exercise_asset(
        exercise_id,
        media_type="document",
        ingest_format="pdf",
    )
    placement = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=exercise_id,
        media_asset_id=asset_id,
    )
    exercise_media_id = str(placement["exercise_media_id"])
    assert placement["media_type"] == "document"
    assert "lesson_media_id" not in placement

    document = exercise_media_document(
        exercise_media_id,
        media_type="document",
    )
    etag = await _content_etag(async_client, token=token, exercise_id=exercise_id)
    saved = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": document},
    )

    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "exercise_id": exercise_id,
        "content_document": document,
    }
    block = saved.json()["content_document"]["blocks"][0]
    assert block["exercise_media_id"] == exercise_media_id
    assert "lesson_media_id" not in block

    after = await async_client.get(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
    )
    assert after.status_code == 200, after.text
    payload = after.json()
    assert payload["content_document"] == document
    assert payload["media"][0]["exercise_media_id"] == exercise_media_id
    assert payload["media"][0]["media_type"] == "document"
    assert _payload_keys(payload).isdisjoint(RAW_MEDIA_RESPONSE_KEYS)


async def test_exercise_media_placement_content_refs_and_delete_safety(async_client):
    token, _, _, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_media_refs",
        lesson_specs=[("Lesson", 1)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Exercise",
        position=1,
    )
    other = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Other Exercise",
        position=2,
    )
    exercise_id = str(exercise["id"])
    other_exercise_id = str(other["id"])

    asset_id = await _insert_exercise_asset(exercise_id)
    placement = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=exercise_id,
        media_asset_id=asset_id,
    )
    exercise_media_id = str(placement["exercise_media_id"])
    assert "lesson_media_id" not in placement
    assert await _scalar(
        "select count(*) from app.lesson_media where media_asset_id = %s::uuid",
        (asset_id,),
    ) == 0

    listed = await async_client.get(
        f"/api/exercises/{exercise_id}/media-placements",
        headers=auth_header(token),
    )
    assert listed.status_code == 200, listed.text
    listed_payload = listed.json()
    assert listed_payload["items"][0]["exercise_media_id"] == exercise_media_id
    assert _payload_keys(listed_payload).isdisjoint(RAW_MEDIA_RESPONSE_KEYS)

    read = await async_client.get(
        f"/api/exercise-media-placements/{exercise_media_id}",
        headers=auth_header(token),
    )
    assert read.status_code == 200, read.text
    assert read.json()["exercise_media_id"] == exercise_media_id
    assert _payload_keys(read.json()).isdisjoint(RAW_MEDIA_RESPONSE_KEYS)

    other_token, _, _, _ = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_media_reader_other",
        lesson_specs=[("Other", 1)],
    )
    denied_list = await async_client.get(
        f"/api/exercises/{exercise_id}/media-placements",
        headers=auth_header(other_token),
    )
    assert denied_list.status_code == 403, denied_list.text
    denied_read = await async_client.get(
        f"/api/exercise-media-placements/{exercise_media_id}",
        headers=auth_header(other_token),
    )
    assert denied_read.status_code == 403, denied_read.text

    etag = await _content_etag(async_client, token=token, exercise_id=exercise_id)
    media_save = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": exercise_media_document(exercise_media_id)},
    )
    assert media_save.status_code == 200, media_save.text
    assert media_save.headers.get("etag") != etag

    stale = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": paragraph_document("stale")},
    )
    assert stale.status_code == 412, stale.text

    referenced_delete = await async_client.delete(
        f"/api/exercise-media-placements/{exercise_media_id}",
        headers=auth_header(token),
    )
    assert referenced_delete.status_code == 409, referenced_delete.text

    current_etag = await _content_etag(
        async_client,
        token=token,
        exercise_id=exercise_id,
    )
    lesson_ref = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": current_etag},
        json={"content_document": lesson_media_document(str(uuid.uuid4()))},
    )
    assert lesson_ref.status_code == 400, lesson_ref.text

    other_asset_id = await _insert_exercise_asset(other_exercise_id, hash_seed="b")
    other_placement = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=other_exercise_id,
        media_asset_id=other_asset_id,
    )
    cross_ref = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": current_etag},
        json={
            "content_document": exercise_media_document(
                str(other_placement["exercise_media_id"])
            )
        },
    )
    assert cross_ref.status_code == 400, cross_ref.text

    cleared = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": current_etag},
        json={"content_document": paragraph_document("cleared")},
    )
    assert cleared.status_code == 200, cleared.text

    deleted = await async_client.delete(
        f"/api/exercise-media-placements/{exercise_media_id}",
        headers=auth_header(token),
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True}

    orphan_ref = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={
            **auth_header(token),
            "If-Match": cleared.headers["etag"],
        },
        json={"content_document": exercise_media_document(exercise_media_id)},
    )
    assert orphan_ref.status_code == 400, orphan_ref.text


async def test_exercise_media_reorder_and_delete_remain_allowed_after_enrollment(
    async_client,
):
    token, _, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_media_enroll",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Exercise",
        position=1,
    )
    other_exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Other Exercise",
        position=2,
    )
    exercise_id = str(exercise["id"])
    other_exercise_id = str(other_exercise["id"])

    first = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=exercise_id,
        media_asset_id=await _insert_exercise_asset(exercise_id, hash_seed="c"),
    )
    second = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=exercise_id,
        media_asset_id=await _insert_exercise_asset(exercise_id, hash_seed="d"),
    )
    other = await _create_exercise_media_placement(
        async_client,
        token=token,
        exercise_id=other_exercise_id,
        media_asset_id=await _insert_exercise_asset(other_exercise_id, hash_seed="e"),
    )

    learner_token, learner_id = await register_user(
        async_client,
        f"exercise_media_learner_{uuid.uuid4().hex[:8]}@example.org",
    )
    del learner_token
    await seed_intro_enrollment(course_id, learner_id)

    cross_reorder = await async_client.patch(
        f"/api/exercises/{exercise_id}/media-placements/reorder",
        headers=auth_header(token),
        json={
            "items": [
                {"exercise_media_id": first["exercise_media_id"], "position": 1},
                {"exercise_media_id": other["exercise_media_id"], "position": 2},
            ]
        },
    )
    assert cross_reorder.status_code == 422, cross_reorder.text

    reorder = await async_client.patch(
        f"/api/exercises/{exercise_id}/media-placements/reorder",
        headers=auth_header(token),
        json={
            "items": [
                {"exercise_media_id": second["exercise_media_id"], "position": 1},
                {"exercise_media_id": first["exercise_media_id"], "position": 2},
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert [
        item["exercise_media_id"] for item in reorder.json()["items"]
    ] == [second["exercise_media_id"], first["exercise_media_id"]]

    deleted = await async_client.delete(
        f"/api/exercise-media-placements/{first['exercise_media_id']}",
        headers=auth_header(token),
    )
    assert deleted.status_code == 200, deleted.text

    lesson_positions = await _scalar(
        "select count(*) from app.lessons where course_id = %s::uuid and position in (1, 2)",
        (course_id,),
    )
    assert lesson_positions == 2
    assert await _scalar(
        "select count(*) from app.lesson_exercises where id = %s::uuid and position = 1",
        (exercise_id,),
    ) == 1

    course_lessons = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
    )
    assert course_lessons.status_code == 200, course_lessons.text
    assert all("exercises" not in item for item in course_lessons.json()["items"])
