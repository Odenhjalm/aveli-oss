from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest

from backend.tests.test_baseline_v2_lesson_exercise_substrate import (
    _apply_baseline_v2_slots,
    _baseline_v2_connection,
    _create_enrollment,
    _insert_course,
    _insert_exercise,
    _insert_lesson,
)


def _exercise_context(conn: psycopg.Connection, *, slug: str) -> tuple[str, str, str]:
    course_id = str(uuid4())
    _insert_course(conn, course_id=course_id, slug=slug)
    lesson_id = _insert_lesson(conn, course_id=course_id, position=1)
    exercise_id = _insert_exercise(conn, lesson_id=lesson_id)
    return course_id, lesson_id, exercise_id


def _insert_asset(
    conn: psycopg.Connection,
    *,
    purpose: str,
    exercise_id: str | None = None,
    media_type: str = "image",
    ingest_format: str = "png",
    original_object_path: str | None = None,
    hash_seed: str = "a",
) -> str:
    media_asset_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.media_assets (
              id,
              media_type,
              purpose,
              original_object_path,
              ingest_format,
              file_size,
              content_hash_algorithm,
              content_hash,
              exercise_id
            )
            VALUES (
              %s,
              %s,
              %s,
              %s,
              %s,
              4,
              'sha256',
              repeat(%s, 64),
              %s
            )
            """,
            (
                media_asset_id,
                media_type,
                purpose,
                original_object_path
                or f"exercise-media/{media_asset_id}/source.{ingest_format}",
                ingest_format,
                hash_seed,
                exercise_id,
            ),
        )
    return media_asset_id


def _transition(
    conn: psycopg.Connection,
    media_asset_id: str,
    state: str,
    *,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
    failure_reason: str | None = None,
    transitioned_at: datetime | None = None,
) -> dict[str, object]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              id::text,
              state::text,
              playback_object_path,
              playback_format,
              failure_reason,
              processing_locked_at,
              next_retry_at
            FROM app.canonical_worker_transition_media_asset(
              %s::uuid,
              %s::app.media_state,
              %s,
              %s,
              NULL,
              NULL,
              %s,
              COALESCE(%s, clock_timestamp())
            )
            """,
            (
                media_asset_id,
                state,
                playback_object_path,
                playback_format,
                failure_reason,
                transitioned_at,
            ),
        )
        row = cur.fetchone()
    assert row is not None
    return {
        "id": row[0],
        "state": row[1],
        "playback_object_path": row[2],
        "playback_format": row[3],
        "failure_reason": row[4],
        "processing_locked_at": row[5],
        "next_retry_at": row[6],
    }


def _mark_ready(
    conn: psycopg.Connection,
    media_asset_id: str,
    *,
    playback_format: str,
    playback_object_path: str | None = None,
) -> dict[str, object]:
    _transition(conn, media_asset_id, "uploaded")
    _transition(conn, media_asset_id, "processing")
    return _transition(
        conn,
        media_asset_id,
        "ready",
        playback_object_path=playback_object_path
        or f"media/{media_asset_id}/playback/output.{playback_format}",
        playback_format=playback_format,
    )


def test_media_purpose_and_exercise_upload_scope_binding() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        _, _, exercise_id = _exercise_context(conn, slug="exercise-media-purpose")

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT enumlabel
                FROM pg_enum
                WHERE enumtypid = 'app.media_purpose'::regtype
                  AND enumlabel IN ('lesson_media', 'lesson_exercise_media')
                ORDER BY enumlabel
                """
            )
            assert [row[0] for row in cur.fetchall()] == [
                "lesson_exercise_media",
                "lesson_media",
            ]

            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'app'
                  AND table_name = 'media_assets'
                  AND column_name = 'exercise_id'
                """
            )
            assert cur.fetchone() == ("exercise_id",)

        with pytest.raises(psycopg.Error, match="lesson_exercise_media assets require exercise_id"):
            _insert_asset(conn, purpose="lesson_exercise_media")

        with pytest.raises(psycopg.Error, match="only lesson_exercise_media assets may carry exercise_id"):
            _insert_asset(conn, purpose="lesson_media", exercise_id=exercise_id)

        media_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
        )

        with pytest.raises(
            psycopg.Error,
            match="canonical media identity fields are immutable after insert",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.media_assets
                       SET exercise_id = %s
                     WHERE id = %s
                    """,
                    (str(uuid4()), media_asset_id),
                )


def test_lesson_exercise_media_placement_scope_and_lesson_media_isolation() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        _, lesson_id, exercise_id = _exercise_context(conn, slug="exercise-media-scope")
        other_exercise_id = _insert_exercise(conn, lesson_id=lesson_id, position=2)

        exercise_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
        )
        other_exercise_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=other_exercise_id,
            hash_seed="b",
        )
        lesson_asset_id = _insert_asset(conn, purpose="lesson_media", hash_seed="c")

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_media (
                  exercise_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                RETURNING id
                """,
                (exercise_id, exercise_asset_id),
            )
            placement_id = cur.fetchone()[0]

        with pytest.raises(
            psycopg.Error,
            match="lesson exercise media must have purpose lesson_exercise_media",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_media (
                      exercise_id,
                      media_asset_id,
                      position
                    )
                    VALUES (%s, %s, 2)
                    """,
                    (exercise_id, lesson_asset_id),
                )

        with pytest.raises(
            psycopg.Error,
            match="lesson exercise media asset is scoped to a different exercise",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.lesson_exercise_media
                       SET media_asset_id = %s
                     WHERE id = %s
                    """,
                    (other_exercise_asset_id, placement_id),
                )

        with pytest.raises(psycopg.Error, match="lesson media must have purpose lesson_media"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_media (
                      lesson_id,
                      media_asset_id,
                      position
                    )
                    VALUES (%s, %s, 1)
                    """,
                    (lesson_id, exercise_asset_id),
                )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_media (
                  lesson_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                RETURNING id
                """,
                (lesson_id, lesson_asset_id),
            )
            assert cur.fetchone()[0] is not None


def test_exercise_media_edits_remain_allowed_after_enrollment() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        course_id, _, exercise_id = _exercise_context(conn, slug="exercise-media-post-enroll")
        media_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
        )
        _create_enrollment(conn, user_id=str(uuid4()), course_id=course_id)

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_media (
                  exercise_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                RETURNING id
                """,
                (exercise_id, media_asset_id),
            )
            placement_id = cur.fetchone()[0]

            cur.execute(
                """
                UPDATE app.lesson_exercise_media
                   SET position = 2
                 WHERE id = %s
                RETURNING position
                """,
                (placement_id,),
            )
            assert cur.fetchone()[0] == 2

            cur.execute("DELETE FROM app.lesson_exercise_media WHERE id = %s", (placement_id,))


def test_exercise_media_reference_blocks_asset_delete_until_placement_removed() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        _, _, exercise_id = _exercise_context(conn, slug="exercise-media-lifecycle")
        media_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_media (
                  exercise_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                RETURNING id
                """,
                (exercise_id, media_asset_id),
            )
            placement_id = cur.fetchone()[0]

        with pytest.raises(psycopg.Error, match="lesson_exercise_media_media_asset_id_fkey"):
            with conn.cursor() as cur:
                cur.execute("DELETE FROM app.media_assets WHERE id = %s", (media_asset_id,))

        with conn.cursor() as cur:
            cur.execute("DELETE FROM app.lesson_exercise_media WHERE id = %s", (placement_id,))
            cur.execute(
                "DELETE FROM app.media_assets WHERE id = %s RETURNING id",
                (media_asset_id,),
            )
            assert str(cur.fetchone()[0]) == media_asset_id


def test_lesson_exercise_media_ready_matrix_and_stale_release() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        _, _, exercise_id = _exercise_context(conn, slug="exercise-media-worker")

        image_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="image",
            ingest_format="png",
        )
        image_ready = _mark_ready(conn, image_asset_id, playback_format="png")
        assert image_ready["state"] == "ready"

        document_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="document",
            ingest_format="pdf",
            hash_seed="b",
        )
        document_ready = _mark_ready(conn, document_asset_id, playback_format="pdf")
        assert document_ready["state"] == "ready"

        audio_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="audio",
            ingest_format="wav",
            hash_seed="c",
        )
        audio_ready = _mark_ready(conn, audio_asset_id, playback_format="mp3")
        assert audio_ready["state"] == "ready"

        video_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="video",
            ingest_format="mp4",
            hash_seed="d",
        )
        hls_path = f"media/{video_asset_id}/playback/hls/index.m3u8"
        video_ready = _mark_ready(
            conn,
            video_asset_id,
            playback_format="hls",
            playback_object_path=hls_path,
        )
        assert video_ready["state"] == "ready"
        assert video_ready["playback_object_path"] == hls_path

        failed_video_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="video",
            ingest_format="mp4",
            hash_seed="e",
        )
        _transition(conn, failed_video_asset_id, "uploaded")
        _transition(conn, failed_video_asset_id, "processing")
        failed = _transition(
            conn,
            failed_video_asset_id,
            "ready",
            playback_object_path=f"media/{failed_video_asset_id}/playback/video.mp4",
            playback_format="mp4",
        )
        assert failed["state"] == "failed"
        assert failed["failure_reason"] == "unsupported_media_contract"

        stale_asset_id = _insert_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
            media_type="document",
            ingest_format="pdf",
            hash_seed="f",
        )
        old_locked_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        released_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
        _transition(conn, stale_asset_id, "uploaded", transitioned_at=old_locked_at)
        _transition(conn, stale_asset_id, "processing", transitioned_at=old_locked_at)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT app.canonical_worker_release_stale_media_asset_locks(%s, %s)
                """,
                (60, released_at),
            )
            assert cur.fetchone()[0] >= 1

            cur.execute(
                """
                SELECT processing_locked_at, next_retry_at
                FROM app.media_assets
                WHERE id = %s
                """,
                (stale_asset_id,),
            )
            processing_locked_at, next_retry_at = cur.fetchone()
            assert processing_locked_at is None
            assert next_retry_at == released_at
